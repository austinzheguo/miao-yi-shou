// Shared table for live matches and a read-only, per-hand replay viewer.
const MatchRoom = (() => {
  const $ = id => document.getElementById(id);
  const seats = ["自己", "下家", "对家", "上家"];
  const calls = {chi:"吃", pon:"碰", kan:"杠", reach:"立直", ron:"荣和", tsumo:"自摸"};
  function read(key, fallback) {
    try { return localStorage.getItem("myi.table." + key) ?? fallback; }
    catch { return fallback; }
  }
  function save(key, value) {
    try { localStorage.setItem("myi.table." + key, String(value)); } catch {}
  }
  let duel = read("mode", "match") === "match";
  let volume = Math.min(100, Math.max(0, Number(read("volume", 55)) || 0));
  let enabled = read("effects", "on") !== "off";
  let effects = read("tiles","on") !== "off", voice = read("voice","on") !== "off";
  let context, master, fxBus, voiceBus, voiceUntil = 0, cycle = 0, lastToken, bannerTimer;
  const buffers = new Map();
  const sounds = ["tile0","tile1","tile2","chi","pon","kan","reach","win"];
  sounds.push(...Object.keys(calls).map(key => "voice-" + key));
  const active = () => $("modeSeg")?.dataset.idx === "1";
  const allowed = () => enabled && volume > 0;
  const unlocked = () => context?.state === "running";

  // Browser audio is unlocked by a user gesture. Decoding must never hold up a move.
  function unlock() {
    if (!allowed()) return;
    try {
      if (!context) {
        context = new AudioContext({latencyHint:"interactive"});
        master = context.createGain();
        master.connect(context.destination);
        fxBus = context.createGain();
        voiceBus = context.createGain();
        fxBus.connect(master);
        voiceBus.connect(master);
        fxBus.gain.value = Number(effects);
        voiceBus.gain.value = Number(voice);
      }
      master.gain.value = volume / 100;
      if (!unlocked()) context.resume().catch(() => {});
      for (const name of sounds) {
        if (buffers.has(name)) continue;
        const pending = fetch("/static/audio/table/" + name + ".wav?v=512")
          .then(r => {
            if (!r.ok) throw Error();
            return r.arrayBuffer();
          })
          .then(bytes => context.decodeAudioData(bytes))
          .catch(() => { buffers.delete(name); return null; });
        buffers.set(name, pending);
      }
    } catch { /* A browser without Web Audio can still use the table. */ }
  }
  async function sound(list, test = false) {
    if (!allowed() || !list.length || document.hidden) return;
    const began = performance.now();
    try {
      const clips = [];
      for (const {name} of list) {
        const speech = voice && !!calls[name];
        const fx = name === "tile" ? "tile" + cycle++ % 3 : ["ron","tsumo"].includes(name) ? "win" : name;
        if (effects) clips.push({key:fx, bus:fxBus, level:name === "tile" ? .63 : speech ? .46 : .92});
        if (speech) clips.push({key:"voice-"+name, bus:voiceBus, level:.95});
      }
      if (!clips.length) return;
      const decoded = await Promise.all(clips.map(clip => buffers.get(clip.key)));
      if (!allowed() || document.hidden || (!test && performance.now() - began > 400)) return;
      if ((!unlocked() || decoded.some(b => !b)) && test) showToast("请检查浏览器声音权限和本机音效文件。");
      if (!unlocked()) return;
      let at = context.currentTime;
      decoded.forEach((buffer, i) => {
        if (!buffer) return;
        const clip = clips[i];
        const source = context.createBufferSource();
        source.buffer = buffer;
        const gain = context.createGain();
        gain.gain.value = clip.level;
        source.connect(gain);
        gain.connect(clip.bus);
        if (clip.bus === voiceBus) {
          // Keep two winners intelligible even on a double ron. Never stall the table.
          const start = Math.max(voiceUntil, at + .04);
          source.start(start);
          voiceUntil = start + buffer.duration + .035;
        } else {
          source.start(at);
          at += Math.min(.14,buffer.duration * .65);
        }
      });
    } catch { if (test) showToast("音效暂不可用。"); }
  }
  function refreshSound() {
    if (master) master.gain.value = allowed() ? volume / 100 : 0;
    if (fxBus) fxBus.gain.value = Number(effects);
    if (voiceBus) voiceBus.gain.value = Number(voice);
    $("mrFx").checked = effects;
    $("mrVoice").checked = voice;
    $("mrReplayVoice").checked = voice;
    for (const button of document.querySelectorAll("[data-mr-audio]")) {
      button.textContent = allowed() ? "声音开" : "声音关";
      button.setAttribute("aria-pressed", String(allowed()));
    }
    $("mrVolume").value = volume;
    $("mrLevel").textContent = volume + "%";
  }
  function changeAudio(on) {
    enabled = on;
    if (on && !effects && !voice) effects = true;
    save("tiles",effects ? "on" : "off");
    save("voice",voice ? "on" : "off");
    if (on && !volume) volume = 55;
    save("volume",volume);
    save("effects",enabled ? "on" : "off");
    refreshSound();
    unlock();
  }
  function play(state) {
    if (!state || lastToken === state.state_token) return;
    lastToken = state.state_token;
    if (!active() || document.hidden || $("matchReplay")?.open) return;
    const events = state.table_cues || [];
    void sound(events);
    const text = events.filter(c => calls[c.name]).map(c => seats[c.seat] + " · " + calls[c.name]);
    if (!text.length) return;
    const badge = $("mrCall");
    if (!badge) return;
    clearTimeout(bannerTimer);
    badge.textContent = text.join("　");
    badge.hidden = false;
    bannerTimer = setTimeout(() => { badge.hidden = true; }, 1050);
  }
  function mode(match) {
    duel = match;
    save("mode", modeName());
    if (gState) {
      render();
      if (!duel && playPanels.hint && !gState.waiting_for_bots && !gState.pending_round_summary &&
          !gState.game_over && !gState.hint?.available) void askHint();
    }
  }
  const modeName = () => duel ? "match" : "study";
  const lengthName = mode => mode === "4p-red-east" ? "东风" : "半庄";
  function sync(state) {
    if (!$("mrRanks")) return;
    document.body.dataset.tableMode = modeName();
    $("mrDuel").setAttribute("aria-pressed",String(duel));
    $("mrStudy").setAttribute("aria-pressed",String(!duel));
    $("mrTip").textContent = duel ? "对局中隐藏提示和悔棋，结算后可复盘。" : "可以悔棋、看暗牌，或展开提示学习。";
    $("mrRound").textContent = lengthName(state.game_mode) + " · " + state.round_label +
      (state.honba && !state.round_label.includes("本") ? " · " + state.honba + " 本场" : "");
    $("liveRound").textContent = state.round_label+
      (state.honba&&!state.round_label.includes("本")?" · "+state.honba+" 本场":"")+
      (state.game_over?" · 终局":" · "+state.turn+" 巡");
    $("mrCounter").textContent = state.game_over ? "终局" : "第 " + state.turn + " 巡";
    $("mrOld").hidden = Array.isArray(state.table_recent);
    $("mrRanks").innerHTML = [0,1,2,3].sort((a,b) => state.seat_ranks[a] - state.seat_ranks[b]).map(i => {
      const rank = state.seat_ranks[i], delta = state.scores[i] - state.scores[0];
      return `<div class="mr-rank${i === 0 ? ' me' : ''}">
        <b>${rank}位</b><span>${seats[i]} · ${paipuHtml(state.seat_winds[i])}</span>
        <small>${state.riichi_declared[i] ? '立直' : ''}</small>
        <strong>${state.scores[i].toLocaleString()}</strong>
        <span>${i === 0 ? '—' : (delta > 0 ? '+' : delta === 0 ? '±' : '') + delta.toLocaleString()}</span></div>`;
    }).join("");
    const recent = state.table_recent || [];
    $("mrTrail").hidden = !recent.length;
    $("mrRecent").innerHTML = recent.map((c,i) => {
      const tile = c.name === "tile";
      const label = tile ? "打" + decisionReview.tileName(c.tile) : calls[c.name];
      return `<div title="${paipuHtml(seats[c.seat] + " · " + label)}" class="${i === recent.length-1 ? 'latest' : ''}">
        <small>${seats[c.seat]}</small>
        ${tile ? tileHtmlForBoard(c.tile,state.dora_tiles,"sm") : `<b>${label}</b>`}</div>`;
    }).join("");
    $("mrStorage").textContent = state.table_archive ? "已保存至「牌谱复盘 → 本地 AI 对战」"
      : state.game_over ? "等待归档，请查看终局排名" : "终局自动保存至「牌谱复盘 → 本地 AI 对战」";
  }
  function setup() {
    if (busy || Workspace.checking() || !$("resumeCheck").hidden) {
      showToast("请先完成牌面同步。"); return;
    }
    const dlg = $("matchSetup");
    // The form owns the draft until a successful start. A redraw, a cancel
    // or a tab change must not overwrite the three independent AI settings.
    if (!dlg.dataset.initialized) {
      $("modeSel").value = gState?.game_mode || "4p-red-half";
      $("mrMode").value = modeName();
      gState?.difficulties?.forEach((v,i) => { $("diff"+(i+1)).value = v; });
      dlg.dataset.initialized="1";
    }
    $("mrWarning").textContent = !gState ? "四人赤牌 · 每家 25,000 点，终局自动存谱。" : gState.game_over
      ? (gState.table_archive || playFullReviewData?.archived_id ? "本场已保存，可随时从牌谱回放。" : "本场未确认存谱，建议先返回终局重试保存。")
      : gState.can_undo || gState.replay?.steps?.length > 4 || gState.replay?.init_state
        ? "开新场会替换当前对局。想保留进度，请先返回并点「存局」。"
        : "四人赤牌 · 25,000 点起。每局结算后继续，整场结束自动存谱。";
    dlg.showModal();
  }
  async function begin() {
    if (busy) { showToast("请等当前动作完成。"); return; }
    const next = $("mrMode").value === "match";
    $("mrStart").disabled = true;
    clearBotTimer();
    const old = duel;
    duel = next;
    try {
      const ok = await startNewGame();
      if (ok) {
        save("mode",modeName());
        $("matchSetup").close();
        $("mrCall").hidden = true;
      } else {
        duel = old;
        if (gState) render();
        $("mrWarning").textContent = "未能确认开局，请返回查看当前牌面。";
      }
    } finally { $("mrStart").disabled = false; }
  }

  let id, page, position, ticket = 0, timer, auto = false, fetching;
  function pause() {
    clearTimeout(timer);
    auto = false;
    $("mrAuto").textContent = "播放";
  }
  function schedule() {
    if (!page || !auto) return;
    if (position === page.frames.length-1 && page.hand === page.labels.length) return pause();
    const speed = Number($("mrSpeed").value);
    timer = setTimeout(() => {
      if (document.hidden || !$("matchReplay").open) return pause();
      if (position === page.frames.length-1) {
        void load(page.hand+1, true);
      } else {
        draw(position+1, true);
        schedule();
      }
    }, (position === page.frames.length-1 ? 1650 : 580)/speed);
  }
  const markerLabel = m => (m.turn ? "第 " + m.turn + " 巡 · " : "") + (m.grade === "low" ? "恶手" : "可改进");
  function actionText(f) {
    const tile = decisionReview.tileName(f.tile);
    const move = {
      start_kyoku:"配牌", tsumo:"摸牌" + (f.seat === 0 || $("mrOpen").checked ? " " + tile : ""),
      dahai:"打 " + tile, reach:"立直", pon:"碰 " + tile, chi:"吃 " + tile,
      ankan:"暗杠", daiminkan:"大明杠", kakan:"加杠", dora:"翻宝牌",
      hora:calls[f.cue[0]?.name], ryukyoku:"流局"
    }[f.kind];
    return (f.seat == null ? "" : seats[f.seat] + " · ") + (move || "结算");
  }
  function draw(index, audible = false) {
    if (!page) return;
    position = Math.max(0,Math.min(page.frames.length-1,index));
    const f = page.frames[position], b = f.board;
    renderSharedTable("mr", b, 1, [], false, false, $("mrOpen").checked ? f.reveal : null);
    $("mrShantenBadge").textContent = "";
    $("mrHumanHand").innerHTML = b.human_hand.map((tile,i) => tileHtmlForBoard(tile,b.dora_tiles,"lg",
      b.has_drawn_gap && i === b.human_hand.length-1 ? "drawn-gap" : "")).join("");
    $("mrActionBar").textContent = actionText(f);
    $("mrStep").value = position;
    $("mrStep").setAttribute("aria-valuetext",actionText(f));
    $("mrIndex").textContent = `${position+1} / ${page.frames.length}`;
    $("mrPrev").disabled = !position && page.hand === 1;
    $("mrNext").disabled = position === page.frames.length-1 && page.hand === page.labels.length;
    $("mrWhy").replaceChildren();
    for (const btn of $("mrMarks").querySelectorAll("button")) {
      const m = page.markers[Number(btn.dataset.n)];
      btn.setAttribute("aria-current",String(m.frame === position));
      if (m.frame !== position) continue;
      const rail = $("mrMarks");
      if(btn.offsetTop<rail.scrollTop||btn.offsetTop+btn.offsetHeight>rail.scrollTop+rail.clientHeight){
        rail.scrollTop=Math.max(0,btn.offsetTop - 4);
      }
      if (btn.offsetLeft < rail.scrollLeft || btn.offsetLeft + btn.offsetWidth > rail.scrollLeft + rail.clientWidth) {
        rail.scrollLeft = Math.max(0,btn.offsetLeft - 4);
      }
      const why = document.createElement("button");
      why.className = "mr-btn mr-primary";
      why.textContent = markerLabel(m) + " · 看讲解";
      why.onclick = () => {
        pause();
        void explainSavedTurn(id,page.pov,m.index,m.grade,why);
      };
      $("mrWhy").append(why);
    }
    if (audible) void sound(f.cue);
  }
  function seek(index) {
    pause();
    if (!page) return;
    if (index < 0 && page.hand > 1) return load(page.hand-1,false,true);
    if (index >= page.frames.length && page.hand < page.labels.length) return load(page.hand+1);
    draw(index,index === position+1);
  }
  async function load(hand, run = false, last = false) {
    pause();
    const key = ++ticket;
    fetching?.abort();
    fetching = new AbortController();
    page = null;
    $("mrBoard").hidden = true;
    $("mrProgress").hidden = false;
    $("mrProgress").textContent = "正在还原牌局…";
    $("mrControls").disabled = true;
    $("mrMarks").replaceChildren();
    $("mrWhy").replaceChildren();
    try {
      const url = "/api/paipu/table_round?" + new URLSearchParams({entry_id:id,hand});
      const res = await fetch(url,{signal:fetching.signal,cache:"no-store"});
      const data = await res.json();
      if (key !== ticket || !$("matchReplay").open) return;
      if (!res.ok || !data.frames?.length) throw Error(typeof data.detail === "string" ? data.detail : "牌局数据不完整");
      page = data;
      $("mrHands").replaceChildren(...data.labels.map((label,i) => new Option(label,i+1)));
      $("mrHands").value = hand;
      $("mrMarks").textContent = data.markers.length ? "" : "本局没有已标记的决策。";
      data.markers.forEach((m,i) => {
        const btn = document.createElement("button");
        btn.className = "mr-btn " + m.grade;
        btn.dataset.n = i;
        btn.textContent = markerLabel(m) + (m.actual ? " · " + m.actual : "");
        btn.onclick = () => { pause(); draw(m.frame); };
        $("mrMarks").append(btn);
      });
      $("mrMarks").scrollLeft = 0;
      $("mrStep").max = page.frames.length - 1;
      $("mrControls").disabled = false;
      $("mrBoard").hidden = false;
      $("mrProgress").hidden = true;
      rescaleTableStage($("mrWrap"));
      draw(last ? page.frames.length-1 : 0);
      if (run) {
        auto = true;
        $("mrAuto").textContent = "暂停";
        schedule();
      }
    } catch (error) {
      if (key !== ticket) return;
      page = null;
      $("mrBoard").hidden = true;
      $("mrProgress").hidden = false;
      $("mrProgress").textContent = "回放未能打开。"+(error instanceof TypeError?"请检查电脑服务。":error.message)+" ";
      const retry = document.createElement("button");
      retry.className = "mr-btn";
      retry.textContent = "重试";
      retry.onclick = () => load(hand);
      $("mrProgress").append(retry);
    }
  }
  function replay(key) {
    if (!key) return;
    id = key;
    setMarksCollapsed(false);
    $("mrOpen").checked = false;
    $("mrHands").replaceChildren();
    $("matchReplay").showModal();
    void load(1);
  }
  function setMarksCollapsed(collapsed){
    $("mrMarks").hidden=collapsed;
    $("mrToggle").setAttribute("aria-expanded",String(!collapsed));
    $("mrToggle").textContent=collapsed?"我的决策 ▾":"收起决策";
    if(!collapsed && $("matchReplay").open){
      $("mrMarks").querySelector('[aria-current=true]')?.scrollIntoView({block:"nearest",inline:"nearest"});
    }
  }
  function mountReplay() {
    document.body.insertAdjacentHTML("beforeend", `
      <dialog id="matchReplay" class="mr-dialog" aria-label="整场回放">
        <header class="mr-flex">
          <strong>整场回放</strong>
          <select id="mrHands" aria-label="跳转局次"></select>
          <label><input id="mrOpen" type="checkbox"> 看三家暗牌</label>
          <label class="mr-speech"><input id="mrReplayVoice" type="checkbox"> 日语报牌</label>
          <button class="mr-btn" data-mr-audio></button>
          <button class="mr-btn" id="mrClose" autofocus>退出回放</button>
        </header>
        <div id="mrProgress" role="status"></div>
        <div id="mrBoard"><div id="mrWrap" class="table-wrap"></div></div>
        <div class="mr-flex mr-notes"><b>我的决策</b><button type="button" class="mr-btn" id="mrToggle" aria-controls="mrMarks" aria-expanded="true">收起决策</button><div id="mrMarks"></div><span id="mrWhy"></span></div>
        <fieldset id="mrControls" class="mr-flex">
          <button id="mrPrev" class="mr-btn" title="键盘 ←">上一步</button>
          <button id="mrAuto" class="mr-btn mr-primary">播放</button>
          <button id="mrNext" class="mr-btn" title="键盘 →">下一步</button>
          <select id="mrSpeed" aria-label="回放速度">
            <option value="0.5">慢速</option><option value="1" selected>正常</option><option value="2">2 倍</option>
          </select>
          <input type="range" id="mrStep" min="0" aria-label="回放进度">
          <output id="mrIndex" for="mrStep"></output>
        </fieldset>
      </dialog>`);
    mountTableStage("mrWrap","mr");
    new ResizeObserver(() => rescaleTableStage($("mrWrap"))).observe($("mrWrap"));
    $("mrToggle").onclick=()=>setMarksCollapsed(!$("mrMarks").hidden);
    matchMedia("(min-width:941px)").addEventListener("change",event=>{
      if(event.matches && $("mrMarks").hidden)setMarksCollapsed(false);
    });
    $("mrClose").onclick = () => $("matchReplay").close();
    $("matchReplay").onclose = () => {
      ticket++;
      fetching?.abort();
      pause();
      page = null;
      $("mrWhy").replaceChildren();
    };
    $("matchReplay").onkeydown = e => {
      if (!page || !["ArrowRight","ArrowLeft"].includes(e.key) || e.target.tagName === "SELECT") return;
      e.preventDefault();
      seek(position + (e.key === "ArrowRight" ? 1 : -1));
    };
    $("mrHands").onchange = e => load(Number(e.target.value));
    $("mrOpen").onchange = () => draw(position);
    $("mrPrev").onclick = () => seek(position-1);
    $("mrNext").onclick = () => seek(position+1);
    $("mrStep").oninput = e => { pause(); draw(Number(e.target.value)); };
    $("mrAuto").onclick = () => {
      if (!page || auto) return pause();
      if (position === page.frames.length-1 && page.hand === page.labels.length) return load(1,true);
      auto = true;
      $("mrAuto").textContent = "暂停";
      schedule();
    };
    document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
  }

  function mount() {
    const room = $("matchRoom");
    if (!room) return;
    room.innerHTML = `
      <div class="mr-options"><button id="mrDuel">对战</button><button id="mrStudy">教学</button></div>
      <div id="mrTip"></div>
      <div id="mrOld" class="mr-warn" hidden>当前窗口连接旧版服务。请从桌面快捷方式打开新版，使用音效和整场回放。</div>
      <div class="mr-standings">
        <div class="mr-flex"><strong id="mrRound"></strong><span id="mrCounter"></span></div>
        <div class="mr-rank mr-columns"><span>名次</span><span>座位</span><span></span><span>点数</span><span>对我点差</span></div>
        <div id="mrRanks"></div>
        <div id="mrTrail" hidden><div>最近动作<span>最新在右</span></div><div id="mrRecent"></div></div>
        <div class="mr-flex mr-foot"><span id="mrStorage"></span><button class="mr-btn" id="mrHistory">历史对战 ›</button></div>
      </div>
      <div class="mr-flex mr-audio">
        <input type="range" min="0" max="100" step="5" id="mrVolume" aria-label="对局音量">
        <output id="mrLevel" for="mrVolume"></output>
        <button class="mr-btn" id="mrTry" title="试听落牌和所选动作">试听</button>
      </div>
      <div class="mr-flex mr-channels">
        <label><input id="mrFx" type="checkbox"> 牌桌音效</label>
        <label><input id="mrVoice" type="checkbox"> 日语报牌</label>
        <select id="mrDemo" aria-label="试听动作">${Object.entries(calls).map(([v,label]) =>
          `<option value="${v}"${v === "reach" ? " selected" : ""}>试听 · ${label}</option>`).join("")}</select>
      </div>`;
    document.body.insertAdjacentHTML("beforeend", `
      <dialog class="mr-dialog" id="matchSetup" aria-labelledby="mrHeading">
        <strong id="mrHeading">开始一场新对局</strong>
        <div class="mr-config">
          <label for="modeSel">场次</label>
          <select id="modeSel"><option value="4p-red-half">半庄 · 东南场</option><option value="4p-red-east">东风场</option></select>
          <label for="mrMode">模式</label>
          <select id="mrMode"><option value="match">对战 · 收起辅助</option><option value="study">教学 · 可用提示和悔棋</option></select>
        </div>
        <div class="mr-flex"><b>三家 AI 难度</b><button class="mr-btn" id="mrMax">全部魂天</button></div>
        <div class="mr-config">${seats.slice(1).map((name,i) => `<label for="diff${i+1}">${name}</label>
          <select id="diff${i+1}">${DIFF_OPTS.map(([v,label]) => `<option value="${v}">${label}</option>`).join("")}</select>`).join("")}</div>
        <p id="mrWarning" role="status"></p>
        <div class="mr-flex"><button class="mr-btn" id="mrCancel" autofocus>返回</button><button class="mr-btn mr-primary" id="mrStart">开始对局</button></div>
      </dialog>`);
    $("soundSettings").append(room.querySelector(".mr-audio"),room.querySelector(".mr-channels"));
    mountReplay();
    $("mrDuel").onclick = () => mode(true);
    $("mrStudy").onclick = () => mode(false);
    $("mrHistory").onclick = () => { onMainModeChange("paipu"); setPaipuLibFilter("play"); };
    $("mrCancel").onclick = () => $("matchSetup").close();
    $("matchSetup").addEventListener("close",resumeMatchBots);
    $("matchReplay").addEventListener("close",resumeMatchBots);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) resumeMatchBots(); });
    $("mrMax").onclick = () => [0,1,2].forEach(i => { $("diff"+(i+1)).value = "konten"; });
    $("mrStart").onclick = begin;
    for (const event of ["pointerdown","keydown","click"]) {
      document.addEventListener(event, e => {
        if (!unlocked() && (active() || e.target.closest?.('[data-mode="play"],[data-action="match-replay"],#matchReplay'))) unlock();
      },true);
    }
    document.querySelectorAll("[data-mr-audio]").forEach(btn => {
      btn.onclick = () => changeAudio(!allowed());
    });
    $("mrVolume").oninput = e => { volume = Number(e.target.value); changeAudio(volume > 0); };
    $("mrFx").onchange = e => {
      effects = e.target.checked;
      changeAudio(effects || voice && allowed());
    };
    $("mrVoice").onchange = $("mrReplayVoice").onchange = e => {
      voice = e.target.checked;
      changeAudio(voice || effects && allowed());
    };
    $("mrTry").onclick = () => {
      changeAudio(true);
      void sound([{name:"tile"},{name:$("mrDemo").value}],true);
    };
    refreshSound();
    if (gState) sync(gState);
  }
  document.addEventListener("DOMContentLoaded", mount);
  const canStep = () => active() && !document.hidden && !$("preferences")?.open && !$("matchSetup")?.open && !$("matchReplay")?.open;
  return {competitive:() => duel, canStep, sync, setup, play, replay};
})();
