// Everything in this view is derived from legal Miai C actions or visible tiles.
// In particular, showing the recorded hands or changing rollout perspective
// cannot affect which alternatives are graded or what the comparison says.
const decisionReview = (() => {
  const selections = new WeakMap();
  const opponents = ["", "下家", "对家", "上家"];
  const discard = o => o?.mjai_type === "dahai" || o?.mjai_type === "reach";
  const calls = new Set(["chi", "pon", "daiminkan"]);
  const kan = new Set(["ankan", "kakan", "daiminkan"]);
  const escape = value => paipuHtml(value);

  function tileName(pai) {
    if (Object.hasOwn(Z_CN, pai)) return Z_CN[pai];
    if (!/^(?:[1-9][mps]|5[mps]r)$/.test(pai)) return "";
    const suit = {m:"万", p:"筒", s:"索"}[pai[1]];
    return (pai.endsWith("r") ? "赤" : "") + "〇一二三四五六七八九"[pai[0]] + suit;
  }

  function moveName(o) {
    const tile = tileName(o.pai);
    if (discard(o) && tile) return (o.mjai_type === "reach" ? "立直切" : "切") + tile;
    if (o.mjai_type === "none") return "跳过";
    if (calls.has(o.mjai_type) && tile) {
      const name = {chi:"吃", pon:"碰", daiminkan:"大明杠"}[o.mjai_type] + tile;
      const used = (o.consumed || []).map(tileName).join("、");
      return used ? name + "（用" + used + "）" : name;
    }
    return String(o.label || "候选动作");
  }

  // q is already scaled by 200. Never subtract the rounded single-hand ratings.
  function gapText(value) {
    if (value === 0) return "0";
    if (value < .001) return "<0.001";
    const rounded = Number(value.toFixed(3));
    if ([Q_BEST_MAX, Q_BAD_MIN].includes(rounded) && rounded !== value) {
      return (rounded > value ? "<" : ">") + rounded.toFixed(3);
    }
    return value.toFixed(3);
  }

  function topic(best, other, board) {
    const types = [best.mjai_type, other.mjai_type];
    if (types.includes("hora")) return "和牌选择";
    if (types.includes("ryukyoku")) return "流局选择";
    if (types.some(t => calls.has(t))) return types.includes("none") ? "鸣牌与跳过" : "副露选择";
    if (types.some(t => kan.has(t))) return "杠牌选择";
    if (types.includes("reach")) {
      if (best.pai === other.pai) return "立直判断";
      return types[0] === types[1] ? "立直切牌" : "切牌与立直";
    }
    if (discard(best) && discard(other)) {
      if (best.pai !== other.pai && deakaPai(best.pai) === deakaPai(other.pai)) return "赤五取舍";
      if (board.riichi_declared?.slice(1).some(Boolean)) return "立直下的攻守";
      if (board.melds?.slice(1).some(ms => ms.filter(m => m.type !== "ankan").length >= 2)) return "副露下的攻守";
      return "牌效对比";
    }
    return "行动选择";
  }

  function compare(pz, pick, requested) {
    if (!pz || pz._legacyScores || !pick) return null;
    const pool = pz.all_legal?.length ? pz.all_legal : pz.ranked;
    const list = [...(pool || [])].sort((a,b) => b.q - a.q);
    if (list.length < 2 || list.some(o => !Number.isFinite(o.q) || !Number.isSafeInteger(o.action_idx))) return null;
    const find = id => list.find(o => o.action_idx === id);
    const best = list[0], chosen = find(pick.action_idx), actual = list.find(o => o.is_actual);
    if (!chosen) return null;
    // When a free-choice retry hits the top move, compare it with the
    // independently graded original miss rather than an unrelated runner-up.
    const first = find(pz._practiceReview?.choiceIdx);
    const other = [find(requested), chosen, actual, first, list[1]].find(o => o && o !== best);
    const good = list.filter(o => verdictFromQLoss(best.q-o.q) === "ok");
    const board = pz.board || {};
    const rows = [];
    for (const opt of [best,other]) {
      if (!discard(opt) || !tileName(opt.pai) || rows.some(r => r.pai === opt.pai)) continue;
      const at = type => list.find(o => o.mjai_type === type && o.pai === opt.pai);
      rows.push({pai:opt.pai, plain:at("dahai"), reach:at("reach"), opt});
    }
    return {best, chosen, actual, first, other, good, list, rows, board,
            partial:!!pz.comparison_partial, topic:topic(best, other, board)};
  }

  // Keep controlled comparisons separate. Differences in the matrix are
  // conditional on the chosen discard or declaration, not additive penalties.
  function riichiNotes(rows, underPressure) {
    const pairs = rows.filter(r => r.plain && r.reach);
    if (!pairs.length) return [];
    const reach = underPressure ? "追立" : "立直";
    const notes = [];
    const deltas = pairs.map(r => r.reach.q - r.plain.q);
    if (pairs.length === 2 && deltas[0]*deltas[1] > 0) {
      const target = deltas[0] > 0 ? reach : "不立直";
      notes.push("两种切法下，" + target + "的评价都更高。");
    } else {
      pairs.forEach((r,i) => {
        const diff = deltas[i];
        notes.push("同切" + tileName(r.pai) + "，" + (diff === 0 ? "两种选择同值。" :
          (diff > 0 ? reach : "不立直") + "的评价高 " + gapText(Math.abs(diff)) + "。"));
      });
    }
    if (rows.length < 2) return notes;
    const [a,b] = rows;
    const fixes = [["reach","立直"],["plain","不立直"]].filter(([k]) => a[k] && b[k]);
    if (fixes.length === 2 && (a.reach.q-b.reach.q)*(a.plain.q-b.plain.q)>0) {
      const tile = a.reach.q > b.reach.q ? a.pai : b.pai;
      notes.push("无论是否立直，切" + tileName(tile) + "都占优。");
    } else {
      for (const [key,label] of fixes) {
        const diff = a[key].q-b[key].q;
        notes.push("都" + label + "时，" + (diff === 0 ? "两张同值。" :
          "切" + tileName(diff > 0 ? a.pai : b.pai) + "的评价高 " + gapText(Math.abs(diff)) + "。"));
      }
    }
    return notes;
  }

  // Local connections can overlap existing groups. Only effective_tiles
  // certifies a strict shanten reduction for the entire post-discard hand.
  function connections(v) {
    const b=v.board;
    if (v.rows.length!==2 || !Array.isArray(b.human_hand) || !Array.isArray(b.dora_markers) ||
        b.melds?.length!==4 || b.discards?.length!==4 ||
        b.human_hand.length+3*b.melds[0].length!==14) return [];
    const hand=b.human_hand.map(deakaPai);
    const river=b.discards.flat();
    const visible=[...hand,...river.filter(d=>!d.called).map(d=>d.pai),
      ...b.melds.flat().flatMap(m=>m.tiles||[]),...b.dora_markers].map(deakaPai);
    const count=(xs,t)=>xs.filter(x=>x===t).length;
    const unseen=t=>4-count(visible,t);
    const cuts=v.rows.map(r=>deakaPai(r.pai));
    if (cuts[0]===cuts[1] || cuts.some(t=>!hand.includes(t))) return [];
    return v.rows.map(({opt},i)=>{
      const t=cuts[1-i], name=tileName(t), n=count(hand,t), rem=unseen(t);
      const cut="切"+tileName(opt.pai)+"留"+name;
      if (rem<0 || !Array.isArray(opt.effective_tiles)) return "";
      const reduces=x=>opt.effective_tiles.some(e=>deakaPai(e.pai)===x && e.rem>0);
      if (Object.hasOwn(Z_CN,t)) {
        const seat=b.seat_winds?.[0], round=b.round_label?.[0];
        if (!/^[东南西北]$/.test(seat)||!/^[东南西北]$/.test(round)) return "";
        const role="PFC".includes(t)?"三元牌":[name===seat?"自风":"",name===round?"场风":""].filter(Boolean).join("兼")||"客风";
        const use=role==="客风"?"刻子本身无役":"刻子可作役牌";
        const draw=n===1&&rem ? (reduces(t)?"，配对降向听":"，配对不降向听") : "";
        const shape=n===1?"单张":n===2?"对子":"至少三张";
        return cut+"（"+role+"，"+shape+"），河见"+count(river.map(d=>d.pai),t)+"、未见"+rem+draw+"。"+use+"。";
      }
      const kept=hand.slice();
      kept.splice(kept.indexOf(cuts[i]),1);
      const links=[-2,-1,1,2].map(d=>Number(t[0])+d).filter(r=>r>=1&&r<=9).map(r=>r+t[1]);
      const near=links.filter(x=>kept.includes(x));
      if (n>=2) return cut+(n===2?"对子":"至少三张")+"，同牌未见"+rem+"枚。";
      if (near.length) return cut+"，与"+near.map(tileName).join("、")+"能搭，可能与其他组合重叠。";
      const live=links.filter(x=>unseen(x)>0);
      const effective=live.filter(reduces);
      if (!live.length) return cut+"，相距一两格的牌已全部可见。";
      return cut+"，摸"+live.map(tileName).join("、")+"可搭（未见"+live.reduce((a,x)=>a+unseen(x),0)+"枚），"+
        (effective.length===0?"都不降向听":effective.length===live.length?"都降向听":"仅"+effective.map(tileName).join("、")+"降向听")+"。";
    }).filter(Boolean);
  }

  function visibleFacts(v) {
    const {rows, board} = v;
    const result = [];
    if (rows.length === 2) {
      const [a,b] = rows.map(r => r.opt);
      if (deakaPai(a.pai) === deakaPai(b.pai)) {
        result.push("牌形相同，切普通五可保留赤宝牌。");
      } else if (Number.isInteger(a.shanten) && Number.isInteger(b.shanten)) {
        if (a.shanten !== b.shanten) {
          const faster = a.shanten < b.shanten ? a : b;
          result.push("切" + tileName(faster.pai) + "少 " + Math.abs(a.shanten-b.shanten) + " 向听。");
        } else if (Number.isInteger(a.ukeire) && Number.isInteger(b.ukeire)) {
          const more = a.ukeire > b.ukeire ? a : b;
          const n = Math.abs(a.ukeire-b.ukeire);
          const shape = a.shanten === 0 ? "牌形都听牌" : "向听数相同";
          result.push(n ? shape + "，切" + tileName(more.pai) + "多 " + n + " 枚未见进张。"
                        : shape + "，未见进张同为 " + a.ukeire + " 枚。");
        }
      }
    }
    if ([v.best,v.other].some(o => calls.has(o.mjai_type))) {
      const open = board.melds?.[0]?.some(m => m.type !== "ankan");
      if ([v.best,v.other].some(o => o.mjai_type === "none")) {
        if (open !== undefined) result.push(open ? "已经副露，比较继续鸣牌和跳过。" : "跳过可保留门清，鸣牌后本局不能立直。");
      } else if (v.best.mjai_type === v.other.mjai_type) {
        result.push("两种鸣牌方式不同，请核对从手中用掉的牌。");
      }
    }
    const safeGroups = new Map();
    for (const {opt:o} of rows) {
      if (o.discard_furiten) result.push("切" + tileName(o.pai) + "会舍牌振听，当前不能荣和。");
      const safe = o.genbutsu_vs?.filter(s => board.riichi_declared?.[s] && opponents[s]);
      if (!safe?.length) continue;
      const seats = safe.map(s => opponents[s]).join("、");
      if (!safeGroups.has(seats)) safeGroups.set(seats, []);
      safeGroups.get(seats).push(tileName(o.pai));
    }
    for (const [seats, tiles] of safeGroups) {
      result.push(tiles.join("和") + (tiles.length > 1 ? "都是" : "是") + seats + "的现物。");
    }
    return result;
  }

  function describe(v) {
    const {best, other, rows, board} = v;
    const gap = best.q-other.q;
    const notes = [];
    if (gap === 0) notes.push(moveName(other) + "与首选评价相同。");
    else if (gap < Q_BEST_MAX) notes.push(moveName(other) + "与首选接近，评价差仅 " + gapText(gap) + "。");
    if (discard(best) && discard(other)) {
      if (best.pai === other.pai && best.mjai_type !== other.mjai_type) {
        notes.push("切牌相同，分歧只在是否立直。");
      }
      notes.push(...riichiNotes(rows, board.riichi_declared?.slice(1).some(Boolean)));
    }
    if (!notes.length && !rows.length) notes.push((best.miai_prob!=null?"Miai C":"历史")+" 更倾向" + moveName(best) + "，评价差 " + gapText(gap) + "。");
    return notes;
  }

  function decisionRows(v) {
    const marks = o => [o===v.actual && "原局", o===v.first && "首答", o===v.chosen && "本次"].filter(Boolean).join(" · ") ||
      (o===v.best ? (o.miai_prob!=null?"Miai C":"历史") : "对照");
    const choices = [...new Set([v.best, v.actual, v.first, v.chosen, v.other].filter(Boolean))];
    return choices.map(o => {
      const gap = v.best.q - o.q;
      const grade = candidateGrade(gap,o === v.best);
      return `<div class="dr-move${o===v.other ? " dr-selected" : ""}">
        <span class="dr-mark">${marks(o)}</span><strong>${escape(moveName(o))}</strong>
        <span class="dr-grade dr-${grade.kind}">${grade.label}</span>
        <b>${formatPracticeScore(practiceScore(gap/200))} 分</b>
      </div>`;
    }).join("");
  }

  function valueTable(v) {
    if (!v.rows.some(r => r.reach) || ![v.best,v.other].every(discard)) return "";
    const cell = o => {
      if (!o) return '<td class="dr-missing">—</td>';
      const g = v.best.q - o.q;
      const label = o===v.best ? "首选" : g===0 ? "同值" : gapText(g);
      return `<td class="${o===v.best ? "dr-best" : o===v.other ? "dr-compare" : ""}">${escape(label)}</td>`;
    };
    return `<table class="dr-grid"><caption>${v.best.miai_prob!=null?"Miai C 训练差":"Miai C 评价差"} · 越小越好</caption>
      <thead><tr><th>切牌</th><th>立直</th><th>不立直</th></tr></thead>
      <tbody>${v.rows.map(r=>`<tr><th scope="row"><span>${tileHtmlForBoard(r.pai, [],"xs")}${tileName(r.pai)}</span></th>${cell(r.reach)}${cell(r.plain)}</tr>`).join("")}</tbody>
    </table>`;
  }

  function ronYaku(o) {
    if (!Array.isArray(o.ordinary_ron_yaku) || !o.ukeire) return "";
    const waits=o.ordinary_ron_yaku.map(tileName).filter(Boolean);
    return "切"+tileName(o.pai)+"后，"+(waits.length?"普通荣和有役："+waits.join("、"):"未见待牌均无普通荣和役")+"。";
  }

  function drawChance(b, o) {
    if (!(b.live_left>=4) || !Array.isArray(b.human_hand) || b.melds?.length!==4 ||
        b.discards?.length!==4 || !Array.isArray(b.dora_markers)) return "";
    const unseen=136-b.human_hand.length-b.dora_markers.length-
      b.discards.flat().filter(d=>!d.called).length-
      b.melds.flat().reduce((n,m)=>n+(m.tiles?.length||0),0);
    return unseen>0 && o.ukeire>=0 && unseen>=o.ukeire
      ? "下摸命中约 "+(100*o.ukeire/unseen).toFixed(1)+"%" : "";
  }

  function evidence(v) {
    const rows = v.rows.filter(r => Number.isInteger(r.opt.shanten) && Number.isInteger(r.opt.ukeire));
    if (!rows.length) return "";
    const pressure = v.board.riichi_declared?.slice(1).filter(Boolean).length || 0;
    return `<details class="dr-evidence"><summary>查看进张${pressure ? "与现物" : ""}</summary>
      ${rows.map(({opt:o}) => {
        const shape = o.shanten === 0 ? "牌形听牌" : o.shanten + " 向听";
        const facts = [shape, o.ukeire + " 枚未见"];
        const chance=drawChance(v.board,o);
        if (chance) facts.push(chance);
        if (ronYaku(o)) facts.push(ronYaku(o));
        if (o.discard_furiten) facts.push("舍牌振听");
        if (o.pai.endsWith("r")) facts.push("打出赤五");
        if (v.board.dora_tiles?.some(t=>deakaPai(t)===deakaPai(o.pai))) facts.push("打出宝牌");
        const safe = o.genbutsu_vs?.filter(s => v.board.riichi_declared?.[s] && opponents[s]);
        if (pressure && safe) facts.push(safe.length ? safe.map(s=>opponents[s]).join("、")+"现物" : "未确认是现物");
        const tiles = o.effective_tiles?.map(t => `<span>${tileHtmlForBoard(t.pai, [],"xs")} ×${t.rem}</span>`).join("");
        return `<div class="dr-facts"><b>切${tileName(o.pai)}</b> ${facts.join(" · ")}
          ${tiles ? '<div class="dr-tiles">'+tiles+'</div>' : ""}</div>`;
      }).join("")}
      <small>下摸按未见牌均匀估算，不等于和牌率。未见牌也可能在他家手里。听牌未必有役。${pressure ? "现物仅针对标注的立直家。" : ""}</small>
    </details>`;
  }

  function detail(v) {
    const options = v.list.slice(1).map(o => {
      const tags = [o===v.chosen && "本次",o===v.first && "首答",o===v.actual && "原局"].filter(Boolean);
      const label = [moveName(o), ...tags, "差 " + gapText(v.best.q-o.q)].join(" · ");
      return `<option value="${o.action_idx}" ${o===v.other?"selected":""}>${escape(label)}</option>`;
    }).join("");
    const otherGood = v.good.slice(1);
    const good = otherGood.length ? `<div class="dr-good"><span>也算妙手</span>
      ${otherGood.map(o=>`<button type="button" data-choice="${o.action_idx}" aria-pressed="${o===v.other}">${escape(moveName(o))}</button>`).join("")}</div>` : "";
    const table = valueTable(v);
    const notes = describe(v), facts = visibleFacts(v);
    return `${decisionRows(v)}${good}
      <label class="dr-select">首选对比<select aria-label="选择与首选对比的打法">${options}</select></label>
      ${table}
      ${connections(v).map(line=>'<p class="dr-notes dr-visible">'+escape(line)+'</p>').join("")}
      ${notes.length ? '<p class="dr-notes"><b>评价</b>' + escape(notes.join("")) + '</p>' : ""}
      ${facts.length ? '<p class="dr-notes dr-visible"><b>牌面</b>' + escape(facts.join("")) + '</p>' : ""}
      ${typeof ShapeReview === "undefined" ? "" : ShapeReview.panel(v)}
      ${evidence(v)}
      <div class="dr-foot">${v.partial ? "仅比较存档中保留的动作。" : ""}${v.best.miai_prob!=null?"按 Miai C 权重换算训练差":"存档沿用当时的记录"}，低于 0.40 都算妙手。${table && v.rows.some(r=>!r.reach || !r.plain)?"— 表示无对应候选。":""}</div>`;
  }

  function mountDetail(body, v) {
    const expanded = body.querySelector(".dr-evidence")?.open;
    const shapeOpen = body.querySelector(".dr-shape")?.open;
    body.innerHTML = detail(v);
    if (expanded && body.querySelector(".dr-evidence")) body.querySelector(".dr-evidence").open = true;
    if (typeof ShapeReview !== "undefined") ShapeReview.mount(body, v, shapeOpen);
  }

  // The brief always compares the submitted move, even when the player
  // explores a different alternative in the detailed selector.
  function brief(view){
    const v=compare({all_legal:view.list,board:view.board},view.chosen,view.chosen.action_idx);
    const facts=visibleFacts(v);
    const names=[["你的选择",v.chosen],[v.best.miai_prob!=null?"Miai C 首选":"存档首选",v.best]];
    const pair=names.map(([label,o])=>{
      const shape=Number.isInteger(o.shanten)&&o.shanten>=0
        ? (o.shanten===0?"牌形听牌":o.shanten+" 向听")+(Number.isInteger(o.ukeire)&&o.ukeire>=0?" · "+(Number.isInteger(o.ukeire_kinds)?o.ukeire_kinds+"种 ":"")+o.ukeire+" 枚进张":""):"";
      return `<div><small>${label}</small><strong>${escape(moveName(o))}</strong><span>${escape(shape)}</span></div>`;
    }).join("");
    const notes=describe(v);
    const risk=facts.find(t=>/振听|现物|立直/.test(t));
    const reason=facts[0] || notes[0] || "仅有候选排序，当前记录缺少可核对的牌效差异。";
    const lines=connections(v);
    const open=v.board.melds?.[0]?.some(m=>m.type!=="ankan");
    const limit=open && v.rows.some(r=>r.opt.shanten===0)
      ? (v.rows.map(r=>ronYaku(r.opt)).join("") || "副露不能立直，牌形听牌仍须逐张核对役与振听。")+
        "不含偶发役，另查振听。" : "";
    const equal=v.best.q-v.other.q<Q_BEST_MAX ? "两项均达妙手标准。" : "";
    const same=v.rows.length===2 && Number.isInteger(v.best.ukeire) &&
      v.best.ukeire===v.other.ukeire && v.best.shanten===v.other.shanten;
    const lesson=same?"向听和枚数相同，单凭这两项分不出优劣。":
      lines.length===2 && lines.some(line=>line.includes("刻子"))?"先看能否成役，再查成搭是否降向听。":"";
    const versus=v.best===v.chosen ? "命中首选。对照"+moveName(v.other)+"。" : "";
    const focus=lines.length===2 && !risk && !limit && v.rows.every(r=>r.opt.shanten>0)
      && v.rows[0].opt.shanten===v.rows[1].opt.shanten
      ? lines.join("") : reason+(risk&&risk!==reason?risk:"")+limit;
    return `<div class="ws-brief"><div>${pair}</div><p><b>牌面依据</b> ${escape(versus+focus)}</p>
      <small>${escape(equal+lesson)}模型偏好不说明动机。</small></div>`;
  }

  // Keep the selector and open details mounted across rollout progress updates.
  let mounted = null;
  function render(pz, pick) {
    const host = document.getElementById("pzDecisionReview");
    if (!host) return;
    if (!pz || !pick || pz._legacyScores) {
      host.hidden = true;
      host.innerHTML = "";
      mounted = null;
      return;
    }
    if (mounted === pz) return;
    if (pz._imported && pz.match_results && !selections.has(pz)) {
      const last=Object.values(pz.match_results).at(-1);
      if (last) selections.set(pz,last.second.action_idx);
    }
    const view = compare(pz, pick, selections.get(pz));
    if (!view) return render(null);
    mounted = pz;
    host.hidden = false;
    const pro=document.body?.dataset?.detail==="pro";
    const trial=typeof ReviewLens!=="undefined"?ReviewLens.button(pz,pick):"";
    const weights=typeof TeacherUI!=="undefined"?TeacherUI.compare(pz,pick):"";
    host.innerHTML = `<h4>决策分析</h4>${brief(view)}${trial}
      <details data-level class="dr-main" ${pro?"open":""}>
        <summary><b>候选与牌效</b><span class="dr-topic"></span><span class="dr-count">${view.list.length} 种打法</span></summary>
        <div class="dr-body"></div>${weights}
      </details>`;
    if(trial)ReviewLens.bind(host,pz,pick);
    const body = host.querySelector(".dr-body");
    function update(v) {
      host.querySelector(".dr-topic").textContent = v.topic;
      mountDetail(body,v);
    }
    function select(id, focus) {
      selections.set(pz, id);
      update(compare(pz,pick,id));
      if (typeof RankPanel !== "undefined") RankPanel.puzzle(pz,pick);
      body.querySelector(focus)?.focus({preventScroll:true});
    }
    body.onchange = e => {
      if (e.target.matches("select")) select(Number(e.target.value), "select");
    };
    body.onclick = e => {
      const button = e.target.closest("button[data-choice]");
      if (button) select(Number(button.dataset.choice), 'button[aria-pressed="true"]');
    };
    update(view);
    host.closest(".pz-scroll-wrap").scrollTop = 0;
  }

  function selected(pz,pick) { return compare(pz,pick,selections.get(pz)); }
  return {render, brief, connections, compare, selected, describe, visibleFacts, moveName, tileName, gapText, detail, mountDetail};
})();
