let pzStage = "all";
let pzNumChoices = 4;
let pzData = null;
let pzBestPick = null;      // letter ("A"~"D") in choice mode, or action_idx (number) in free mode
let pzWorstPick = null;
let pzRevealed = false;
let pzShowHiddenHands = false;
let pzLoading = false;
let faceRequest = null;
const openingSeeds = [8, 85, 156];
let openingCursor = 0;
let pzLoadGeneration = 0;
// Resolving a saved entry can take a second request before its puzzle job
// exists. Reserve the selection now, without blocking another library click.
let pzSavedOpen = null;
function beginSavedPuzzleOpen() {
  pzSavedOpen = { generation:pzLoadGeneration };
  return pzSavedOpen;
}
function savedPuzzleOpenCurrent(token) {
  return !!token && token === pzSavedOpen && token.generation === pzLoadGeneration;
}
function invalidateSavedPuzzleOpen() {
  pzSavedOpen = null;
}

const PZ_HISTORY_MAX = 20;
let pzHistory = [];
let pzHistIdx = -1;
// Older model and v1 practice records remain in their original storage keys.
const PZ_STATS_KEY = "meow_puzzles_2612_v1";
const PZ_WIN_STATS_KEY = PZ_STATS_KEY + "_win";
// One-time, non-destructive import. Keep earlier grades out of the current window.
for(const suffix of ["","_win"])try{
  const key=PZ_STATS_KEY+suffix;
  if(localStorage.getItem(key+".migrated"))continue;
  // Earlier local builds used a model-specific namespace. Only read the v2
  // practice bucket. Do not merge different histories if several are present.
  const keys=Object.keys(localStorage);
  const sources=keys.filter(k=>/^konten_dojo_[a-z]+_v\d+_pz_stats_v2(?:_win)?$/.test(k)
    && k.endsWith("_win")===Boolean(suffix));
  if(sources.length!==1)continue;
  const old=sources[0];
  const saved=JSON.parse(localStorage.getItem(old)||"null");
  if(Array.isArray(saved?.history)){
    const keep=saved.history.filter(r=>r?.primary==="Miai C 2612");
    const archive=keys.find(k=>k.startsWith(old+".") && k.endsWith("-original"));
    const frozen=archive?JSON.parse(localStorage.getItem(archive)||"null"):null;
    const prior=(Array.isArray(frozen?.history)?frozen.history:saved.history)
      .filter(r=>r&&!r.primary&&Number.isFinite(r.qLoss));
    if(prior.length)localStorage.setItem(key+".history", JSON.stringify({history:prior}));
    if(keep.length&&!localStorage.getItem(key))localStorage.setItem(key,JSON.stringify({score_version:MIAI_SCORE_VERSION,history:keep}));
  }
  localStorage.setItem(key+".migrated","1");
}catch{/* Storage may be read-only. */}
const PRACTICE_WINDOW_SIZE = 50;

// Track *seeing* a solution separately from answering or saving it. Imports
// create new objects and a new puzzle_id, but the original board survives.
// The second key also catches older snapshots without a replay seed.
const PZ_SEEN_KEY = "miao_practice_seen_v1";
function puzzlePositionKeys(p) {
  const keys = [];
  const replay = p?.replay, b = p?.board;
  const digest = value => {
    const s = JSON.stringify(value);
    let a = 2166136261, b = 5381;
    for (let i = 0; i < s.length; i++) {
      a = Math.imul(a ^ s.charCodeAt(i), 16777619);
      b = Math.imul(b, 33) ^ s.charCodeAt(i);
    }
    return (a >>> 0).toString(36) + "." + (b >>> 0).toString(36);
  };
  if (Number.isSafeInteger(replay?.seed)) {
    const steps = Array.isArray(replay.steps) ? replay.steps : [];
    keys.push("r" + digest([replay.seed, replay.pov_seat ?? 0, replay.init_state?.wall,
      steps.map(step => Object.entries(step ?? {}).sort())]));
  }
  if (Array.isArray(b?.human_hand) && b.human_hand.length && b.scores?.length === 4) {
    keys.push("b" + digest([b.human_hand, b.round_label, b.honba ?? 0, b.kyotaku ?? 0, b.scores,
      b.oya, b.dora_markers, b.live_left, b.last_tile, b.riichi_declared,
      b.melds?.map(ms => ms.map(m => [m.type,m.tiles])),
      b.discards?.map(ds => ds.map(d => [d.pai,!!d.tsumogiri,!!d.riichi]))]));
  }
  return keys;
}

function practiceDay(offset = 0) {
  const d = new Date();
  d.setDate(d.getDate()+offset);
  return d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");
}

function puzzleExposures() {
  try {
    const rows = JSON.parse(localStorage.getItem(PZ_SEEN_KEY) || "[]");
    return new Map(Array.isArray(rows) ? rows.filter(x => Array.isArray(x) && x.length === 2).slice(-512) : []);
  } catch { return new Map(); }
}

function hasSeenPuzzle(p, todayOnly = false) {
  const seen = puzzleExposures();
  return puzzlePositionKeys(p).some(k => todayOnly ? seen.get(k) === practiceDay() : seen.has(k));
}

function markPuzzleExposure(source, reason) {
  const keys = puzzlePositionKeys(source);
  if (!keys.length) return;
  // Mark only still-blind generated questions (including older positions in
  // the navigation stack). Re-opening an archive without revealing is safe.
  for (const entry of pzHistory) {
    const p = entry.data;
    if (entry.revealed || !p || p === source || p._imported || p.majsoul_meta || p._study ||
        p._practiceResult || (p === pzData && pzRevealed)) continue;
    if (!puzzlePositionKeys(p).some(k => keys.includes(k))) continue;
    p.assisted = true;
    if (reason === "takeover") p._assistedByTakeover = true;
    else p._assistedByCopy = true;
  }
  try {
    const seen = puzzleExposures();
    for (const k of keys) {
      seen.delete(k);
      seen.set(k,practiceDay());
    }
    localStorage.setItem(PZ_SEEN_KEY, JSON.stringify([...seen].slice(-512)));
  } catch { /* In-memory navigation remains protected with storage disabled. */ }
}

function loadPuzzleHistory(key = PZ_STATS_KEY) {
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (saved?.score_version !== MIAI_SCORE_VERSION || !Array.isArray(saved.history)) return [];
    return saved.history.filter(r => Number.isFinite(r?.qLoss) && r.qLoss >= 0
      && (r.modeN === 0 || r.modeN >= 4)).slice(-PRACTICE_WINDOW_SIZE);
  } catch (e) {
    console.warn("loadPuzzleHistory failed:", e);
    return [];
  }
}

let puzzlePractice = loadPuzzleHistory();
let winPractice = loadPuzzleHistory(PZ_WIN_STATS_KEY);

function resetPuzzleStats() {
  if (!puzzlePractice.length && !winPractice.length) {
    showToast("当前暂无计分记录");
    return;
  }
  if (!confirm("确定重置当前算法的何切练习与和牌取舍统计吗？旧版记录会保留。")) return;
  puzzlePractice = [];
  winPractice = [];
  try {
    localStorage.removeItem(PZ_STATS_KEY);
    localStorage.removeItem(PZ_WIN_STATS_KEY);
  } catch (e) {}
  renderPuzzleStats();
  showToast("已重置何切练习统计");
}

function summarizePractice(history) {
  let loss = 0, hits = 0, good = 0, bad = 0;
  for (const { qLoss } of history) {
    loss += qLoss / 200;
    if (qLoss === 0) hits++;
    if (qLoss < Q_BEST_MAX) good++;
    if (qLoss >= Q_BAD_MIN) bad++;
  }
  const count = history.length;
  const meanLoss = count ? loss / count : null;
  return {
    count, score: practiceScore(meanLoss), meanLoss,
    hitCount: hits, goodCount: good, badCount: bad,
  };
}

function isFreePuzzle() {
  return !!(pzData && pzData.mode === "free");
}

function isBestWorstPuzzle() {
  return false;
}

function resetPuzzlePicks() {
  pzBestPick = null;
  pzWorstPick = null;
  pzRevealed = false;
  pzShowHiddenHands = false;
}

function togglePuzzleHiddenHands() {
  if (pzLoading || !pzData || !pzData.hidden_hands) return;
  pzShowHiddenHands = !pzShowHiddenHands;
  if (pzShowHiddenHands && !pzRevealed) markPuzzleExposure(pzData, "hidden");
  if (pzShowHiddenHands && !pzRevealed && !pzData.assisted) {
    pzData.assisted = true;
    if (pzData._practiceReview) PracticeBook.assist(pzData);
    if(pzData._study) ReviewDesk.answer(pzData);
    showToast(pzData._study?"本题记为辅助，明天再练":"答题前查看了暗牌，本题不计入何切练习分");
  }
  renderPuzzle();
}

function setPuzzleStage(st) {
  if ((pzLoading && !faceRequest) || (msJob && exitMajsoulQueue(true)===false)) {
    document.getElementById("pzScenarioSel").value = pzStage;
    return;
  }
  pzStage = st;
  const sel = document.getElementById("pzScenarioSel");
  if (sel && sel.value !== st) sel.value = st;
  loadPuzzle(true);
}

function setPuzzleChoices(n) {
  if ((pzLoading && !faceRequest) || msJob?.study) {
    document.getElementById("pzChoiceSel").value = String(pzNumChoices);
    return;
  }
  n = n === 0 ? 0 : 4;
  pzNumChoices = n;
  const sel = document.getElementById("pzChoiceSel");
  if (sel && parseInt(sel.value, 10) !== n) sel.value = String(n);
  renderPuzzleStats();
  if (msJob) {
    loadMajsoulMistakeItem(msJobIdx);
    return;
  }
  loadPuzzle(true);
}

let pzPollTimer = null;

