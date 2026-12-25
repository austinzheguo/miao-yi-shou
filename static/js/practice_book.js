// Missed ordinary puzzles live in this browser. Recompute a fresh, free
// choice position on the server instead of storing a second answer key.
const PracticeBook = (() => {
  const storageKey = "miao_practice_book_v1", limit = 120, batch = 6;
  const topics = {discard:"常规切牌", call:"鸣牌取舍", pressure:"受压切牌", riichi:"立直判断", win:"和牌取舍"};
  const gradeText = {ok:"妙手", mid:"可改进", bad:"恶手", helped:"已辅助"};
  const escape = value => paipuHtml(value);
  const storageWarning = "错题本未能保存，请检查浏览器本地存储与剩余空间。";
  let filter = "all", page = 0;

  const day = practiceDay;
  function read() {
    const rows = JSON.parse(localStorage.getItem(storageKey) || "[]");
    if (!Array.isArray(rows) || rows.some(c => !c || typeof c.id !== "string" ||
        !Number.isSafeInteger(c.replay?.seed) || !Object.hasOwn(topics,c.topic) ||
        typeof c.due !== "string" || typeof c.date !== "string" ||
        !Number.isFinite(c.gap) || !Number.isInteger(c.attempts) ||
        !Number.isInteger(c.streak) || !Number.isInteger(c.good))) {
      throw Error("错题本内容异常");
    }
    return rows;
  }
  function write(rows) {
    // One atomic localStorage write. Quota exhaustion leaves old cards intact.
    localStorage.setItem(storageKey, JSON.stringify(rows.slice(0,limit)));
  }
  function collect(p, opt, record) {
    if (!opt || !Number.isSafeInteger(p.replay?.seed) || p.replay.init_state?.wall ||
        !["scored","win"].includes(p._practiceResult) || p._imported || p._study ||
        p.majsoul_meta || p.assisted || record.qLoss < Q_BEST_MAX) return;
    const [position,board] = puzzlePositionKeys(p);
    try {
      const rows = read();
      if (rows.some(row => row.position === position || (board && row.board === board))) return;
      const card = {
        id:position+"-"+Date.now().toString(36), position, board, replay:p.replay,
        primary:p.primary||"Miai C",teacher_version:p.teacher_version,
        version:MIAI_SCORE_VERSION, model:p.model_tag || MIAI_REVIEW_MODEL,
        date:day(), due:day(1), topic:record.topic, mode:record.modeN,
        round:p.board.round_label, turn:p.turn, gap:record.qLoss, choice:opt.label, choiceIdx:opt.action_idx,
        attempts:0, good:0, streak:0,
      };
      write([card,...rows]);
      p._practiceSaved = card;
    } catch { p._practiceStorageWarning = storageWarning; }
  }
  function attach(p, source) {
    const [position,board] = puzzlePositionKeys(p);
    // Only regrade a v2 card after the board, seed and original move all match.
    const migrated=/^[a-z]+-v2$/.test(source.version) && p.score_version===MIAI_SCORE_VERSION &&
        p.model_tag===MIAI_REVIEW_MODEL && !!source.board && board===source.board;
    if (p.mode !== "free" || !p.all_legal?.some(o => o.action_idx === source.choiceIdx && o.label === source.choice) ||
        (!migrated && (p.score_version !== source.version || p.model_tag !== source.model)) || position !== source.position || (source.board && board !== source.board)) {
      throw Error("还原的牌面或评分版本与原题不符，已保留原记录");
    }
    p._practiceReview = source;
  }

  function review(p, grade) {
    const source = p._practiceReview;
    if (!source || p._reviewNote) return;
    try {
      const rows = read();
      const card = rows.find(c => c.id === source.id);
      if (!card) {
        p._reviewNote = "原记录已移除，本次仅练习";
      } else if (card.due > day()) {
        p._reviewNote = "提前复练，不改变进度 · 到期 "+card.due;
      } else {
        // Re-reads before submission prevent duplicate updates in older tabs.
        if (grade !== "helped") {
          card.last_primary=p.primary||"Miai C";
          card.attempts++;
          if (grade === "ok") card.good++;
          card.streak = grade === "ok" ? card.streak + 1 : 0;
        }
        const interval = grade === "ok" ? [1,3,7,14,30][Math.min(4,card.streak)] : 1;
        card.due = day(interval);
        card.last = day();
        card.grade = grade;
        write(rows);
        p._reviewNote = (grade === "helped" ? "辅助不计成绩" : "本次"+gradeText[grade])+" · 下次 "+card.due;
      }
    } catch { p._reviewNote = storageWarning; }
    render();
    if (p === pzData) strip(p);
  }
  function assist(p) { review(p,"helped"); }
  function answer(p,gap) {
    review(p, p.assisted || hasSeenPuzzle(p,true) ? "helped" : verdictFromQLoss(gap));
  }

  function showBook() {
    filter = "all"; page = 0;
    render(true);
    closeAllDockPopovers("pzStatsPop");
    const pop = document.getElementById("pzStatsPop");
    pop.classList.add("show");
    pop.scrollTop = 0;
    document.querySelector("#pzBookEntry summary")?.focus({preventScroll:true});
  }
  function strip(p) {
    const el = document.getElementById("pzBookStrip");
    if (!el) return;
    let message = "";
    const source = p?._practiceReview;
    // The card is always free-choice. Leave the user's regular mode intact
    // so that Next and history restore the right selector.
    const select = document.getElementById("pzChoiceSel");
    const temporary = select?.querySelector?.('option[value="book"]');
    if (source && select?.add) {
      if (!temporary) {
        const option = new Option("复练", "book");
        option.disabled = true;
        select.add(option);
      }
      select.value = "book";
    } else if (!source && temporary) {
      temporary.remove();
      select.value = String(pzNumChoices);
    }
    if (source) {
      if (!pzRevealed) {
        message = p._reviewNote || (source.due > day() ? "提前复练，不改变进度" : "到期复练，按今天第一次作答记录");
        message += "。答后对照首答。";
      } else {
        const grade = gradeText[verdictFromQLoss(source.gap)];
        const gap = typeof decisionReview !== "undefined" ? decisionReview.gapText(source.gap) : source.gap.toFixed(3);
        message = (source.primary==="Miai C 2612"?"Miai C":"历史")+" 首答"+(source.mode===0?"自由切":"四选一")+" · "+escape(source.choice)+
          " · "+grade+" · 评价差 "+escape(gap)+"<br>"+escape(p._reviewNote || "仅练习");
      }
    } else if (!pzRevealed && p?._assistedByCopy) {
      message = "这题已在副本查看过答案或暗牌，仅作练习";
    } else if (p?._practiceStorageWarning) {
      message = escape(p._practiceStorageWarning);
    } else if (p?._practiceSaved) {
      message = "已收录 · "+escape(p._practiceSaved.due)+" 起自由切复练";
    }
    el.hidden = !message;
    el.innerHTML = message ? '<span>'+message+'</span><button type="button">错题本</button>' : "";
    el.onclick = message ? e => {
      if (!e.target.closest("button")) return;
      e.stopPropagation();
      showBook();
    } : null;
  }

  function forget(id = null) {
    for (const p of [pzData,...pzHistory.map(e=>e.data)]) {
      if (p?._practiceSaved && (!id || p._practiceSaved.id === id)) delete p._practiceSaved;
    }
    strip(pzData);
  }

  function rowMarkup(card) {
    const prev = card.grade ? gradeText[card.grade] : "";
    const when = card.date.slice(5)+" "+card.round+" 第"+card.turn+"巡";
    const timing = card.due <= day() ? "到期" : card.due.slice(5)+" 复练";
    const first = (card.primary==="Miai C 2612"?"Miai C · ":"历史 · ")+(card.mode===0?"自由切":"四选一")+" · "+gradeText[verdictFromQLoss(card.gap)];
    const last = prev ? " · 上次"+prev : "";
    return `<li data-pb-id="${escape(card.id)}">
      <div><strong>${escape(topics[card.topic])}</strong>　${escape(when)}
        <small>${first}${last}　${escape(timing)}</small></div>
      <button type="button" data-pb="review" aria-label="自由切重练 ${escape(when)}">重练</button>
      <button type="button" data-pb="delete" aria-label="移除 ${escape(when)}">移除</button>
    </li>`;
  }
  function render(expanded) {
    const el = document.getElementById("pzBookEntry");
    if (!el) return;
    const open = expanded ?? el.querySelector?.("details")?.open;
    el.onclick = click;
    el.onchange = e => {
      if (e.target.dataset.pb !== "filter") return;
      filter = e.target.value;
      page = 0;
      render(true);
      el.querySelector("select")?.focus({preventScroll:true});
    };
    let rows;
    try { rows = read(); }
    catch {
      el.innerHTML = '<div class="pb-error">暂时无法读取错题本。请检查本地存储，原记录未改动。<button type="button" data-pb="clear">清空错题本</button></div>';
      return;
    }
    const today = day();
    const due = rows.filter(c => c.due <= today).length;
    const choices = {all:"全部题目",due:"今天到期",bad:"首答恶手",...topics};
    const sorted = rows.filter(c => filter === "all" || filter === c.topic ||
      (filter === "due" && c.due <= today) || (filter === "bad" && c.gap >= Q_BAD_MIN))
      .sort((a,b) => a.due.localeCompare(b.due));
    const pages = Math.ceil(sorted.length / batch);
    page = Math.max(0, Math.min(page,pages-1));
    const attempts = rows.reduce((n,c)=>n+c.attempts,0);
    const good = rows.reduce((n,c)=>n+c.good,0);
    const count = rows.length;
    el.innerHTML = `<details${open?" open":""}>
      <summary>自由切错题本<span>${due} 到期 · 共 ${count} 题</span></summary>
      ${count?`<div class="pb-controls">
        <select data-pb="filter" aria-label="筛选错题">${Object.entries(choices).map(([id,name])=>
          `<option value="${id}"${id===filter?" selected":""}>${name}</option>`).join("")}</select>
        <span>到期复练 · 妙手 ${good}/${attempts}</span>
      </div>
      <ol>${sorted.slice(page*batch,(page+1)*batch).map(rowMarkup).join("") ||
        '<li>本组暂无错题</li>'}</ol>
      <div class="pb-controls">
        <button type="button" data-pb="clear">清空错题本</button>
        ${pages>1?`<button type="button" data-pb="prev"${page?"":" disabled"}>上一页</button>
        <span>${page+1} / ${pages}</span>
        <button type="button" data-pb="next"${page+1<pages?"":" disabled"}>下一页</button>`:""}
      </div>`:""}
      <p>仅收录四选一、自由切新题独立首答的可改进和恶手，含和牌取舍。当前浏览器保留最近 ${limit} 题，清除站点数据会移除记录。</p>
      <p>次日起按到期日首次独立复练计数，连续妙手后间隔 3、7、14、30 天。提前练习不影响进度，失误或辅助次日再练。成绩独立，汇总仅覆盖仍在本内的题。</p>
    </details>`;
  }

  async function click(e) {
    const btn = e.target.closest("button[data-pb]");
    if (!btn) return;
    // Re-rendering replaces this element. Prevent the outside-click listener
    // from treating its now-detached button as a click outside the popover.
    e.stopPropagation();
    const action = btn.dataset.pb;
    if (action === "next" || action === "prev") {
      page += action === "next" ? 1 : -1;
      render(true);
      return;
    }
    if (action === "clear") {
      if (!confirm("清空本浏览器的全部错题与复练记录？何切练习分和牌谱不受影响。")) return;
      try { localStorage.removeItem(storageKey); }
      catch { showToast(storageWarning); return; }
      forget();
      filter="all"; page=0;
      render(true);
      return;
    }
    const id = btn.closest("[data-pb-id]")?.dataset.pbId;
    let rows;
    try { rows = read(); } catch { render(true); return; }
    const card = rows.find(c => c.id === id);
    if (!card) { render(true); showToast("错题已在其他页面移除"); return; }
    if (action === "delete") {
      if (!confirm("移除这道错题及其复练记录？原何切练习分不变。")) return;
      try { write(rows.filter(c => c.id !== id)); }
      catch { showToast(storageWarning); return; }
      forget(id);
      render(true);
      return;
    }
    if (action !== "review") return;
    if (msJob || pzLoading) {
      showToast(msJob ? "请先结束当前牌谱练习，再打开错题" : "题面加载中，请稍候");
      return;
    }
    closeAllDockPopovers();
    invalidateSavedPuzzleOpen();
    try { await applyImportedJson({replay:card.replay}, "puzzle", card); }
    catch (err) { showToast("重练失败 · "+err.message); }
  }

  function daily(){
    try{
      const today=day(),cards=read().sort((a,b)=>a.due.localeCompare(b.due));
      const due=cards.filter(c=>c.due<=today);
      return {due:due.length,total:cards.length,card:due[0],next:cards[0]?.due};
    }catch{return {error:true};}
  }
  async function nextDue(){
    if(msJob||pzLoading)return showToast("请先结束当前练习。");
    const card=daily().card;
    if(!card)return showToast("暂无到期的普通何切。");
    closeAllDockPopovers();
    invalidateSavedPuzzleOpen();
    try{await applyImportedJson({replay:card.replay},"puzzle",card);}
    catch(err){showToast("重练失败 · "+err.message);}
  }
  return {daily,nextDue,collect,attach,answer,assist,render,strip};
})();