let pzDeepJobId = null;
let pzDeepTargetN = 0;
let pzDeepPollTimer = null;
let pzDeepRequest = 0;
// A face is a single server-issued or imported decision, never shared
// across tabs, accounts or new loads. Retain only completed hand runs.
const completedHands = new WeakMap();
function handKey(p, mode, ranked) {
  return JSON.stringify([p.puzzle_id,p.teacher_version,p.primary,requestedRollout(),
    getDeepRolloutTarget(),mode,p.board,p.replay?.pov_seat,p.replay?.ruleset,
    ranked.map(o=>[o.action_idx,o.pai,o.mjai_type,o.consumed,o.tsumogiri])]);
}

function engineForSamples(pz) {
  const row=Object.values(pz?.analysis||{})[0];
  return row ? (row.rollout_model || "miai") : (pz?.rollout_model || "miai");
}
function rolloutLabel() { return "Miai C"; }
function requestedRollout() {
  return typeof ModelUI === "undefined" ? "miai" : ModelUI.rollout();
}
function getDeepRolloutTarget() {
  if(typeof ModelUI !== "undefined")return ModelUI.target();
  return typeof Precision==="undefined"?200:Precision.target;
}

function stopPuzzlePoll() {
  if (pzPollTimer !== null) {
    clearTimeout(pzPollTimer);
    pzPollTimer = null;
  }
}

function stopDeepRolloutPoll(cancelServer = false) {
  if (typeof MatchStudy !== "undefined") MatchStudy.cancel();
  pzDeepRequest++;
  if (pzDeepPollTimer !== null) {
    clearTimeout(pzDeepPollTimer);
    pzDeepPollTimer = null;
  }
  const jobId = pzDeepJobId;
  pzDeepJobId = null;
  pzDeepTargetN = 0;
  if (pzData && (pzData.deep_status === "computing" || pzData.deep_status === "partial")) {
    pzData.deep_status = null;
    pzData.deep_progress = null;
    pzData.analysis_status = "cancelled";
  }
  if (cancelServer && jobId) {
    cancelDeepJob(jobId);
  }
}

function cancelDeepJob(jobId) {
  fetch("/api/puzzle_cancel_analysis?analysis_id=" + encodeURIComponent(jobId), { method: "POST" }).catch(() => {});
}

function showPairProgress(progress) {
  if (!pzRevealed) return;
  const button = document.getElementById("pzDeepBtn");
  if (button?.classList?.contains("running")) button.textContent = "取消 "+progress.join("/");
  for (const id of ["pzIntentHint","pzQuickResults"]) {
    const el = document.getElementById(id);
    if (el) {
      el.hidden = false;
      el.textContent = "小局推演 · " + progress.join(" / ") + " 组 · 完成后显示估计";
    }
  }
}

function pollDeepAnalysis(analysisId, targetPz, attempt = 0, key = null) {
  if (pzDeepPollTimer !== null) {
    clearTimeout(pzDeepPollTimer);
    pzDeepPollTimer = null;
  }
  if (!analysisId || pzDeepJobId !== analysisId || pzData !== targetPz) return;
  pzDeepPollTimer = setTimeout(async () => {
    pzDeepPollTimer = null;
    if (pzDeepJobId !== analysisId || pzData !== targetPz) return;
    try {
      const res = await fetch(`/api/puzzle_analysis/${encodeURIComponent(analysisId)}`);
      if (!res.ok) throw new Error("精算状态暂时不可用");
      const d = await res.json();
      attempt=0;
      if (pzDeepJobId !== analysisId || pzData !== targetPz) return;
      if (d.status === "ready") {
        const rows = Object.values(d.data || {});
        if (!rows.length || rows.some(row=>row.n_rollouts!==pzDeepTargetN ||
            row.perspective!==targetPz.perspective) ||
            displayCandidates(false).some(o=>!d.data[o.action_idx])) {
          stopDeepRolloutPoll();
          targetPz.analysis_status = "error";
          if (pzRevealed) renderPuzzle();
          return;
        }
        if (key) {
          if (!completedHands.has(targetPz)) completedHands.set(targetPz,new Map());
          completedHands.get(targetPz).set(key,d.data);
        }
        targetPz.analysis = d.data;
        targetPz.analysis_status = "ready";
        targetPz.analysis_progress = null;
        targetPz.n_rollouts = Object.values(d.data)[0]?.n_rollouts || pzDeepTargetN || targetPz.n_rollouts;
        targetPz.deep_status = "ready";
        targetPz.deep_progress = null;
        pzDeepJobId = null;
        if (pzRevealed) renderPuzzle();
        return;
      }
      if (["partial","computing"].includes(d.status) && d.progress && d.progress[0]!==targetPz.deep_progress?.[0]) {
        targetPz.deep_progress = d.progress;
        showPairProgress(d.progress);
      }
      if (["error", "not_found", "cancelled"].includes(d.status)) {
        if(d.status==="error" && d.data?.error?.includes?.("有效配对") && typeof showToast==="function")
          showToast(d.data.error);
        targetPz.deep_status = null;
        targetPz.analysis_status = d.status;
        targetPz.deep_progress = null;
        pzDeepJobId = null;
        if (pzRevealed) renderPuzzle();
        return;
      }
    } catch (e) {
      console.error(e);
    }
    if (pzDeepJobId === analysisId && attempt>=30) {
      stopDeepRolloutPoll(true);
      targetPz.analysis_status="timeout";
      if (pzRevealed) renderPuzzle();
    } else if (pzDeepJobId === analysisId) pollDeepAnalysis(analysisId, targetPz, attempt + 1, key);
  }, typeof Precision==="undefined"?450:Precision.delay(pzRevealed,targetPz.deep_progress,attempt));
}

function displayCandidates(withTrials = true) {
  const list = [...(pzData.ranked || [])];
  const chosen = isFreePuzzle() && getPickedOptionObj();
  if (chosen && !list.some(o => o.action_idx === chosen.action_idx)) list.push(chosen);
  // Include an explicitly simulated trial outside the four original rows.
  for (const o of (withTrials && pzData.all_legal) || []) {
    if (pzData.analysis?.[o.action_idx] && !list.some(x=>x.action_idx===o.action_idx)) list.push(o);
  }
  return list.sort((a, b) => b.q - a.q);
}

// A saved sample without perspective metadata must never be presented as a new public sample.
function currentPerspective(pz) {
  const rows = Object.values(pz.analysis || {});
  if (rows.length) {
    const mode = rows[0].perspective;
    return ["original", "public"].includes(mode) && rows.every(row => row.perspective === mode) ? mode : "archive";
  }
  return pz.perspective || "public";
}

function stopAutoRollout(pz) {
  if (!pz || !["computing","partial"].includes(pz.analysis_status)) return;
  stopPuzzlePoll();
  pz.analysis_status = "cancelled";
  if (pz.puzzle_id) fetch("/api/puzzle_cancel_analysis?preview_id=" +
    encodeURIComponent(pz.puzzle_id), {method:"POST"}).catch(()=>{});
}

async function triggerDeepRollout(perspective = null, fromButton = false) {
  if (fromButton && pzData && ["computing","partial"].includes(pzData.analysis_status) &&
      displayCandidates().every(o=>(pzData.ranked||[]).some(r=>r.action_idx===o.action_idx))) {
    stopAutoRollout(pzData);
    renderPuzzle();
    return;
  }
  if (typeof MatchStudy !== "undefined" && MatchStudy.running(pzData)) {
    showToast("终局推演进行中，可在「终局推演」中停止。");
    return;
  }
  if (pzLoading || !pzData || !pzRevealed) return;
  if (pzDeepJobId !== null || pzData.deep_status === "computing") {
    stopDeepRolloutPoll(true);
    renderPuzzle();
    return;
  }
  const canDeep = !!(pzData.puzzle_id || (pzData.replay && pzData.replay.seed !== undefined));
  if (!canDeep) {
    if (typeof showToast === "function") showToast("当前题目缺少读档信息，无法运行深度精算");
    return;
  }
  stopPuzzlePoll();
  const targetPz = pzData;
  const request = ++pzDeepRequest;
  const picked = isFreePuzzle() ? getPickedOptionObj() : null;
  const ranked = displayCandidates(false);
  const comparison = typeof decisionReview !== "undefined" &&
    decisionReview.selected(targetPz,getPickedOptionObj())?.other;
  if (comparison && !ranked.some(o=>o.action_idx===comparison.action_idx)) ranked.push(comparison);
  const current = currentPerspective(targetPz);
  const desired = (perspective || current) === "original" ? "original" : "public";
  const key = handKey(targetPz,desired,ranked);
  targetPz.perspective = desired;
  const prior = completedHands.get(targetPz)?.get(key);
  if (prior) {
    targetPz.analysis = prior;
    targetPz.analysis_status = "ready";
    targetPz.deep_status = null;
    targetPz.n_rollouts = Object.values(prior)[0].n_rollouts;
    renderPuzzle();
    return;
  }
  const targetN = getDeepRolloutTarget();
  if (typeof invalidatePrewarm === "function") invalidatePrewarm();
  targetPz.analysis = null;
  targetPz.deep_status = "computing";
  targetPz.rollout_model = requestedRollout();
  targetPz.analysis_status = "pending";
  targetPz.deep_progress = [0, targetN];
  renderPuzzle();
  try {
    const res = await fetch("/api/puzzle_deep_analysis", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        puzzle_id: targetPz.puzzle_id || null,
        replay: targetPz.replay || null,
        ranked,
        picked_option_key: picked?.option_key ?? picked?.action_idx ?? null,
        perspective: desired,
        n_rollouts: targetN,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "启动深度精算失败");
    }
    const d = await res.json();
    if (pzData !== targetPz || request !== pzDeepRequest) {
      if (d.analysis_id) cancelDeepJob(d.analysis_id);
      return;
    }
    pzDeepJobId = d.analysis_id;
    targetPz.rollout_model = d.rollout_model || "miai";
    pzDeepTargetN = d.n_rollouts || targetN;
    targetPz.deep_progress = [0, pzDeepTargetN];
    renderPuzzle();
    pollDeepAnalysis(pzDeepJobId, targetPz, 0, key);
  } catch (e) {
    if (pzData !== targetPz || request !== pzDeepRequest) return;
    console.error(e);
    targetPz.analysis_status = "error";
    targetPz.deep_status = null;
    targetPz.deep_progress = null;
    pzDeepJobId = null;
    if (typeof showToast === "function") showToast(e.message || "深度精算启动失败");
    if (pzData === targetPz) renderPuzzle();
  }
}

function pollPuzzleAnalysis(puzzleId, attempt = 0) {
  stopPuzzlePoll();
  const active = () => pzData?.puzzle_id === puzzleId && ["computing","partial"].includes(pzData.analysis_status);
  if (!puzzleId || !active()) return;
  pzPollTimer = setTimeout(async () => {
    pzPollTimer = null;
    if (!active()) return;
    try {
      const res = await fetch(`/api/puzzle_analysis/${encodeURIComponent(puzzleId)}`);
      if (!res.ok) throw new Error("推演状态暂时不可用");
      const d = await res.json();
      attempt=0;
      if (!active()) return;
      if (d.status === "ready" && d.data) {
        pzData.analysis = d.data;
        pzData.analysis_status = "ready";
        pzData.analysis_progress = null;
        if (pzRevealed) renderPuzzle();
        return;
      }
      if (d.status === "partial" && d.progress) {
        pzData.analysis_progress = d.progress;
        showPairProgress(d.progress);
      }
      if (["error", "not_found", "cancelled"].includes(d.status)) {
        if(d.status==="error" && d.data?.error?.includes?.("有效配对") && typeof showToast==="function")
          showToast(d.data.error);
        pzData.analysis_status = d.status;
        if (pzRevealed) renderPuzzle();
        return;
      }
    } catch (e) {
      console.error(e);
    }
    if (active() && attempt>=30) {
      pzData.analysis_status="timeout";
      if(pzRevealed)renderPuzzle();
    } else if (active()) pollPuzzleAnalysis(puzzleId, attempt + 1);
  }, typeof Precision==="undefined"?450:Precision.delay(pzRevealed,pzData.analysis_progress,attempt));
}

function syncCurrentPuzzleHistory() {
  const entry = pzHistory[pzHistIdx];
  // The selectors or queue may already point at an incoming question.
  if (pzData && entry?.data === pzData) {
    Object.assign(entry, {
      bestPick: pzBestPick,
      worstPick: pzWorstPick,
      revealed: pzRevealed,
    });
  }
}

function pushPuzzleToHistory(job = null, itemIndex = 0) {
  if (!pzData) return;
  if (!job?.study && pzHistIdx < pzHistory.length - 1) {
    pzHistory = pzHistory.slice(0, pzHistIdx + 1);
  }
  const entry = {
    data: pzData,
    job, itemIndex,
    stage: pzStage,
    choices: pzNumChoices,
    bestPick: pzBestPick,
    worstPick: pzWorstPick,
    revealed: pzRevealed,
  };
  // A skipped question can load later. Inserting it must not discard
  // answers or pending tickets for the rest of this fixed review deck.
  const before = job?.study ? pzHistory.findIndex(e=>e.itemIndex>itemIndex) : -1;
  if(before>=0){
    pzHistory.splice(before,0,entry);
    pzHistIdx=before;
    return;
  }
  pzHistory.push(entry);
  if (pzHistory.length > PZ_HISTORY_MAX) {
    pzHistory.shift();
  }
  pzHistIdx = pzHistory.length - 1;
}

function syncPuzzleNavigation() {
  const next = document.getElementById("genPuzzleBtn");
  if (next && !pzLoading) {
    next.disabled = false;
    next.textContent = msJob?.returnToLibrary && msJobIdx+1===msJob.items.length ? (msJob.returnToReview?"返回复盘":"返回牌谱") : msJob?.returnToPlay && msJobIdx+1===msJob.items.length ? "返回结算" : msJob?.study && msJobIdx+1===msJob.items.length ? "本轮小结" : msJob && msJobIdx + 1 < msJob.items.length && msJob.review_grade!=="mid" ? "下一错题 →" : "下一题 →";
  }
  const prev = document.getElementById("prevPzBtn");
  if (prev) prev.disabled = pzLoading || pzHistIdx <= 0;
}

function restorePuzzleContext(entry) {
  if (!entry) return;
  msJob = entry.job;
  msJobIdx = entry.itemIndex;
  if(msJob?.study)msJob.loadError=null;
  pzStage = entry.stage;
  pzNumChoices = entry.choices === 0 ? 0 : 4;
  document.getElementById("pzScenarioSel").value = pzStage;
  document.getElementById("pzChoiceSel").value = String(pzNumChoices);
  syncPuzzleNavigation();
}

function restorePuzzleFromHistory(idx) {
  if (idx < 0 || idx >= pzHistory.length) return;
  invalidateSavedPuzzleOpen();
  stopPuzzlePoll();
  stopDeepRolloutPoll(true);
  pzHistIdx = idx;
  const entry = pzHistory[idx];
  restorePuzzleContext(entry);
  pzData = entry.data;
  pzBestPick = entry.bestPick;
  pzWorstPick = entry.worstPick;
  pzRevealed = entry.revealed;
  pzShowHiddenHands = false;
  renderPuzzle();
  if (pzData && pzData.puzzle_id && ["computing", "partial"].includes(pzData.analysis_status)) {
    pollPuzzleAnalysis(pzData.puzzle_id);
  }
}

function prevPuzzle() {
  if (pzLoading || pzHistIdx <= 0) return;
  syncCurrentPuzzleHistory();
  restorePuzzleFromHistory(pzHistIdx - 1);
}

function clearPuzzleAnswers() {
  document.getElementById("pzTableWrap")?.querySelectorAll?.(".pz-choice-weight").forEach(el=>el.remove());
  if(typeof Workspace!=="undefined") Workspace.answer(false);
  const quick=document.getElementById("pzQuickResults");
  if(quick){quick.hidden=true;quick.innerHTML="";}
  if (typeof PracticeBook !== "undefined") PracticeBook.strip(null);
  if(typeof CoachTraining!=="undefined") CoachTraining.card(null,null);
  if (typeof decisionReview !== "undefined") decisionReview.render(null);
  if (typeof RankPanel !== "undefined") RankPanel.puzzle(null,null);
  const verdict = document.getElementById("pzVerdictPill");
  if (verdict) { verdict.className = "verdict-pill"; verdict.textContent = ""; }
  const samples = document.getElementById("pzIntentHint");
  if (samples) samples.textContent = "";
  const deepBtn = document.getElementById("pzDeepBtn");
  if (deepBtn) deepBtn.style.display = "none";
  const answer = document.getElementById("pzAnswerPanel");
  if (answer) answer.innerHTML = "";
  const wrap = answer?.closest?.(".pz-scroll-wrap");
  if (wrap) wrap.scrollTop = 0;
}

async function loadPuzzle(forceNew = false, variant = null) {
  if (pzLoading && !(forceNew && faceRequest)) return;
  faceRequest?.abort();
  syncCurrentPuzzleHistory();
  if (!forceNew && !msJob?.study && pzHistIdx >= 0 && pzHistIdx < pzHistory.length - 1) {
    restorePuzzleFromHistory(pzHistIdx + 1);
    return;
  }
  if (msJob && !forceNew) {
    if (msJobIdx + 1 < msJob.items.length) {
      await loadMajsoulMistakeItem(msJobIdx + 1);
      return;
    }
    if(msJob.returnToPlay||msJob.returnToLibrary)return PlayReview.back();
    if(msJob.study)return ReviewDesk.finish(msJob);
    showToast("本场雀魂错题已全部完成，已切回常规何切");
    exitMajsoulQueue(true);
  }
  stopPuzzlePoll();
  stopDeepRolloutPoll(true);
  const generation = ++pzLoadGeneration;
  const controller = faceRequest = new AbortController();
  clearPuzzleAnswers();
  pzLoading = true;
  const btn = document.getElementById("genPuzzleBtn");
  btn.textContent = "生成中…";
  btn.disabled = true;
  const prevBtn = document.getElementById("prevPzBtn");
  if (prevBtn) prevBtn.disabled = true;
  const pill = document.getElementById("pzStepPill");
  if (pill) pill.className = "pz-step-pill";
  const optsEl = document.getElementById("pzOptions");
  optsEl.className = "pz-options";
  optsEl.innerHTML = `<span style="grid-column:1/-1;color:#fde68a;font-size:12.5px;">正在抽取高质量何切局面…</span>`;
  try {
    const opening = pzStage === "opening";
    const scenario = opening && (variant || {seed:openingSeeds[openingCursor % openingSeeds.length], wind:0});
    const payload = opening ? {seed:scenario.seed, init_state:{oya:0, round_wind:scenario.wind},
      ruleset:"mjsoul", max_choices:pzNumChoices} : {stage:pzStage, num_choices:pzNumChoices};
    const res = await fetch(opening ? "/api/import_as_puzzle" : "/api/puzzle", {
      signal:controller.signal,
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const error = await res.json().catch(() => ({}));
      throw new Error(typeof error.detail === "string" ? error.detail : "生成失败，请点「下一题」重试");
    }
    const data = await res.json();
    if (generation !== pzLoadGeneration) return;
    if (opening) {
      const b = data.board;
      const signature = JSON.stringify([b.oya,b.kyotaku,b.honba,b.human_hand,b.dora_markers,b.seat_winds,b.scores,b.live_left,b.discards,b.melds]);
      if (!b.round_label.startsWith(scenario.wind ? "南" : "东") || b.seat_winds[0]!=="东" ||
          b.human_hand.filter(t=>t==="S").length!==1 || b.human_hand.length!==14 ||
          !data.all_legal.some(o=>o.pai==="S") ||
          !data.all_legal.some(o=>/^[19][mps]$/.test(o.pai) &&
            b.human_hand.filter(t=>t[1]===o.pai[1] && Math.abs(Number(t[0])-Number(o.pai[0]))<=2).length===1) ||
          (variant && signature!==variant.signature)) throw Error("开局条件不一致，已停止对照。");
      data._opening = {...scenario,signature};
      data._imported = true;
      if (!variant) openingCursor++;
    }
    pzData = data;
    resetPuzzlePicks();
    pushPuzzleToHistory();
    renderPuzzle();
    if (pzData.puzzle_id && ["computing", "partial"].includes(pzData.analysis_status)) {
      pollPuzzleAnalysis(pzData.puzzle_id);
    }
  } catch (e) {
    if (generation !== pzLoadGeneration) return;
    const message=e instanceof TypeError?"连接中断，请检查电脑服务后重试。":e.message;
    if (pzData) {
      restorePuzzleContext(pzHistory[pzHistIdx]);
      renderPuzzle();
      if (["computing","partial"].includes(pzData.analysis_status)) pollPuzzleAnalysis(pzData.puzzle_id);
      showToast(message + " 仍显示上一题。");
    } else {
      optsEl.replaceChildren();
      const retry=document.createElement("button");
      retry.className="pz-retry";
      retry.textContent=message+" · 重新抽题";
      retry.onclick=()=>loadPuzzle();
      optsEl.append(retry);
    }
  } finally {
    if (faceRequest === controller) faceRequest = null;
    if (generation === pzLoadGeneration) {
      pzLoading = false;
      syncPuzzleNavigation();
    }
  }
}

function computePuzzleQLoss(bestOpt, worstOpt) {
  const bestQ = pzData.ranked[0].q;
  if (isBestWorstPuzzle()) {
    const worstQ = pzData.ranked[pzData.ranked.length - 1].q;
    return 0.5 * (Math.max(0, bestQ - bestOpt.q) + Math.max(0, worstOpt.q - worstQ));
  }
  return Math.max(0, bestQ - bestOpt.q);
}

function togglePuzzleStatsPop() {
  if (typeof PracticeBook !== "undefined") PracticeBook.render();
  toggleDockPopover("pzStatsPop");
}

// Grade only actions the user could actually select. A single-choice
// preview can omit entirely legal discards that are offered in free mode.
function practiceProfile(question, choices) {
  const types = new Set(choices.map(o => o.mjai_type));
  const board = question.board || {};
  const pressure = board.riichi_declared?.slice(1).some(Boolean) ||
    board.melds?.slice(1).some(ms => ms.filter(m => m.type !== "ankan").length >= 2);
  const topic = types.has("hora") ? "win" : types.has("reach") ? "riichi" :
    types.has("none") ? "call" : pressure ? "pressure" : "discard";
  const qs = choices.map(o => o.q);
  if (qs.length < 2 || !qs.every(Number.isFinite)) return null;
  const best = Math.max(...qs);
  const good = qs.filter(q => best - q < Q_BEST_MAX).length;
  return {
    topic, multiple:good > 1, hasBad:best - Math.min(...qs) >= Q_BAD_MIN,
    allGood:good === choices.length,
  };
}

function practiceBreakdown(history, open) {
  // Records saved before the split still belong in the overall score. Do
  // not infer which choices were shown from the selected answer's loss.
  const rows = history.filter(r => typeof r.multiple === "boolean" && typeof r.hasBad === "boolean");
  if (!rows.length) return "";
  const line = (name, filter) => {
    const s = summarizePractice(rows.filter(filter));
    if (!s.count) return "";
    return `<tr><th scope="row">${name}</th><td>${s.count}</td>
      <td>${formatPracticeScore(s.score)}</td><td>${formatPracticeRate(100*s.goodCount/s.count)}</td>
      <td>${formatPracticeRate(100*s.badCount/s.count)}</td></tr>`;
  };
  const categories = [["discard","常规切牌"],["pressure","受压切牌"],["call","鸣牌取舍"],
    ["riichi","立直判断"]];
  return `<section class="rk-panel"><details class="rk-main" id="pzBreakdown"${open?" open":""}>
    <summary><b>按决策与选项分组</b><strong>${rows.length} 题</strong></summary>
    <div class="rk-body"><table><thead><tr><th>决策类型</th><th>题数</th><th>操作分</th>
      <th>妙手率</th><th>恶手率</th></tr></thead>
      <tbody>${categories.map(([k,name]) => line(name,r=>r.topic===k)).join("")}</tbody>
      <tbody class="rk-target">${line("唯一妙手", r=>!r.multiple)}${line("多种妙手", r=>r.multiple)}</tbody>
      <tbody>${line("含恶手选项", r=>r.hasBad)}${line("无恶手选项", r=>!r.hasBad)}</tbody>
      <tbody class="rk-target">${line("四选一", r=>r.modeN===4)}${line("自由切", r=>r.modeN===0)}</tbody>
    </table><small>同一题分别按决策、妙手数量、是否有恶手选项与题型统计。受压指他家立直或两组以上明副露。
      ${rows.length < history.length ? "旧题缺少分组信息，仍保留在总分中。" : ""}比较进步时，请看同类题和样本量。</small>
    </div></details></section>`;
}

function renderPuzzleStats() {
  if (typeof PracticeBook !== "undefined") PracticeBook.render();
  const active=puzzlePractice;
  let legacy=[];
  try{
    const frozen=JSON.parse(localStorage.getItem(PZ_STATS_KEY+".history")||"null");
    if(Array.isArray(frozen?.history))legacy=frozen.history;
  }catch{}
  const summary = summarizePractice(active);
  const wins = summarizePractice(winPractice);
  const recent10 = active.slice(-10).map(r => verdictFromQLoss(r.qLoss));
  renderRecentPipsPill("pzStatsPill", recent10, (ok, len) =>
    `练习分 ${formatPracticeScore(summary.score)} · 近 ${len} 道计分题妙手 ${ok} 题 · 和牌取舍另计 ${wins.count} 题 · 点击查看统计与错题本`
  );
  const stageLine = (k, shortName) => {
    const stage = active.filter(r => r.stage === k);
    const good = stage.filter(r => r.qLoss < Q_BEST_MAX).length;
    const p = formatPracticeRate(stage.length ? 100 * good / stage.length : null);
    return `<div class="stage-line" title="${shortName}妙手率"><span>${shortName}</span><span><b>${p}</b><small>${good}/${stage.length}</small></span></div>`;
  };
  const overview=document.getElementById("practiceSummary");
  if(overview){
    overview.hidden=!summary.count;
    overview.innerHTML=`<span>最近 ${summary.count} 道计分题 <b>查看记录 ›</b></span>
      <span>练习分 <strong>${formatPracticeScore(summary.score)}</strong></span>
      <span>妙手 <strong>${summary.goodCount}</strong></span>
      <span>恶手 <strong>${summary.badCount}</strong></span>`;
  }
  const statsEl = document.getElementById("pzStageStats");
  if (statsEl) {
    statsEl.innerHTML = renderPracticeCardHtml({
      ...summary,
      policy:true,
      heroTitle: "Miai C 何切练习分",
      unit: "题",
      showReset: true,
      rightRowsHtml:
        stageLine("efficiency", "牌效")
        + stageLine("call", "鸣牌")
        + stageLine("riichi", "立直")
        + stageLine("defense", "避铳")
        + stageLine("all_last", "南四")
        + stageLine("avoid_four", "避四"),
      note: `${legacy.length?"早期记录 "+legacy.length+" 题，妙手 "+summarizePractice(legacy).goodCount+" 题。已归档，不计入当前窗口。<br>":""}常规练习取最近 ${PRACTICE_WINDOW_SIZE} 道四选一与自由切计分题。上表列出各场景的妙手率。导入、全妙手、同局重复、答前看暗牌、接管或已看副本答案均不计分。<br>
        <b>和牌取舍单列</b> · ${wins.count} 题 · 妙手 ${wins.goodCount} 题 · 操作分 ${formatPracticeScore(wins.score)}。<br>
        和牌与见逃的训练差可能很大，单独统计最近 ${PRACTICE_WINDOW_SIZE} 题。`,
    }) + practiceBreakdown(active, statsEl.querySelector?.("#pzBreakdown")?.open);
  }
}

function getPickedOptionObj() {
  if (!pzData || pzBestPick === null) return null;
  if (isFreePuzzle()) {
    const pool = pzData.all_legal || pzData.ranked || [];
    return pool.find(o => o.action_idx === pzBestPick) || null;
  }
  return (pzData.options || []).find(o => o.letter === pzBestPick) || null;
}

const PZ_METRIC_KEY = "meow_candidate_metric";
const PZ_METRICS = { rating: "单手分", weight: "相对权重", gap: "评价差" };
let puzzleMetric = "rating";
try {
  const saved = localStorage.getItem(PZ_METRIC_KEY);
  if (Object.hasOwn(PZ_METRICS, saved)) puzzleMetric = saved;
} catch { /* In private windows the selection lasts until reload. */ }

function setPuzzleMetric(mode) {
  if (!Object.hasOwn(PZ_METRICS, mode)) return;
  puzzleMetric = mode;
  try { localStorage.setItem(PZ_METRIC_KEY, mode); } catch {}
  renderPuzzle();
}

function puzzleMetricControls(mode, legacy) {
  const buttons = Object.entries(PZ_METRICS).filter(([key]) => !(legacy && key === "rating"))
    .map(([key, label]) => `<button type="button" aria-pressed="${key === mode}"
      onclick="setPuzzleMetric('${key}')">${label}</button>`).join("");
  const ai=typeof pzData!=="undefined"&&pzData?.primary;
  const hint = ai?"Miai C 权重与训练差 ·":mode === "rating" ? "换算分，近似首选也算妙手。"
    : mode === "weight" ? "权重随选项变化，不代表概率。"
    : legacy ? "沿用旧存档的评价差。" : "训练差越小越接近首选。";
  return `<div class="pz-metric-switch" role="group" aria-label="候选评价显示方式">${buttons}</div>
    <details class="pz-metric-help"><summary>${hint} 推演说明</summary>
      ${ai?"训练差由本站按权重换算。首选为 0，其他动作按 1 减去与首选的权重比，最低接近 0。权重低于 1% 时，每下降一个数量级，在 1 的基础上加 1，最多为 9。单手分 = 100 ÷ (1 + 训练差)。<br>":""}
      收支按题面到本局结算的净增减取平均，含立直棒、本场和流局。和与铳分别为和牌、放铳的局数占已结算局数的比例。打点只平均和牌的手牌得点，含一发和里宝，扣除本场与供托。未和牌时显示「—」。<br>
      实战视角根据公开信息估计未知手牌与牌山，原局手牌固定三家暗牌再洗未知牌山。候选在相同样本中比较，本页统计只到本局结束。终局推演在「顺位与避四」单独运行，均不参与动作评分。展开样本行可查看抽样误差，不包含推演假设带来的偏差。旧存档保留原值。
    </details>`;
}

function puzzleCandidateMetric(list, index, mode, weights, legacy) {
  const best = list[0].q, q = list[index].q;
  if (mode!=="weight" && Number.isFinite(list[index].miai_prob)){
    const metric=mode==="gap"?actionGap(best,q):candidateRating(best,q);
    return {...metric,tip:"Miai C 训练差 "+(best-q).toFixed(3)+"，单手分 = 100 ÷ (1 + 训练差)。"};
  }
  if (mode === "gap") return actionGap(best, q, legacy);
  if (mode !== "weight") return candidateRating(best, q, legacy);
  if(Number.isFinite(list[index].miai_prob))return {width:100*list[index].miai_prob,text:TeacherUI.pct(list[index].miai_prob),tip:"Miai C 在全部合法动作中的权重"};
  const w = weights[index];
  return {
    width: w ?? 0,
    text: w > 0 && w < 0.05 ? "<0.1%" : formatPracticeRate(w),
    tip: "在下列选项中的相对推荐权重，非和牌率。" + actionGap(best, q, legacy).text,
  };
}

function rolloutSummary(map, expected, options = null) {
  const rows = options ? options.map(o => map?.[o.action_idx]) : Object.values(map || {});
  const samples = rows.map(r => r?.n_rollouts).filter(Number.isFinite);
  const lo = samples.length ? Math.min(...samples) : expected;
  const hi = samples.length ? Math.max(...samples) : expected;
  const missing = rows.length - samples.length;
  return { min: missing ? 0 : lo, label: samples.length ? (lo === hi ? lo : lo + "–" + hi)
    + (missing ? " 组 · 缺 " + missing + " 项" : " 组/项") : "" };
}

// A zero observed rate is still uncertain, especially in the initial small batch.
function rateInterval95(count, n) {
  if (!Number.isInteger(n) || n < 1 || !Number.isInteger(count) || count < 0 || count > n) return "—";
  const z = 1.96;
  const p = count / n, denom = 1 + z * z / n;
  const center = (p + z * z / (2 * n)) / denom;
  const radius = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom;
  return formatPracticeRate(100 * Math.max(0, center - radius)) + "–" +
    formatPracticeRate(100 * Math.min(1, center + radius));
}

function perspectiveControls(canDeep, running) {
  const current = currentPerspective(pzData);
  const names = { public: "实战视角", original: "原局手牌", archive: "旧存档" };
  const next = current === "public" ? "original" : "public";
  const switcher = canDeep && !running
    ? `<button type="button" onclick="triggerDeepRollout('${next}')">切换至${names[next]} →</button>` : "";
  const note = current === "public" ? "按可见信息估计未知牌"
    : current === "original" ? "固定三家暗牌，重洗未知牌山" : "原采样方式未标注";
  return `<div class="pz-perspective ${current}"><span><b>${names[current]}</b> · ${note}</span>${switcher}</div>`;
}

function freeActionOrder(options) {
  // Legal actions arrive sorted by value. Never use the score/rank as a tiebreaker.
  const order = ["hora", "reach", "pon", "chi", "daiminkan", "ankan", "kakan", "ryukyoku", "none"];
  const key = o => [o.mjai_type, o.pai, ...(o.consumed || []).slice().sort(), o.label].join("/");
  return options.filter(o => o.mjai_type !== "dahai").sort((a, b) =>
    order.indexOf(a.mjai_type) - order.indexOf(b.mjai_type) || key(a).localeCompare(key(b), "zh-CN"));
}

function pairedIncomeLine(an, reference) {
  const p = an?.paired_income;
  if (!p || !reference || p.reference_idx !== reference.action_idx || an.action_idx === p.reference_idx ||
      !Number.isSafeInteger(p.reference_idx) || !Number.isSafeInteger(p.n) || p.n < 2 ||
      p.n !== an.n_rollouts || p.n !== reference.n_rollouts || an.n_attempted !== reference.n_attempted ||
      !["public", "original"].includes(an.perspective) ||
      an.perspective !== reference.perspective || an.ruleset !== reference.ruleset ||
      !Number.isSafeInteger(p.different) || p.different < 0 || p.different > p.n ||
      (p.different === 0 && (p.mean !== 0 || p.interval != null)) ||
      ![p.mean, an.mean_delta, reference.mean_delta].every(Number.isSafeInteger) ||
      Math.abs(an.mean_delta - reference.mean_delta - p.mean) > 1) return "";
  const points = x => (x > 0 ? "+" : "") + x;
  let note = p.n < 20 ? "样本少，暂不估区间" : "差值无波动，暂不估区间";
  if (p.interval != null) {
    if (p.n < 20 || !Array.isArray(p.interval) || p.interval.length !== 2 ||
        !p.interval.every(Number.isSafeInteger)) return "";
    const [lo, hi] = p.interval;
    if (lo > p.mean || hi < p.mean || lo >= hi) return "";
    note = "约 95% 区间 " + points(lo) + " 至 " + points(hi) +
      (lo <= 0 && hi >= 0 ? " · 难分高低" : "");
  }
  return '<div class="intent-pair" title="同一组牌山逐盘比较本局净收支。' +
    p.n + ' 组中有 ' + p.different + ' 组收支不同。区间只反映抽样波动，不能替代模型的顺位判断。">' +
    '较首选 <b>' + points(p.mean) + ' 点/局</b> · ' + note + '</div>';
}

function renderRolloutMetrics(an, reference) {
  const n = an.n_rollouts;
  if (n === 0) return '<div class="intent-metrics">暂无已结算样本，无法估计</div>';
  const settled = Object.hasOwn(an, "mean_delta");
  const delta = settled ? an.mean_delta : an.robust_ev;
  const points = settled ? an.mean_win_points : an.robust_win_pts;
  const showPts = Number.isFinite(points) && points > 0;
  const evText = Number.isFinite(delta) ? (delta > 0 ? "+" : "") + delta : "—";
  const evColor = delta > 0 ? "#4ade80" : delta < 0 ? "#f87171" : "#cbd5e1";
  const label = Number.isInteger(n) ? n + " 盘" : "样本数未知";
  const rate=(count,percent)=>settled && n===1 && Number.isInteger(count)?count+" / 1":formatPracticeRate(percent);
  const counts = settled && Number.isInteger(an.wins) && Number.isInteger(an.deal_ins)
    ? " · 和 " + an.wins + " 盘 · 铳 " + an.deal_ins + " 盘" : "";
  const skipped = Number.isInteger(an.n_attempted) && an.n_attempted > n ? " · 排除 " + (an.n_attempted - n) + " 盘" : "";
  const summary = (settled ? "已结算 " : "旧折算 ") + label + counts + skipped;
  const se = Number.isFinite(an.mean_delta_se) && an.mean_delta_se >= 0 && n > 1
    ? "收支标准误约 " + Math.round(an.mean_delta_se) + " 点。<br>" : "";
  const details = counts && n > 0
    ? `<details class="intent-samples" data-sample="${Number.isInteger(an.action_idx) ? an.action_idx : ""}"><summary>${summary}</summary>
      ${se}95% 抽样区间（Wilson）<br>和 ${rateInterval95(an.wins, n)} · 铳 ${rateInterval95(an.deal_ins, n)}</details>`
    : `<div class="intent-samples">${summary}</div>`;
  return `<div class="intent-metrics">
    <span title="${settled ? "每盘平均实际净收支" : "旧版满贯以上折算后的局收支"}">收支 <b style="color:${evColor};">${evText}</b></span>
    <span title="和牌局数 ÷ 已结算局数">和 <b class="m-win">${rate(an.wins,an.win_rate)}</b></span>
    <span title="放铳局数 ÷ 已结算局数，一炮多响计一次">铳 <b class="m-deal${an.deal_in_rate >= 15 ? "" : " low"}">${rate(an.deal_ins,an.deal_in_rate)}</b></span>
    <span title="${settled ? "和牌平均打点，含一发及里宝，不含本场和供托" : "旧版去一发及里宝、满贯以上折算的参考值"}">打点 <b class="m-pts">${showPts ? points : "—"}</b></span>
  </div>${pairedIncomeLine(an, reference)}${details}`;
}

function renderPuzzle() {
  if (!pzData) return;
  const b = pzData.board;
  const round = document.getElementById("pzRound");
  if(round)round.textContent = [b.round_label,b.honba&&!b.round_label?.includes("本")?b.honba+" 本场":"",
    Number.isInteger(b.turn)?b.turn+" 巡":""].filter(Boolean).join(" · ");
  const dt = b.dora_tiles;
  const freeMode = isFreePuzzle();

  const allPool = freeMode ? (pzData.all_legal || pzData.options || []) : (pzData.options || []);
  const pzCanWin = (pzData.all_legal || allPool).some(o => o.mjai_type === "hora");
  const revealHands = (pzShowHiddenHands && pzData.hidden_hands) ? pzData.hidden_hands : null;
  renderSharedTable("pz", b, pzData.shanten, pzData.waits, pzData.at_furiten, pzCanWin, revealHands);

  const pill = document.getElementById("pzStepPill");
  if (pill) {
    pill.className = "pz-step-pill";
    pill.innerHTML = "";
  }

  const pickedObj = pzRevealed ? getPickedOptionObj() : null;
  if (typeof PracticeBook !== "undefined") PracticeBook.strip(pzData);
  if (typeof CoachTraining !== "undefined") CoachTraining.card(pzData,pickedObj);
  if (typeof decisionReview !== "undefined") decisionReview.render(pzData, pickedObj);
  if (typeof RankPanel !== "undefined") RankPanel.puzzle(pzData, pickedObj);

  // Map discard option pai -> option object
  const discardOptByPai = {};
  const sourceOpts = freeMode ? (pzData.all_legal || []) : (pzData.options || []);
  for (const opt of sourceOpts) {
    if (opt.mjai_type === "dahai" && opt.pai && !discardOptByPai[opt.pai]) {
      discardOptByPai[opt.pai] = opt;
    }
  }
  const best = pzData.ranked[0];
  const gradeOf = opt => candidateGrade(best.q - opt.q, opt.action_idx === best.action_idx, pzData._legacyScores);
  const taggedPais = new Set();

  // Render hand tiles
  const hand = b.human_hand || [];
  // Only label the visible choices. The comparison pool can also include
  // the recorded discard and other alternatives with their original weights.
  const showWeights = pickedObj && !freeMode && (pzData.requested_num_choices ?? sourceOpts.length) === 4;
  const ronSet = (pzShowHiddenHands && Array.isArray(pzData.ron_tiles))
    ? new Set(pzData.ron_tiles)
    : null;
  document.getElementById("pzHumanHand").innerHTML = hand.map((pai, i) => {
    const isLast = b.has_drawn_gap && i === hand.length - 1;
    let extra = isLast ? "drawn-gap " : "";
    let tagHtml = "";
    let clickJs = "";
    if (ronSet && ronSet.has(deakaPai(pai))) {
      extra += "ron-danger ";
    }

    if (freeMode) {
      const legalOpt = discardOptByPai[pai] || null;
      if (!pzRevealed) {
        if (legalOpt) {
          extra += "playable ";
          clickJs = `answerFreeAction(${legalOpt.action_idx})`;
        }
      } else if (!taggedPais.has(pai)) {
        const isUserPick = pickedObj && pickedObj.mjai_type === "dahai" && pickedObj.pai === pai;
        const grade = legalOpt && gradeOf(legalOpt);
        if (grade?.kind === "ok") {
          taggedPais.add(pai);
          extra += "hint-pick ";
          const tag = legalOpt.action_idx === best.action_idx ? "★" : "≈";
          tagHtml = `<span class="tile-opt-tag best">${tag}${isUserPick ? " 我" : ""}</span>`;
        } else if (isUserPick) {
          taggedPais.add(pai);
          tagHtml = `<span class="tile-opt-tag ${grade?.kind === "mid" ? "partial" : "wrong"}">我</span>`;
        }
      }
    } else {
      const opt = (!taggedPais.has(pai) && discardOptByPai[pai]) ? discardOptByPai[pai] : null;
      if (opt) {
        taggedPais.add(pai);
        let tagCls = "tile-opt-tag";
        let tagLabel = opt.letter;
        if (showWeights && /^[A-D]$/.test(opt.letter)) {
          if (opt.action_idx === pickedObj.action_idx) extra += "hint-pick pz-choice-picked ";
          tagLabel = "";
          const action = pzData.all_legal?.find(o=>o.action_idx === opt.action_idx) ?? opt;
          const p = action.miai_prob;
          if (action.mjai_type === "dahai" && action.pai === pai && Number.isFinite(p) && p >= 0 && p <= 1) {
            const lead = action.action_idx === best.action_idx;
            const pct = p < .01 ? "<1%" : Math.round(p * 100) + "%";
            tagCls = "pz-choice-weight" + (lead ? " lead" : "");
            tagLabel = paipuHtml(pct);
          }
        } else if (pzRevealed) {
          const grade = gradeOf(opt);
          if (grade.kind === "ok") {
            extra += "hint-pick "; tagCls += " best";
            tagLabel = `${opt.action_idx === best.action_idx ? "★" : "≈"} ${opt.letter}`;
          } else if (opt.letter === pzBestPick) { tagCls += grade.kind === "mid" ? " partial" : " wrong"; }
        } else {
          extra += "playable ";
          clickJs = `answerPuzzle('${opt.letter}')`;
        }
        if (tagLabel) tagHtml = `<span class="${tagCls}">${tagLabel}</span>`;
      }
    }
    return `<div class="hand-slot">${tagHtml}${tileHtmlForBoard(pai, dt, "lg", extra, clickJs)}</div>`;
  }).join("");

  // Hand-area action bar for non-discard options (立直/碰/吃/杠/跳过) & declared-riichi banner
  const pzActBar = document.getElementById("pzActionBar");
  if (pzActBar) {
    const parts = [];
    if (b.riichi_declared && b.riichi_declared[0]) {
      parts.push(`<span class="pz-riichi-banner"><span class="act-seal riichi">立</span>${b.pending_riichi === 0 ? "请选择立直宣言切牌" : "已立直"}</span>`);
    }
    if (!pzRevealed) {
      const actSource = freeMode ? freeActionOrder(allPool) : (pzData.options || []);
      for (const opt of actSource) {
        if (opt.mjai_type === "dahai") continue;
        const sm = actionSealMeta(opt.mjai_type);
        if (freeMode) {
          parts.push(`<button class="act-btn ${sm.cls}" onclick="answerFreeAction(${opt.action_idx})"><span class="act-seal ${sm.cls}">${sm.ch}</span><span>${paipuHtml(opt.label)}</span></button>`);
        } else {
          parts.push(`<button class="act-btn ${sm.cls}" onclick="answerPuzzle('${opt.letter}')"><span class="act-seal ${sm.cls}">${sm.ch}</span><span>${paipuHtml(opt.label)}</span><span class="pz-btn-let">${opt.letter}</span></button>`);
        }
      }
    }
    pzActBar.className = "pz-action-bar" + (parts.length ? " show" : "");
    pzActBar.innerHTML = parts.join("");
  }

  // Render Option Cards inside right sidebar (hidden in free mode & once revealed)
  const optsEl = document.getElementById("pzOptions");
  const cardTitleEl = document.getElementById("pzCardTitle");
  if (cardTitleEl) {
    const scLabel = pzData.stage_cn ? ` · ${pzData.stage_cn}` : "";
    cardTitleEl.textContent = pzRevealed
      ? `${pzData._legacyScores ? "存档" : pzData.primary?"Miai C":"历史"} 解析${scLabel}`
      : pzData._practiceReview ? "错题复练 · 自由切"
      : (freeMode ? `自由切${scLabel}` : `请选择最优打法${scLabel}`);
  }
  optsEl.className = "pz-options" + ((pzRevealed || freeMode) ? " hidden-opts" : "");
  optsEl.innerHTML = (pzRevealed || freeMode) ? "" : pzData.options.map((opt, idx) => {
    const isDiscard = opt.mjai_type === "dahai";
    const sm = isDiscard ? null : actionSealMeta(opt.mjai_type);
    const cls = "pz-card" + (sm ? ` act-${sm.cls}` : "");
    const visual = isDiscard
      ? (opt.pai ? tileHtmlForBoard(opt.pai, dt, "sm") : "")
      : (opt.pai && ["reach", "pon", "chi", "ankan", "kakan", "daiminkan"].includes(opt.mjai_type)
          ? `<span class="act-seal ${sm.cls}">${sm.ch}</span>${tileHtmlForBoard(opt.pai, dt, "sm")}`
          : `<span class="act-seal lg ${sm.cls}">${sm.ch}</span>`);
    const shortTitle = (isDiscard || opt.mjai_type === "reach" || opt.mjai_type === "ankan" || opt.mjai_type === "kakan" || opt.mjai_type === "daiminkan")
      ? opt.label.replace(/\s*\([^)]*\)$/, "")
      : opt.label;
    const subLine = `<div class="pz-card-sub">快捷键 ${idx + 1} / ${opt.letter}</div>`;
    return `<button type="button" class="${cls}" onclick="answerPuzzle('${opt.letter}')">
      <span class="pz-letter">${opt.letter}</span>
      ${visual}
      <div class="pz-card-body">
        <div class="pz-card-title">${paipuHtml(shortTitle)}</div>
        ${subLine}
      </div>
    </button>`;
  }).join("");

  // The same public seed is replayed from a fresh environment. No scores
  // or candidate ordering are carried across round winds.
  if (pzData._opening) {
    const prompt = document.createElement("div");
    prompt.className = "opening-drill";
    prompt.textContent = "不计分 · " + pzData.board.round_label + "，自风东";
    if (pzRevealed) {
      const button = document.createElement("button");
      const original = pzData._opening;
      button.textContent = "同手换" + (original.wind ? "东" : "南") + "场再选";
      button.onclick = () => loadPuzzle(true,{...original,wind:1-original.wind,previous:decisionReview.moveName(best)});
      prompt.append(button);
      if (original.previous) {
        const note = document.createElement("small");
        note.textContent = "上题首选"+original.previous+"。场风与比赛进程同时改变，不能单独归因。";
        prompt.append(note);
      }
    }
    optsEl.classList.remove("hidden-opts");
    optsEl.prepend(prompt);
  }
  // Answer panel & bottom-right verdict pill
  const quick = document.getElementById("pzQuickResults");
  if(quick && typeof Precision!=="undefined"){
    const preview=pickedObj ? Precision.quick(pzData,displayCandidates(),pickedObj) : "";
    quick.hidden=!preview;
    if(quick.innerHTML!==preview)quick.innerHTML=preview;
  }
  if (pzData.deep_status==="computing") showPairProgress(pzData.deep_progress);
  const ansEl = document.getElementById("pzAnswerPanel");
  const hintLbl = document.getElementById("pzIntentHint");
  const deepBtn = document.getElementById("pzDeepBtn");
  const verdictEl = document.getElementById("pzVerdictPill");
  const expectedRollouts = getDeepRolloutTarget();
  syncRevealHandsBtn("pzRevealBtn", !!pzData.hidden_hands, pzShowHiddenHands);
  if (!pzRevealed) {
    if (hintLbl) hintLbl.textContent = "";
    if (deepBtn) deepBtn.style.display = "none";
    if (verdictEl) { verdictEl.className = "verdict-pill"; verdictEl.textContent = ""; }
    if (pzCanWin && pzData.stage === "avoid_four" && !pzData._imported) {
      const track = pzData.requested_num_choices === 2 ? "历史题" : "单列统计";
      ansEl.innerHTML = `<div class="pz-keys"><p>和牌取舍 · ${track}</p>
        先核对点差、和牌对象与供托，再决定是否和牌。考虑见逃时，记得检查振听和余巡。</div>`;
    } else if (freeMode) {
      ansEl.innerHTML = `<div style="color:#9cc2b4;line-height:1.65;padding:6px 2px;">
        <b style="color:#fde68a;">自由切模式（无选项剧透）</b><br>
        请像真实对局一样，直接点击手牌切牌或点击手牌上方的动作印章（立直 / 吃 / 碰 / 杠 / 跳过）作答。<br>
        <small style="color:#6d9487;">作答后显示${pzData.live_miai?" Miai C 实战对照":pzData.primary?" Miai C 决策分析":" Miai C 推荐"}，可按需启动 ${expectedRollouts} 组配对推演。按空格或回车进入下一题。</small>
      </div>`;
    } else {
      const maxNum = pzData.options.length;
      ansEl.innerHTML = `<div class="pz-keys">
        <p>点击选项或带字母的手牌作答。</p>
        <div><kbd>1–${maxNum}</kbd> / <kbd>A–${paipuHtml(pzData.options[maxNum - 1]?.letter || "D")}</kbd> 选择
        <span><kbd>空格</kbd> / <kbd>回车</kbd> 下一题</span></div>
      </div>`;
    }
  } else {
    const analysisMap = pzData.analysis || null;

    if (verdictEl && pickedObj) {
      const v = verdictFromQLoss(computePuzzleQLoss(pickedObj, null), pzData._legacyScores ? LEGACY_BEST_MAX : Q_BEST_MAX);
      verdictEl.className = "verdict-pill " + (v === "ok" ? "ok" : (v === "mid" ? "partial" : "no"));
      verdictEl.textContent = v === "ok" ? "妙手" : (v === "mid" ? "可改进" : "恶手");
    }
    const displayList = displayCandidates();
    const samples = rolloutSummary(analysisMap, expectedRollouts, displayList);
    const missingPairs = !pzData._legacyScores && analysisMap?.[best.action_idx]?.n_rollouts >= 2 &&
      displayList.some(o => o.action_idx !== best.action_idx &&
        !pairedIncomeLine(analysisMap[o.action_idx], analysisMap[best.action_idx]));
    const deepTarget = getDeepRolloutTarget();
    const oldModel = engineForSamples(pzData) !== requestedRollout();
    const modelName = rolloutLabel(engineForSamples(pzData));
    const matchRunning = typeof MatchStudy !== "undefined" && MatchStudy.running(pzData);
    const autoRunning = ["computing","partial"].includes(pzData.analysis_status) &&
      displayList.every(o=>(pzData.ranked||[]).some(r=>r.action_idx===o.action_idx));
    const isDeepRunning = pzData.deep_status === "computing" || pzData.deep_status === "partial";
    const canDeep = !!(pzData.puzzle_id || (pzData.replay && pzData.replay.seed !== undefined));
    if (hintLbl) {
      if (isDeepRunning) {
        const dp = pzData.deep_progress;
        hintLbl.textContent = (Array.isArray(dp) && dp.length === 2) ? `精算 ${dp[0]}/${dp[1]} 组` : `精算中…`;
      } else if(autoRunning && pzData.analysis_progress) {
        hintLbl.textContent = `推演 ${pzData.analysis_progress[0]} / ${deepTarget} 组`;
      } else {
        hintLbl.textContent = analysisMap ? samples.label : (pzData.analysis_status === "computing" ? `${expectedRollouts} 组推演中...` : "");
      }
    }
    if (deepBtn) {
      if (matchRunning) {
        deepBtn.style.display = "none";
      } else if (isDeepRunning) {
        deepBtn.style.display = "inline-flex";
        deepBtn.className = "pz-deep-btn fab-deep running";
        deepBtn.textContent = "取消精算";
        deepBtn.title = "中止当前深度推演";
      } else if (autoRunning && canDeep) {
        deepBtn.style.display = "inline-flex";
        deepBtn.className = "pz-deep-btn fab-deep running";
        deepBtn.textContent = "取消推演";
        deepBtn.title = "停止当前推演，保留已显示的样本";
      } else if (canDeep && (oldModel || samples.min < deepTarget || missingPairs || currentPerspective(pzData) === "archive" ||
          displayList.some(o => !analysisMap?.[o.action_idx]?.placement))) {
        deepBtn.style.display = "inline-flex";
        deepBtn.className = "pz-deep-btn fab-deep";
        deepBtn.textContent = oldModel ? `用 ${rolloutLabel(requestedRollout())} 重算` : `${deepTarget} 组精算`;
        deepBtn.title = `用 ${rolloutLabel(requestedRollout())} 运行 ${deepTarget} 组推演，按同组牌山比较收支差和顺位`;
      } else {
        deepBtn.style.display = "none";
      }
    }
    const practiceNote = pzData.assisted ? (pzData._assistedByTakeover ? "答题前已接管该局" :
      pzData._assistedByCopy ? "该题已在副本或其他页面查看过答案或暗牌" :
      pzData._imported ? "答题前已使用辅助" : "答题前查看了暗牌") :
      pzData._practiceResult === "allGood" ? "所有可选动作都达到妙手标准" :
      pzData._practiceResult === "repeat" ? "同局已计分" : "";
    let html = practiceNote ? `<div class="ms-origin-note">${practiceNote}，本题不计入何切练习分。</div>` : "";
    const unified = !document.getElementById("pzDecisionReview")?.hidden && typeof decisionReview!=="undefined";
    if(!unified && typeof ReviewLens!=="undefined")html+=ReviewLens.button(pzData,pickedObj);
    if (pzData._practiceResult === "win") {
      html += '<div class="ms-origin-note">已计入「和牌取舍」独立统计，本题不影响常规练习分。</div>';
    }
    if (pzData._imported && pzData.imported_prev_choice) {
      const pc = pzData.imported_prev_choice;
      const prevTxt = pc.best
        ? `最优 ${pc.best.letter}(${pc.best.label})`
        : (pc.letter ? `${pc.letter} · ${pc.label}` : pc.label);
      html += `<div style="font-size:11px;color:#c4b5fd;margin:0 0 8px;">存档记录曾选：${paipuHtml(prevTxt)}</div>`;
    }

    const legacy = !!pzData._legacyScores;
    const mode = legacy && puzzleMetric === "rating" ? "gap" : puzzleMetric;
    const weights = mode === "weight" ? candidateWeights(displayList, legacy) : [];
    if(!unified && typeof TeacherUI!=="undefined")html+=TeacherUI.compare(pzData,pickedObj);
    if (typeof gState !== "undefined" && /^4\.2\./.test(gState?.app_version) && !pzData._legacyScores) {
      html += '<div class="intent-loading">旧版推演服务仍在运行。保存进度后重启喵之一手即可启用新统计。</div>';
    }
    const wasOpen=ansEl.querySelector?.(".ws-samples")?.open ?? (document.body?.dataset?.detail==="pro");
    html+=`<details class="ws-samples" data-level ${wasOpen?"open":""}><summary>推演收支与候选指标</summary>`;
    if(typeof Precision!=="undefined")html+=Precision.status(Object.values(analysisMap||{})[0]);
    html += puzzleMetricControls(mode, legacy);
    if (analysisMap || canDeep) html += perspectiveControls(canDeep, isDeepRunning || matchRunning);
    if (analysisMap) {
      const caution=samples.min<30?" · 样本较少，暂不据此判断优劣":"";
      html += `<div class="intent-samples"><b class="engine-result">${modelName} · 本局推演</b> ${samples.label}${caution}</div>`;
    }
    if (freeMode && (legacy || typeof decisionReview === "undefined")) {
      const otherGood = allPool.filter(opt => gradeOf(opt).kind === "ok" &&
        !displayList.some(shown => shown.action_idx === opt.action_idx));
      if (otherGood.length) html += `<div class="intent-samples">其他妙手 · ${otherGood.map(o => paipuHtml(o.label)).join("、")}</div>`;
    }
    html += displayList.map((item, i) => {
      const letterObj = freeMode ? null : pzData.options.find(o => o.action_idx === item.action_idx);
      const letter = letterObj ? letterObj.letter : null;
      const lTag = letter ? `[${letter}] ` : "";
      const metric = puzzleCandidateMetric(displayList, i, mode, weights, legacy);
      const grade = gradeOf(item);
      const aiTag = `<span class="${i === 0 ? "ai-best-badge" : "decision-grade " + grade.kind}">${grade.label}</span>`;
      const isActualOpt = Boolean(item.is_actual || (letterObj && letterObj.is_actual));
      const actualTag = isActualOpt
        ? `<span class="pick-badge" style="background:rgba(245,158,11,0.22);color:#fbbf24;border:1px solid rgba(245,158,11,0.45);" title="原对局中实际打出的这一手">实战</span>`
        : "";

      let itemCls = "hint-item";
      let pickTag = "";
      const isPicked = pickedObj && item.action_idx === pickedObj.action_idx;
      if (isPicked) {
        itemCls += grade.kind === "ok" ? " picked-ok" : grade.kind === "mid" ? " picked-mid" : " picked-wrong";
        pickTag = `<span class="pick-badge decision-grade ${grade.kind}">你的选择</span>`;
      }

      const an = analysisMap ? analysisMap[String(item.action_idx)] : null;
      const shVal = an && an.shanten !== undefined ? an.shanten : item.shanten;
      const ukeVal = an && an.ukeire !== undefined ? an.ukeire : item.ukeire;

      let intentHtml = "";
      const ukeTag = (shVal !== undefined && ukeVal !== undefined)
        ? `<span class="uke-tag">${shVal === 0 ? "牌形听牌" : paipuHtml(shVal) + "向听"} · 进张${paipuHtml(ukeVal)}枚</span>`
        : "";

      if (an) {
        let chips = "";
        if (an.n_rollouts > 1) {
          if (Array.isArray(an.top_yaku) && an.top_yaku.length > 0) {
            chips += an.top_yaku.filter(Boolean).map(y => `<span class="yaku-chip">${paipuHtml(y.name)} ${paipuHtml(y.pct)}%</span>`).join("");
          }
          if (an.call_rate >= 25) {
            chips += `<span class="yaku-chip call">副露 ${Math.round(an.call_rate)}%</span>`;
          }
        }
        const result=renderRolloutMetrics(an, legacy ? null : analysisMap[best.action_idx])+
          (chips?'<div class="yaku-row">'+chips+'</div>':"");
        intentHtml='<div class="intent-box">'+(typeof Precision==="undefined"?result:
          (legacy?Precision.stage(an.n_rollouts,result,item.action_idx):Precision.hand(an.n_rollouts,result)))+
          (ukeTag?'<div class="yaku-row">'+ukeTag+'</div>':"")+'</div>';
      } else {
        const outside = !pzData.ranked.some(o => o.action_idx === item.action_idx);
        const waiting = isDeepRunning || (!outside && ["computing","partial"].includes(pzData.analysis_status));
        const note = waiting ? "推演中…" : canDeep ? "未推演 · 点精算补齐" : "未推演";
        intentHtml = `<div class="intent-box"><div class="intent-samples">${note}</div>${ukeTag}</div>`;
      }

      const barColor = i === 0 ? "background:#4ade80;" : "";
      return `<div class="${itemCls}">
        <div style="flex:1;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;flex-wrap:wrap;">
            <span class="hint-title-left"><span>${lTag}${paipuHtml(item.label)}</span>${aiTag}${actualTag}${pickTag}</span>
            <span style="color:#7dd3fc;white-space:nowrap;font-weight:700;" title="${paipuHtml(metric.tip)}">${paipuHtml(metric.text)}</span>
          </div>
          <div class="hint-bar-bg" title="${paipuHtml(metric.tip)}"><div class="hint-bar-fill" style="width:${metric.width}%;${barColor}"></div></div>
          ${intentHtml}
        </div>
      </div>`;
    }).join("");

    html+="</details>";
    if (!isDeepRunning && ["timeout", "error", "not_found", "cancelled"].includes(pzData.analysis_status)) {
      html += '<div class="intent-loading">推演未完成，未采用阶段数据。可重新精算。</div>';
    }
    if (pzData.majsoul_meta?.actual && (legacy || typeof decisionReview === "undefined" || !displayList.some(o => o.is_actual))) {
      const m = pzData.majsoul_meta;
      const actual = displayList.find(o => o.is_actual);
      const qTxt = actual && !legacy && mode === "rating"
        ? "（本次单手分 " + candidateRating(displayList[0].q, actual.q).text + "）"
        : (Number.isFinite(m.q_loss) ? "（存档评价差 " + m.q_loss.toFixed(2) + "）" : "");
      const note = `<div class="ms-origin-note">雀魂原局（${paipuHtml(m.label || "")} 第${paipuHtml(m.turn || "?")}巡）实打：<b>${paipuHtml(m.actual)}</b>${qTxt}</div>`;
      html = note + html;
    }
    const teacherOpen=ansEl.querySelector?.(".tm-panel details")?.open;
    const helpOpen = ansEl.querySelector?.(".pz-metric-help")?.open;
    const expanded = new Set(Array.from(ansEl.querySelectorAll?.("details[data-sample][open]") || [], el => el.dataset.sample));
    const summaryFocused=ansEl.querySelector?.(".ws-samples>summary")===document.activeElement;
    ansEl.innerHTML = html;
    if(summaryFocused)ansEl.querySelector?.(".ws-samples>summary")?.focus?.({preventScroll:true});
    if(!unified && typeof ReviewLens!=="undefined")ReviewLens.bind(ansEl,pzData,pickedObj);
    if(teacherOpen)ansEl.querySelector?.(".tm-panel details")?.setAttribute("open","");
    if (helpOpen) ansEl.querySelector(".pz-metric-help").open = true;
    for (const el of ansEl.querySelectorAll?.("details[data-sample]") || []) el.open = expanded.has(el.dataset.sample);
  }
  if(typeof Workspace!=="undefined")Workspace.answer(!!pickedObj);
  renderMajsoulQueueBar();
  const takeOverBtn = document.getElementById("takeOverPzBtn");
  if (takeOverBtn) {
    takeOverBtn.disabled = !(pzData && pzData.replay);
    takeOverBtn.title = pzData._study && !pzRevealed ? "答前接管会将本题记为辅助，明天再练。" : pzRevealed || pzData._imported || pzData.majsoul_meta
      ? "进入全局接管本局面手打" : "进入全局接管本局面手打。作答前接管将使本题退出练习计分。";
  }
  const prevBtn = document.getElementById("prevPzBtn");
  if (prevBtn) prevBtn.disabled = pzLoading || pzHistIdx <= 0;
  syncCurrentPuzzleHistory();
}

function recordPuzzleAnswer(qLoss) {
  // Keep warmups, archived questions and repeated imports out of the rolling window.
  if (!pzData || pzData._practiceResult || pzData.assisted || pzData._imported || pzData._legacyScores ||
      pzData.majsoul_meta || !Number.isFinite(qLoss)) return;
  const free = isFreePuzzle();
  // A four-choice call may have only two legal actions. For older questions
  // without the requested mode, retain the original minimum of four choices.
  const modeN = free ? 0 : (pzData.requested_num_choices ?? pzData.options.length);
  if (!free && (modeN < 4 || pzData.options.length < 2)) return;
  const choices = free ? (pzData.all_legal || pzData.ranked || []) : pzData.options;
  const profile = practiceProfile(pzData, choices);
  if (!profile) return;
  if (profile.allGood) {
    pzData._practiceResult = "allGood";
    return;
  }
  const seed = pzData.replay?.seed;
  const hand = Number.isSafeInteger(seed) ? seed : null;
  if (hand !== null && [puzzlePractice, winPractice].some(list => list.some(r=>r.hand===hand))) {
    pzData._practiceResult = "repeat";
    return;
  }
  // Also recheck at submission, in case another tab opened the answer.
  if (pzData.puzzle_id && hasSeenPuzzle(pzData)) {
    pzData.assisted = true;
    pzData._assistedByCopy = true;
    return;
  }
  const {topic, multiple, hasBad} = profile;
  // Keep endgame decisions with potentially huge win/pass gaps separate,
  // with the same score formula and their own rolling sample window.
  const separate = topic === "win";
  pzData._practiceResult = separate ? "win" : "scored";
  const history = separate ? winPractice : puzzlePractice;
  history.push({ ...(pzData.primary?{primary:pzData.primary,teacher_version:pzData.teacher_version}:{}),stage: pzData.stage, modeN, qLoss: Math.max(0, qLoss), hand, topic, multiple, hasBad });
  if (history.length > PRACTICE_WINDOW_SIZE) history.shift();
  if (hand !== null && typeof PhoneAccess !== "undefined") PhoneAccess.practice(hand);
  try {
    const key=separate ? PZ_WIN_STATS_KEY : PZ_STATS_KEY;
    localStorage.setItem(key, JSON.stringify({
      score_version: MIAI_SCORE_VERSION, history,
    }));
  } catch (e) {
    console.warn("Could not save puzzle practice:", e);
  }
  if (qLoss >= Q_BEST_MAX && typeof PracticeBook !== "undefined") {
    PracticeBook.collect(pzData, getPickedOptionObj(), history.at(-1));
  }
  renderPuzzleStats();
}

function submitPuzzleChoice(opt) {
  // Accelerate a pending timer on reveal, never race an in-flight fetch.
  if(pzPollTimer!==null && !pzData.analysis_progress?.[0] && pzData.analysis_status==="computing")
    pollPuzzleAnalysis(pzData.puzzle_id);
  document.querySelector?.(".pz-scroll-wrap")?.scrollTo?.(0,0);
  const gap = computePuzzleQLoss(opt, null);
  if (pzData._study && hasSeenPuzzle({board:pzData.board},true)) {
    pzData.assisted = true;
    pzData._assistedByCopy = true;
  }
  if (pzData._study) ReviewDesk.answer(pzData,opt);
  else if (pzData._practiceReview) PracticeBook.answer(pzData, gap);
  else recordPuzzleAnswer(gap);
  markPuzzleExposure(pzData, "answer");
}

function answerFreeAction(actionIdx) {
  if (pzLoading || !pzData || pzRevealed || !isFreePuzzle() || !puzzleBoardActive()) return;
  const pool = pzData.all_legal || pzData.ranked || [];
  const opt = pool.find(o => o.action_idx === actionIdx);
  if (!opt) return;
  pzBestPick = actionIdx;
  pzRevealed = true;
  submitPuzzleChoice(opt);
  renderPuzzle();
}

function puzzleBoardActive() {
  const idx = document.getElementById("modeSeg")?.dataset?.idx;
  return idx == null || idx === "0";
}

function answerPuzzle(letter) {
  if (pzLoading || !pzData || pzRevealed || isFreePuzzle() || !puzzleBoardActive()) return;
  const opt = pzData.options.find(o => o.letter === letter);
  if (!opt) return;

  pzBestPick = letter;
  pzRevealed = true;
  submitPuzzleChoice(opt);
  renderPuzzle();
}

