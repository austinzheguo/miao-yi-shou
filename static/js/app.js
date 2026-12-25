const DOCK_POPOVERS = [
  { pop: "playCfgPop", btn: "playCfgBtn" },
  { pop: "pzStatsPop", btn: "pzStatsPill" },
  { pop: "playStatsPop", btn: "playStatsPill" },
];

function closeAllDockPopovers(exceptId = null) {
  for (const item of DOCK_POPOVERS) {
    if (item.pop === exceptId) continue;
    const el = document.getElementById(item.pop);
    if (el) el.classList.remove("show");
  }
}

function toggleDockPopover(popId) {
  closeAllDockPopovers(popId);
  const el = document.getElementById(popId);
  if (el) el.classList.toggle("show");
}

function _applyDockModeUi(dockMode) {
  closeAllDockPopovers();
  if (dockMode !== "play") document.getElementById("summaryModal")?.classList?.remove("show");

  const seg = document.getElementById("modeSeg");
  if (seg) {
    const idxMap = { puzzle: "0", play: "1", paipu: "2" };
    seg.setAttribute("data-idx", idxMap[dockMode] || "0");
    seg.querySelectorAll(".mode-seg-btn").forEach(b => {
      b.classList.toggle("active", b.getAttribute("data-mode") === dockMode);
    });
  }

  const isPz = dockMode === "puzzle";
  const isPl = dockMode === "play";
  const isPp = dockMode === "paipu";

  if (!isPp) {
    document.getElementById("pzTableWrap").style.display = isPz ? "flex" : "none";
    document.getElementById("playTableWrap").style.display = isPl ? "flex" : "none";
  }
  document.getElementById("subPuzzle").style.display = isPz ? "flex" : "none";
  document.getElementById("subPlay").style.display = isPl ? "flex" : "none";
  document.getElementById("subPaipu").style.display = isPp ? "flex" : "none";

  document.getElementById("puzzleSideBody").style.display = isPz ? "flex" : "none";
  document.getElementById("playSideBody").style.display = isPl ? "flex" : "none";
  document.getElementById("paipuSideBody").style.display = isPp ? "flex" : "none";

  const fabPz = document.getElementById("fabPuzzle");
  if (fabPz) fabPz.style.display = isPz ? "inline-flex" : "none";
  const fabPl = document.getElementById("fabPlay");
  if (fabPl) fabPl.style.display = isPl ? "inline-flex" : "none";
  const fabPp = document.getElementById("fabPaipu");
  if (fabPp) fabPp.style.display = isPp ? "inline-flex" : "none";
  if (!isPp && typeof setPaipuCleanMode === "function") setPaipuCleanMode(false);
}

function onMainModeChange(val) {
  invalidateSavedPuzzleOpen();
  if (val === "paipu") {
    _applyDockModeUi("paipu");
    if (typeof refreshPaipuLibrary === "function") refreshPaipuLibrary();
    return;
  }
  switchTab(val === "play" ? "play" : "puzzle");
}

function togglePlayCfgPop() {
  toggleDockPopover("playCfgPop");
}

function updatePlayCfgSummary() {
  const lbl = document.getElementById("playCfgLabel");
  if (!lbl) return;
  const modeEl = document.getElementById("modeSel");
  const mTxt = (modeEl && modeEl.value === "4p-red-east") ? "东风" : "半庄";
  const shortMap = { konten: "魂天", saint: "雀圣", master: "雀豪", expert: "雀杰" };
  const ds = ["diff1", "diff2", "diff3"].map(id => {
    const el = document.getElementById(id);
    return shortMap[el ? el.value : "konten"] || "魂天";
  });
  const dTxt = (ds[0] === ds[1] && ds[1] === ds[2]) ? `${ds[0]}×3` : ds.join("/");
  const engine = typeof ModelUI === "undefined" ? "" : ModelUI.opponent();
  lbl.textContent = [mTxt, engine, dTxt].filter(Boolean).join(" · ");
  lbl.title = lbl.textContent;
}

async function convertPlayToPuzzle() {
  if (!gState || !gState.replay) {
    showToast("当前实战局面尚未就绪");
    return;
  }
  const built = buildCurrentExportPayload();
  if (!built || !built.payload) return;
  await applyImportedJson(built.payload, "puzzle");
}

function switchTab(tab, generatePuzzle = true) {
  if (activeTab === "puzzle" && tab !== "puzzle" && typeof stopDeepRolloutPoll === "function") {
    stopDeepRolloutPoll(true);
    if(typeof stopAutoRollout==="function")stopAutoRollout(pzData);
  }
  activeTab = tab;
  _applyDockModeUi(tab);
  if (tab === "puzzle") {
    renderPuzzleStats();
    if (generatePuzzle && !pzData && !pzLoading && !msJob?.study) loadPuzzle();
    else if (pzData && !pzLoading) renderPuzzle();
  } else if (tab === "play") {
    updatePlayCfgSummary();
    if (!gState && !busy) fetchState();
    else if (gState) render();
    if (typeof resumeMatchBots === "function") resumeMatchBots();
  }
  requestAnimationFrame(rescaleAllTableStages);
}


function _formatRiverCompact(discards) {
  return (discards || []).map(d => {
    const tags = [];
    if (d.tsumogiri) tags.push("摸切");
    if (d.riichi) tags.push("立直");
    if (d.called) tags.push("被鸣");
    return tags.length ? `${d.pai}(${tags.join(",")})` : d.pai;
  });
}

function _formatMeldsCompact(melds) {
  return (melds || []).map(m => {
    const o = { type: m.type, tiles: m.tiles };
    if (m.called) o.called = m.called;
    // Identical tiles cannot tell us which seat supplied a pon or added kan.
    for (const key of ["called_idx", "added_idx"]) {
      if (Number.isInteger(m[key]) && m[key] >= 0 && m[key] < m.tiles.length) o[key] = m[key];
    }
    return o;
  });
}

function _buildPlayersSummary(board) {
  const posLabels = ["自家", "下家", "对家", "上家"];
  return [0, 1, 2, 3].map(s => ({
    pos: posLabels[s],
    name: board.names[s],
    wind: board.seat_winds[s],
    is_oya: s === board.oya,
    score: board.scores[s],
    riichi: !!board.riichi_declared[s],
    hand_count: board.opp_hand_counts[s],
    melds: _formatMeldsCompact(board.melds[s]),
    discards: _formatRiverCompact(board.discards[s]),
  }));
}

function _pad2(n) { return String(n).padStart(2, "0"); }

function _buildUnifiedBaseSnapshot(board, meta) {
  const rawHand = board.human_hand || [];
  const hasDrawn = !!board.has_drawn_gap && rawHand.length > 0;
  const closedHand = hasDrawn ? rawHand.slice(0, -1) : rawHand.slice();
  const drawnTile = hasDrawn ? rawHand[rawHand.length - 1] : null;
  return {
    schema: "konten-dojo-v2",
    source: meta.source,
    exported_at: meta.exported_at,
    model: meta.model,
    round: {
      label: board.round_label,
      seat_ranks: board.seat_ranks,
      honba: board.honba,
      kyotaku: board.kyotaku,
      pending_riichi: board.pending_riichi ?? null,
      turn: meta.turn,
      live_left: board.live_left,
      dora_markers: board.dora_markers,
      dora_tiles: board.dora_tiles,
      last_actor: board.last_actor >= 0 ? ["自家", "下家", "对家", "上家"][board.last_actor] : null,
      last_tile: board.last_tile,
    },
    self: {
      wind: board.seat_winds[0],
      is_oya: board.oya === 0,
      score: board.scores[0],
      riichi: !!board.riichi_declared[0],
      hand: closedHand,
      drawn_tile: drawnTile,
      melds: _formatMeldsCompact(board.melds[0]),
      shanten: meta.shanten,
      waits: meta.waits || [],
      at_furiten: !!meta.at_furiten,
    },
    players: _buildPlayersSummary(board),
    hidden_hands: meta.hidden_hands || null,
    ron_tiles: meta.ron_tiles,
    replay: meta.replay || null,
  };
}

// Keep only the information needed to display the original decision. A saved
// puzzle is independent of the local import queue and its transient job IDs.
function puzzleOrigin(meta) {
  if (!meta || typeof meta.actual !== "string") return undefined;
  return {
    actual: meta.actual,
    label: typeof meta.label === "string" ? meta.label : undefined,
    best: typeof meta.best === "string" ? meta.best : undefined,
    turn: Number.isInteger(meta.turn) && meta.turn >= 0 ? meta.turn : undefined,
    q_loss: Number.isFinite(meta.q_loss) && meta.q_loss >= 0 ? meta.q_loss : undefined,
  };
}

// A blind generated question can be re-scored from its replay alone.
// Keep the original ordering, other hands and analysis out of the file.
function blindArchive(p, exported_at) {
  const {seed, ruleset, game_mode, difficulties, pov_seat, init_state, steps} = p.replay;
  const {round_wind, oya, honba, scores, kyotaku} = init_state || {};
  return {
    schema:"konten-dojo-v2", source:"一念之间", exported_at, blind:true,
    model:p.model_tag || modelTagStr, score_version:p.score_version || MIAI_SCORE_VERSION,
    stage:p.stage_cn, stage_key:p.stage, requested_num_choices:p.requested_num_choices,
    round:{label:p.board.round_label, turn:p.turn},
    replay:{seed, ruleset, game_mode, difficulties, pov_seat, steps,
      init_state:init_state ? {round_wind, oya, honba, scores, kyotaku} : null},
  };
}

function buildCurrentExportPayload(download = false) {
  const now = new Date();
  const tsDisplay = `${now.getFullYear()}-${_pad2(now.getMonth()+1)}-${_pad2(now.getDate())} ${_pad2(now.getHours())}:${_pad2(now.getMinutes())}:${_pad2(now.getSeconds())}`;
  const tsFile = `${now.getFullYear()}${_pad2(now.getMonth()+1)}${_pad2(now.getDate())}_${_pad2(now.getHours())}${_pad2(now.getMinutes())}${_pad2(now.getSeconds())}`;

  let payload = null;
  let filename = "";

  if (activeTab === "puzzle") {
    if (!pzData) return null;
    const b = pzData.board;
    filename = `${tsFile}_${pzData.stage_cn || "考题"}_${b.round_label}_第${pzData.turn}巡.json`;
    if (!pzRevealed) {
      const r = pzData.replay;
      const canRebuild = !pzData.majsoul_meta && !pzData._study && !pzData._legacyScores &&
        Number.isSafeInteger(r?.seed) && !r.init_state?.wall && !r.original_cut;
      if (canRebuild && (download || !pzData._imported || pzData._blindCopy || pzData._practiceReview)) {
        return {filename, payload:blindArchive(pzData,tsDisplay)};
      }
      // Legacy imports may depend on recorded grades or an explicit wall.
      // Preserve a local snapshot, but don't download the answer key.
      if (download) {
        showToast("这份存档含原谱或历史评分，请作答后再导出");
        return null;
      }
    }
    const letterByAction = {};
    for (const o of pzData.options || []) letterByAction[o.action_idx] = o.letter;
    const pickedBestObj = getPickedOptionObj();
    const pickedWorstObj = pzWorstPick ? (pzData.options || []).find(o => o.letter === pzWorstPick) : null;

    payload = _buildUnifiedBaseSnapshot(b, {
      source: "一念之间",
      exported_at: tsDisplay,
      model: pzData.model_tag || modelTagStr,
      turn: pzData.turn,
      shanten: pzData.shanten,
      waits: pzData.waits,
      at_furiten: pzData.at_furiten,
      hidden_hands: pzData.hidden_hands,
      ron_tiles: pzData.ron_tiles,
      replay: pzData.replay,
    });
    payload.mode = pzData.mode || (isBestWorstPuzzle() ? "best_worst" : "single");
    payload.assisted = !!pzData.assisted;
    payload.requested_num_choices = pzData.requested_num_choices;
    if(pzData.primary){payload.primary=pzData.primary;payload.teacher_version=pzData.teacher_version;}
    if(pzData.live_miai)payload.live_miai=true;
    payload.score_version = pzData._imported ? pzData.score_version : MIAI_SCORE_VERSION;
    payload.stage = pzData.stage_cn;
    payload.stage_key = pzData.stage;
    if(pzData.diagnoses) payload.diagnoses=pzData.diagnoses;
    payload.majsoul_meta = puzzleOrigin(pzData.majsoul_meta);
    if (pzData.match_results) payload.match_results = pzData.match_results;
    const ranked = pzData.ranked || [];
    const legal = pzData.all_legal?.length ? pzData.all_legal : ranked;
    const legalById = new Map(legal.map(o => [o.action_idx, o]));
    const saveOption = (item, index) => {
      const an = pzData.analysis ? pzData.analysis[String(item.action_idx)] : null;
      const facts = legalById.get(item.action_idx) || item;
      const o = {
        letter: letterByAction[item.action_idx] || (isFreePuzzle() ? item.letter || String(index + 1) : null),
        action_idx: item.action_idx,
        option_key: item.option_key ?? item.action_idx,
        action_slot: item.action_slot,
        consumed: item.consumed ?? item.mjai?.consumed,
        tsumogiri: item.tsumogiri ?? item.mjai?.tsumogiri,
        is_actual: !!item.is_actual,
        label: item.label,
        pai: item.pai || (item.mjai && item.mjai.pai) || null,
        mjai_type: item.mjai_type || (item.mjai && item.mjai.type) || null,
        rel_prob: item.rel_prob,
        raw_prob: item.raw_prob,
        miai_prob:item.miai_prob,
        training_loss:item.training_loss,
        q: item.q,
        q_diff: item.q_diff,
        is_best: !!item.is_best,
        is_worst: !!item.is_worst,
        shanten: facts.shanten,
        ukeire: facts.ukeire,
        ukeire_kinds: facts.ukeire_kinds,
        effective_tiles: facts.effective_tiles,
        genbutsu_vs: facts.genbutsu_vs,
        discard_furiten: facts.discard_furiten,
      };
      if (an) {
        o.intent = {
          n_rollouts: an.n_rollouts,
          rollout_model: an.rollout_model,
          n_attempted: an.n_attempted,
          placement: an.placement,
          perspective: an.perspective,
          ruleset: an.ruleset,
          mean_delta_se: an.mean_delta_se,
          paired_income: an.paired_income,
          wins: an.wins,
          deal_ins: an.deal_ins,
          mean_delta: an.mean_delta,
          mean_win_points: an.mean_win_points,
          win_rate: an.win_rate,
          deal_in_rate: an.deal_in_rate,
          robust_win_pts: an.robust_win_pts,
          robust_ev: an.robust_ev,
          riichi_rate: an.riichi_rate,
          call_rate: an.call_rate,
          top_yaku: an.top_yaku,
          is_fold: an.is_fold,
          shanten: an.shanten,
          ukeire: an.ukeire,
        };
      }
      return o;
    };
    // Older readers present every mortal_options entry as a choice. Keep the
    // comparison-only actions separate and save each concrete action once.
    // Replay rollouts may also include comparisons which were never buttons.
    const primary = isFreePuzzle() ? legal : ranked.filter(o => letterByAction[o.action_idx]);
    const included = new Set(primary.map(o => o.action_idx));
    payload.ranked_count = ranked.length;
    if (isFreePuzzle() || primary.length !== ranked.length) payload.ranked_keys = ranked.map(o => o.action_idx);
    payload.mortal_options = primary.map(saveOption);
    payload.comparison = {
      version: 1,
      partial: !!pzData.comparison_partial || !pzData.all_legal?.length,
      legal_keys: legal.map(o => o.action_idx),
      choice_keys: pzData.options.map(o => o.action_idx),
      extra_options: legal.filter(o => !included.has(o.action_idx)).map(saveOption),
    };
    if (isBestWorstPuzzle()) {
      payload.user_choice = pzRevealed && pickedBestObj
        ? {
            best: { letter: pickedBestObj.letter, label: pickedBestObj.label, is_best: !!pickedBestObj.is_best },
            worst: pickedWorstObj ? { letter: pickedWorstObj.letter, label: pickedWorstObj.label, is_worst: !!pickedWorstObj.is_worst } : null,
            all_correct: !!(pickedBestObj.is_best && pickedWorstObj && pickedWorstObj.is_worst),
          }
        : null;
    } else {
      payload.user_choice = pzRevealed && pickedBestObj
        ? { letter: pickedBestObj.letter, action_idx: pickedBestObj.action_idx, label: pickedBestObj.label, is_best: !!pickedBestObj.is_best }
        : null;
    }
  } else {
    if (!gState) return null;
    const turnNum = gState.turn || ((gState.discards && gState.discards[0] ? gState.discards[0].length : 0) + 1);
    payload = _buildUnifiedBaseSnapshot(gState, {
      source: "实战练习",
      exported_at: tsDisplay,
      model: gState.model_tag || modelTagStr,
      turn: turnNum,
      shanten: gState.shanten,
      waits: gState.waits,
      at_furiten: gState.at_furiten,
      hidden_hands: gState.hidden_hands,
      ron_tiles: gState.ron_tiles,
      replay: gState.replay,
    });
    payload.game_mode = gState.game_mode === "4p-red-half" ? "南风场 (半庄)" : "东风场";
    payload.mortal_hint = gState.hint && gState.hint.available ? gState.hint.top : null;
    filename = `${tsFile}_${gState.round_label}_第${turnNum}巡_${gState.scores ? gState.scores[0] + "点" : "实战"}.json`;
  }
  return { payload, filename };
}

function exportCurrentJson() {
  if (activeTab !== "puzzle" && activeTab !== "play") return;
  if (!confirm("仅备份当前局面，可能含暗牌、原谱及个人记录，请勿公开分享。")) return;
  const built = buildCurrentExportPayload(true);
  if (!built) {
    if (activeTab !== "puzzle" || !pzData) alert("牌局尚未加载完成，请稍候再导出。");
    return;
  }
  const { payload, filename } = built;

  const jsonStr = JSON.stringify(payload, null, 2);
  const blob = new Blob([jsonStr], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  showToast(`已导出：${filename}`);
}

function triggerImportJson() {
  document.getElementById("jsonFileInput").click();
}

function _parseRiverCompact(arr) {
  return (arr || []).map(item => {
    if (item && typeof item === "object") return item;
    const str = String(item || "");
    const m = str.match(/^([^\(]+)(?:\((.*)\))?$/);
    const pai = m ? m[1] : str;
    const tagStr = m && m[2] ? m[2] : "";
    return {
      pai,
      tsumogiri: tagStr.includes("摸切"),
      riichi: tagStr.includes("立直"),
      called: tagStr.includes("被鸣"),
    };
  });
}

function _boardFromImportedJson(data) {
  const r = data.round || {};
  const s = data.self || {};
  const ps = Array.isArray(data.players) && data.players.length === 4
    ? data.players
    : [0, 1, 2, 3].map(i => ({ pos: ["自家","下家","对家","上家"][i], name: "", wind: ["东","南","西","北"][i], is_oya: i === 0, score: 25000, riichi: false, hand_count: 13, melds: [], discards: [] }));
  const posMap = { "自家": 0, "下家": 1, "对家": 2, "上家": 3 };
  const lastActor = (typeof r.last_actor === "string" && r.last_actor in posMap) ? posMap[r.last_actor] : -1;
  const oyaIdx = ps.findIndex(p => p.is_oya);
  const hand = Array.isArray(s.hand) ? s.hand.slice() : [];
  const hasDrawn = !!s.drawn_tile;
  if (hasDrawn) hand.push(s.drawn_tile);
  return {
    round_label: r.label || "东1局",
    seat_ranks: r.seat_ranks,
    honba: r.honba || 0,
    kyotaku: r.kyotaku || 0,
    pending_riichi: r.pending_riichi ?? null,
    live_left: r.live_left !== undefined ? r.live_left : 0,
    dora_markers: r.dora_markers || [],
    dora_tiles: r.dora_tiles || [],
    last_actor: lastActor,
    last_tile: r.last_tile || null,
    names: ps.map((p, i) => p.name || (i === 0 ? "你 (自家)" : `对手 ${i}`)),
    seat_winds: ps.map((p, i) => p.wind || ["东","南","西","北"][i]),
    scores: ps.map(p => p.score !== undefined ? p.score : 25000),
    oya: oyaIdx >= 0 ? oyaIdx : 0,
    riichi_declared: ps.map(p => !!p.riichi),
    opp_hand_counts: ps.map(p => Number.isInteger(p.hand_count) && p.hand_count >= 0 && p.hand_count <= 14 ? p.hand_count : 13),
    melds: ps.map(p => (p.melds || []).map(m => ({
      type: m.type,
      tiles: m.tiles || [],
      called: m.called || null,
      called_idx: (typeof m.called_idx === "number") ? m.called_idx : undefined,
      added_idx: (typeof m.added_idx === "number") ? m.added_idx : undefined,
    }))),
    discards: ps.map(p => _parseRiverCompact(p.discards)),
    human_hand: hand,
    has_drawn_gap: hasDrawn,
  };
}

async function loadReplayIntoPlay(replayObj, toastMsg, question = null) {
  if (!replayObj || replayObj.seed === undefined) {
    alert("该牌局文件缺少读档种子，无法切入实战。");
    return;
  }
  if (!await playRequest("/api/import_game", replayObj)) return;
  markPuzzleExposure(question || {replay:replayObj}, "takeover");
  // An imported save can expose the same hand as the direct takeover button.
  // Mark matching unanswered originals, including those in history. Only a
  // successful import can expose a hand, so leave failed requests alone.
  const originals = new Set(pzHistory.filter(e => !e.revealed).map(e => e.data));
  if (!pzRevealed) originals.add(pzData);
  if (question) originals.add(question);
  let assisted = false;
  for (const q of originals) {
    if (q?._study && !q._study.payload && !(q===pzData && pzRevealed) && (q === question ||
        sameReplayPosition(replayObj, q.replay))) {
      q.assisted=true;
      q._assistedByTakeover=true;
      ReviewDesk.answer(q);
      assisted=true;
    }
    if (!q || (q._imported && !q._practiceReview) || q.majsoul_meta || q._practiceResult ||
        q.replay?.seed !== replayObj.seed ||
        (q === pzData && pzRevealed)) continue;
    q.assisted = true;
    q._assistedByTakeover = true;
    if (q._practiceReview) PracticeBook.assist(q);
    assisted = true;
  }
  if (assisted) {
    toastMsg = (toastMsg || "已接管该局实战") + " · 答前接管，对应题目不计练习分";
  }
  switchTab("play");
  showToast(toastMsg || `已进入实战：${gState.round_label}（可亲手继续打完）`);
}

async function takeOverPuzzleInPlay() {
  if (pzLoading) return;
  if (!pzData || !pzData.replay) {
    alert("当前题目缺少回放种子，无法接管实战。");
    return;
  }
  try {
    await loadReplayIntoPlay(pzData.replay, `已接管本局实战：${pzData.board.round_label} 第 ${pzData.turn} 巡`,
      pzRevealed ? null : pzData);
  } catch (e) {
    console.error(e);
    alert("切入实战失败：" + (e.message || e));
  }
}

function isSavedTile(pai) {
  return typeof pai === "string" && /^(?:[1-9][mps]|5[mps]r|[ESWNPFC])$/.test(pai);
}

function importedOptionFacts(o) {
  // Zero remaining tiles and a missing estimate have very different meanings.
  const facts = {};
  for (const [key, min, max] of [["shanten", -1, 13], ["ukeire", 0, 136], ["ukeire_kinds", 0, 34]]) {
    const value = o[key] ?? o.intent?.[key];
    if (value == null) continue;
    if (!Number.isInteger(value) || value < min || value > max) throw new Error("何切存档的向听或进张数无效");
    facts[key] = value;
  }
  if (o.effective_tiles != null) {
    const tiles = o.effective_tiles;
    if (!Array.isArray(tiles) || tiles.length > 34 ||
        tiles.some(t => !isSavedTile(t?.pai) || !Number.isInteger(t.rem) || t.rem < 1 || t.rem > 4) ||
        new Set(tiles.map(t => deakaPai(t.pai))).size !== tiles.length ||
        (facts.ukeire_kinds != null && facts.ukeire_kinds !== tiles.length) ||
        (facts.ukeire != null && facts.ukeire !== tiles.reduce((sum,t) => sum + t.rem, 0))) {
      throw new Error("何切存档的有效牌列表无效");
    }
    facts.effective_tiles = tiles.map(({pai, rem}) => ({pai, rem}));
  }
  if (o.genbutsu_vs != null) {
    const seats = o.genbutsu_vs;
    if (!Array.isArray(seats) || seats.length > 3 || seats.some(s => ![1, 2, 3].includes(s)) ||
        new Set(seats).size !== seats.length) throw new Error("何切存档的现物座位无效");
    facts.genbutsu_vs = seats.slice();
  }
  if (o.discard_furiten != null) {
    if (typeof o.discard_furiten !== "boolean") throw new Error("何切存档的振听标记无效");
    facts.discard_furiten = o.discard_furiten;
  }
  return facts;
}

function importedPuzzleOptions(raw, extra = false) {
  // Option IDs also occur in inline click handlers. Only accept the IDs our
  // exports use, including numeric fallbacks for older free-choice puzzles.
  const seen = new Set();
  const actions = new Set();
  if (!Array.isArray(raw) || raw.length > 99) throw new Error("何切存档的选项列表无效");
  return raw.map((o, idx) => {
    const letter = extra ? undefined : String(o?.letter || "ABCDEF"[idx] || (idx + 1));
    if (!extra && (!/^(?:[A-Z]|[1-9]\d?)$/.test(letter) || seen.has(letter))) {
      throw new Error("何切存档的选项编号无效或重复");
    }
    seen.add(letter);
    if (!o || (typeof o.q !== "number" && typeof o.q !== "string") ||
        !String(o.q).trim() || !Number.isFinite(Number(o.q))) {
      throw new Error("何切存档的选项评分无效");
    }
    if (o.intent?.top_yaku != null && !Array.isArray(o.intent.top_yaku)) {
      throw new Error("何切存档的役种列表无效");
    }
    const id = o.action_idx ?? o.option_key ?? (extra ? undefined : idx);
    const validId = value => Number.isSafeInteger(value) && value >= 0;
    if (!validId(id) || actions.has(id) || (o.option_key != null && o.option_key !== id) ||
        (o.action_slot != null && !validId(o.action_slot))) {
      throw new Error("何切存档的动作编号无效或重复");
    }
    actions.add(id);
    if ((o.pai != null && !isSavedTile(o.pai)) ||
        (o.mjai_type != null && (typeof o.mjai_type !== "string" || !/^[a-z_]{1,24}$/.test(o.mjai_type))) ||
        (o.tsumogiri != null && typeof o.tsumogiri !== "boolean") ||
        (o.is_actual != null && typeof o.is_actual !== "boolean")) throw new Error("何切存档的动作无效");
    if (o.consumed != null && (!Array.isArray(o.consumed) || o.consumed.length > 4 ||
        o.consumed.some(t => !isSavedTile(t)))) {
      throw new Error("何切存档的副露牌无效");
    }
    return { ...o, facts: importedOptionFacts(o), action_idx: id, letter, label: String(o.label ?? ""), q: Number(o.q) };
  });
}

function orderedPuzzleOptions(list, keys) {
  const byKey = new Map(list.map(o => [o.action_idx, o]));
  if (byKey.size !== list.length || !Array.isArray(keys) || keys.length !== list.length ||
      new Set(keys).size !== keys.length || keys.some(k => !byKey.has(k))) {
    throw new Error("何切存档的推演选项与合法动作不一致");
  }
  return keys.map(k => byKey.get(k));
}

function beginPuzzleImport() {
  if (activeTab !== "puzzle" || !puzzleBoardActive()) switchTab("puzzle", false);
  syncCurrentPuzzleHistory();
  if(exitMajsoulQueue(true)===false)return false;
  stopPuzzlePoll();
  if (typeof stopDeepRolloutPoll === "function") stopDeepRolloutPoll(true);
}

async function applyImportedJson(data, targetTab = null, reviewCard = null) {
  if (!data || typeof data !== "object") throw new Error("无效的牌局 JSON 数据");

  const resolvedTab = targetTab || (data.blind === true ? "puzzle" :
    activeTab === "play"
      ? "play"
      : (activeTab === "puzzle"
          ? "puzzle"
          : (Array.isArray(data.mortal_options) && data.mortal_options.length > 0 ? "puzzle" : "play"))
  );

  if (resolvedTab === "play") {
    if (data.replay && data.replay.seed !== undefined) {
      await loadReplayIntoPlay(data.replay);
      return;
    }
    alert("该牌局文件缺少读档种子，无法在「全局」中接管打牌（可切到「何切」导入复刻）。");
    return;
  }

  // Target tab is "puzzle" (何切)
  const rawOpts = Array.isArray(data.mortal_options) && data.mortal_options.length
    ? importedPuzzleOptions(data.mortal_options) : null;
  const comparison = data.comparison?.version === 1 ? data.comparison : null;
  // Untrusted legacy scorecards do not become current model results.
  const recognized=data.model===MIAI_REVIEW_MODEL || data.primary==="Miai C 2612" && data.teacher_version===MIAI_SCORE_VERSION;
  if(rawOpts && !recognized && data.replay?.seed===undefined)
    throw Error("这个旧题缺少还原所需的牌局种子，不能用 Miai C 重评。请从原始牌谱打开。");
  if (rawOpts && recognized) {
    const extras = comparison ? importedPuzzleOptions(comparison.extra_options, true) : [];
    const board = _boardFromImportedJson(data);
    const legacyScores = data.model !== MIAI_REVIEW_MODEL && !(data.primary==="Miai C 2612" && data.teacher_version==="miai-c-2612-policy-1");
    const bestMax = legacyScores ? LEGACY_BEST_MAX : Q_BEST_MAX;
    const free = data.mode === "free";
    const isBW = data.mode === "best_worst" || (!data.mode && rawOpts.length === 6);
    const restoredAnalysis = {};
    let hasRestoredAnalysis = false;
    const all = comparison ? orderedPuzzleOptions([...rawOpts, ...extras], comparison.legal_keys) : rawOpts;
    const maxQ = Math.max(...all.map(o => o.q));
    const minQ = Math.min(...all.map(o => o.q));
    const candidates = all.sort((a, b) => b.q - a.q).map((o, idx) => {
      if (o.intent) {
        restoredAnalysis[String(o.action_idx)] = { ...o.intent, action_idx: o.action_idx };
        hasRestoredAnalysis = true;
      }
      return {
        rank: idx + 1,
        action_idx: o.action_idx,
        option_key: o.action_idx,
        action_slot: o.action_slot,
        consumed: o.consumed,
        tsumogiri: o.tsumogiri,
        is_actual: !!o.is_actual,
        letter: o.letter,
        label: o.label || "",
        pai: o.pai || null,
        mjai_type: o.mjai_type || (o.pai ? "dahai" : "none"),
        q: o.q,
        rel_prob: o.rel_prob,
        raw_prob: o.raw_prob,
        miai_prob:o.miai_prob,training_loss:o.training_loss,
        q_diff: Math.max(0, maxQ - o.q),
        is_best: verdictFromQLoss(maxQ - o.q, bestMax) === "ok",
        is_worst: isBW && verdictFromQLoss(o.q - minQ, bestMax) === "ok",
        ...o.facts,
      };
    });
    // Restore the displayed subset independently from the full comparison.
    // Comparison-only actions must not become buttons or extra rollout jobs.
    const byId = new Map(candidates.map(o => [o.action_idx, o]));
    let ranked = rawOpts.map(o => byId.get(o.action_idx));
    const rankedKeys = data.ranked_keys ?? comparison?.choice_keys;
    if ((free || data.ranked_keys != null) && rankedKeys != null) {
      if (!Array.isArray(rankedKeys)) throw new Error("何切存档的推演选项无效");
      const keys = new Set(rankedKeys);
      if (!keys.has(candidates[0].action_idx) || keys.size !== rankedKeys.length ||
          (!free && ranked.some(o => !keys.has(o.action_idx))) ||
          candidates.filter(o => keys.has(o.action_idx)).length !== keys.size) {
        throw new Error("何切存档的推演选项与合法动作不一致");
      }
      ranked = rankedKeys.map(k => byId.get(k));
      ranked.push(...candidates.filter(o => o.is_actual && !keys.has(o.action_idx)));
    } else if (free && Number.isInteger(data.ranked_count) && data.ranked_count > 0) {
      // Older snapshots stored the size, but an actual discard may be below the cut.
      ranked = candidates.filter((o, i) => i < data.ranked_count || o.is_actual);
    }
    ranked.sort((a, b) => b.q - a.q);
    if (!ranked.includes(candidates[0]) || candidates.filter(o => o.is_actual).length > 1 ||
        candidates.some(o => o.is_actual && !ranked.includes(o))) {
      throw new Error("何切存档的首选或实战动作与推演选项不一致");
    }
    const buttons = free ? ranked : rawOpts.map(o => byId.get(o.action_idx));
    if (!buttons.includes(candidates[0])) throw new Error("何切存档缺少可选的首选动作");
    const options = comparison ? orderedPuzzleOptions(buttons, comparison.choice_keys)
      : ranked.slice().sort((a, b) => String(a.letter).localeCompare(String(b.letter)));
    const stageKey = data.stage_key || (String(data.stage || "").includes("序") || String(data.stage || "").includes("前") ? "early" : (String(data.stage || "").includes("终") || String(data.stage || "").includes("后") ? "late" : "mid"));

    if (typeof Placement !== "undefined") Placement.validateArchive(restoredAnalysis);
    if (data.match_results && typeof MatchStudy !== "undefined") MatchStudy.validate(data.match_results, candidates);
    if(beginPuzzleImport()===false)return;
    pzNumChoices = free ? 0 : 4;
    document.getElementById("pzChoiceSel").value = String(pzNumChoices);
    pzData = {
      _imported: true,
      _legacyScores: legacyScores,
      assisted: data.assisted === true,
      requested_num_choices: data.requested_num_choices,
      primary:data.primary==="Miai C 2612"?data.primary:null,teacher_version:data.teacher_version,
      live_miai:data.live_miai===true && data.primary==="Miai C 2612",
      score_version: data.score_version,
      mode: free ? "free" : isBW ? "best_worst" : "single",
      imported_prev_choice: data.user_choice || null,
      puzzle_id: null,
      stage: stageKey,
      stage_cn: data.stage || "复刻题",
      turn: (data.round && data.round.turn) || 0,
      num_choices: free ? 0 : options.length,
      shanten: Number.isInteger(data.self?.shanten) ? data.self.shanten : undefined,
      waits: (data.self && data.self.waits) || [],
      at_furiten: !!(data.self && data.self.at_furiten),
      board,
      hidden_hands: data.hidden_hands || null,
      ron_tiles: Array.isArray(data.ron_tiles) ? data.ron_tiles : null,
      replay: data.replay || null,
      majsoul_meta: puzzleOrigin(data.majsoul_meta),
      options,
      ranked,
      all_legal: candidates,
      comparison_partial: comparison?.partial !== false,
      diagnoses: data.diagnoses,
      match_results: data.match_results || null,
      _terminalMode: Object.values(data.match_results || {}).at(-1)?.first?.perspective,
      model_tag: data.model || "unknown",
      analysis_status: hasRestoredAnalysis ? "ready" : "none",
      rollout_model: Object.values(restoredAnalysis)[0]?.rollout_model || "miai",
      analysis: hasRestoredAnalysis ? restoredAnalysis : null,
    };
    resetPuzzlePicks();
    pushPuzzleToHistory();
    renderPuzzle();
    showToast(`已导入何切：${board.round_label} 第 ${pzData.turn} 巡`);
    return;
  }

  // No mortal_options yet (e.g. exported from 全局) -> convert via /api/import_as_puzzle + rollout!
  if (data.replay && data.replay.seed !== undefined) {
    if(beginPuzzleImport()===false)return;
    const mode = reviewCard ? 0 : data.blind === true && [0,4].includes(data.requested_num_choices)
      ? data.requested_num_choices : pzNumChoices;
    const generation = ++pzLoadGeneration;
    pzLoading = true;
    clearPuzzleAnswers();
    const opts = document.getElementById("pzOptions");
    opts.className = "pz-options";
    opts.textContent = "正在将当前局面转为何切并启动推演…";
    for (const id of ["genPuzzleBtn", "prevPzBtn", "takeOverPzBtn"]) {
      const btn = document.getElementById(id);
      if (btn) btn.disabled = true;
    }
    try {
      const res = await fetch("/api/import_as_puzzle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...data.replay, max_choices: mode }),
      });
      if (generation !== pzLoadGeneration) return;
      if (!res.ok) throw new Error(await res.text());
      const puzzle = await res.json();
      if (generation !== pzLoadGeneration) return;
      if (reviewCard) PracticeBook.attach(puzzle, reviewCard);
      else if (data.blind === true) {
        pzNumChoices = mode;
        document.getElementById("pzChoiceSel").value = String(mode);
      }
      pzData = { ...puzzle, _imported:true, _blindCopy:data.blind === true };
      resetPuzzlePicks();
      pushPuzzleToHistory();
      renderPuzzle();
      if (pzData.puzzle_id && ["computing","partial"].includes(pzData.analysis_status)) {
        pollPuzzleAnalysis(pzData.puzzle_id);
      }
      showToast(reviewCard ? "已打开错题 · 自由切复练" :
        `已转何切：${pzData.board.round_label} 第${pzData.turn}巡`);
    } catch (e) {
      if (generation !== pzLoadGeneration) return;
      if (pzData) {
        restorePuzzleContext(pzHistory[pzHistIdx]);
        renderPuzzle();
        if (pzData.puzzle_id && ["computing","partial"].includes(pzData.analysis_status)) {
          pollPuzzleAnalysis(pzData.puzzle_id);
        }
      } else {
        opts.textContent = "局面还原失败，请重试或点击下一题。";
      }
      throw e;
    } finally {
      if (generation === pzLoadGeneration) {
        pzLoading = false;
        syncPuzzleNavigation();
        renderMajsoulQueueBar();
      }
    }
    return;
  }

  alert("无法识别的文件格式，请选择本网页导出的牌局文件。");
}

async function importJsonFile(file) {
  if (!file) return;
  try {
    if (file.size > 33 * 1024 * 1024) throw new Error("文件超过整场备份上限 33 MiB");
    if (/\.(?:mjlog|xml|gz)$/i.test(file.name)) return await importReportFile(file);
    const text = await file.text();
    if (/^\s*</.test(text)) return await importReportFile(file);
    let data = null;
    try { data = JSON.parse(text); } catch (_) {}
    if (!data) throw new Error("文件不是有效的 JSON 格式");
    if (file.size > 24 * 1024 * 1024 && data.format !== "miao-replay-1") throw new Error("原始文件超过 24 MiB");
    if (data.format === "miao-replay-1" || data.format === "miao-public-actions-1" || data.split_logs || (Array.isArray(data.log) && Array.isArray(data.name)) ||
        (Array.isArray(data.rounds) && (data.format==="dojo_mjai" || data.head || data.uuid))) {
      return await importReportFile(file);
    }
    await applyImportedJson(data);
  } catch (e) {
    console.error(e);
    alert("导入牌局失败：" + (e.message || e));
  }
}

async function handleImportJson(event) {
  const file = event.target.files && event.target.files[0];
  try {
    await importJsonFile(file);
  } finally {
    event.target.value = "";
  }
}

let dragDepth = 0;
window.addEventListener("dragenter", (e) => {
  e.preventDefault();
  dragDepth++;
  document.getElementById("dropOverlay").classList.add("show");
});
window.addEventListener("dragover", (e) => { e.preventDefault(); });
window.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) document.getElementById("dropOverlay").classList.remove("show");
});
window.addEventListener("drop", async (e) => {
  e.preventDefault();
  dragDepth = 0;
  document.getElementById("dropOverlay").classList.remove("show");
  const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
  if (file) await importJsonFile(file);
});


document.addEventListener("keydown", (e) => {
  if (["matchSetup","matchReplay","lensDialog","faceDialog","coachDialog","sequenceDialog","southDialog","intakeDialog","syncDialog","growthDialog","trendDialog","miaiDialog"].some(id=>document.getElementById(id)?.open)) return;
  // The library keeps activeTab for exporting the underlying board. Its
  // visible dock mode must override all background gameplay shortcuts.
  const visible = document.getElementById("modeSeg")?.dataset?.idx;
  if (visible != null && visible !== (activeTab === "puzzle" ? "0" : "1")) return;
  if (e.defaultPrevented || e.isComposing || e.repeat || e.ctrlKey || e.metaKey || e.altKey ||
      e.target?.closest?.("input, select, textarea, summary, [contenteditable=true], .pz-perspective button, .pz-metric-switch button, .decision-review button, .rk-panel button")) return;
  if (document.querySelector?.(".play-cfg-pop.show")) {
    if (e.key === "Escape") closeAllDockPopovers();
    return;
  }
  if (activeTab === "play") {
    if (e.key === "Escape" && gState && !busy && !gState.waiting_for_bots && !gState.pending_round_summary && !gState.game_over) {
      const passAct = (gState.legal_actions || []).find(a => a.kind === "pass");
      if (passAct) {
        e.preventDefault();
        doAction(passAct.idx);
      }
    }
    return;
  }
  if (activeTab !== "puzzle" || !pzData) return;
  const k = e.key.toUpperCase();
  if (!pzRevealed) {
    if (isFreePuzzle()) return;
    const opt = /^[1-9]$/.test(k) ? pzData.options[Number(k) - 1] : pzData.options.find(o => o.letter === k);
    if (opt) {
      e.preventDefault();
      answerPuzzle(opt.letter);
    }
  } else if (e.key === " " || e.key === "Enter") {
    if (e.target?.closest?.("button, a")) return;
    e.preventDefault();
    loadPuzzle();
  }
});

/* ===== Majsoul One-Click Import (Play 1: Mistake Queue, Play 2: Original/Random Wall Takeover) ===== */
let msJob = null;
let msJobIdx = 0;
let msPlayContext = null;
let msPrewarmed = null; // { jobId, idx, numChoices, data }
let msPrewarmGeneration = 0;

function invalidatePrewarm() {
  msPrewarmGeneration++;
  msPrewarmed = null;
}

function prewarmNextMajsoulMistake(jobId, nextIdx, numChoices) {
  if (!msJob || msJob.job_id !== jobId || nextIdx >= msJob.items.length) return;
  if (msPrewarmed && msPrewarmed.jobId === jobId && msPrewarmed.idx === nextIdx && msPrewarmed.numChoices === numChoices) return;
  const generation = ++msPrewarmGeneration;
  fetch("/api/majsoul_load_turn", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      job_id: jobId,
      item_index: nextIdx,
      target_mode: "puzzle",
      wall_mode: "original",
      num_choices: numChoices,
      background: true,
    }),
  })
    .then(r => (r.ok ? r.json() : null))
    .then(data => {
      if (data && generation === msPrewarmGeneration && msJob && msJob.job_id === jobId) {
        msPrewarmed = { jobId, idx: nextIdx, numChoices, data };
      }
    })
    .catch(() => {});
}

function renderMajsoulQueueBar() {
  const choices=document.getElementById("pzChoiceSel");
  if(choices) choices.disabled=!!msJob?.study;
  const bar = document.getElementById("msQueueBar");
  if (!bar) return;
  if (!msJob || !msJob.items || !msJob.items.length) {
    bar.style.display = "none";
    bar.innerHTML = "";
    return;
  }
  const it = msJob.items[msJobIdx] || {};
  const total = msJob.items.length;
  const meta = pzData?.majsoul_meta;
  const current = meta && meta.item_index===msJobIdx && meta.job_id===msJob.job_id;
  const source = msJob.live_miai ? "全局" : current && meta.source==="tenhou" ? "天凤" : "雀魂";
  const wall = current && meta.wall_source==="reconstructed" ? "重建牌山 · " : "";
  const gradeLabel=msJob.review_grade==="mid"?"可改进":msJob.review_grade==="low"?"恶手":"错题";
  const tag = wall + (msJob.study ? `个人复习 ${msJobIdx+1}/${total} · ${it.label||""} 第${it.turn||"?"}巡` : total > 1
    ? `${source}${gradeLabel} ${msJobIdx + 1}/${total} · ${it.label || ""} 第${it.turn || "?"}巡`
    : `${source}${msJob.review_grade||msJob.live_miai||msJob.miai_mistakes?gradeLabel:"复刻"} · ${it.label || ""} 第${it.turn || "?"}巡`);
  bar.style.display = "flex";
  bar.innerHTML = `
    <span class="ms-queue-title" title="${paipuHtml(tag)}">${paipuHtml(tag)}</span>
    <span class="ms-queue-btns">
      ${total > 1 ? `<button class="ms-q-btn" onclick="loadMajsoulMistakeItem(${msJobIdx - 1})" ${msJobIdx <= 0 || pzLoading ? "disabled" : ""}>◀</button>` : ""}
      ${total > 1 ? `<button class="ms-q-btn" onclick="loadMajsoulMistakeItem(${msJobIdx + 1})" ${msJobIdx >= total - 1 || pzLoading ? "disabled" : ""}>▶</button>` : ""}
      <button class="ms-q-btn" onclick="exitMajsoulQueue()">${msJob.returnToPlay?"返回结算":msJob.returnToReview?"返回复盘":msJob.returnToLibrary?"返回牌谱":msJob.study?"返回":"退出"}</button>
    </span>`;
  if(!pzLoading && (msJob.study||pzData?._study?.direct||pzData?.review_next||pzData?.review_warning)) ReviewDesk.showStatus(bar,pzData);
}

function exitMajsoulQueue(silent = false, finishedJob = null) {
  if(msJob&&!msJob.study&&typeof ReviewDesk!=="undefined"&&!ReviewDesk.canLeave(msJob))return false;
  if(!silent && (msJob?.returnToPlay||msJob?.returnToLibrary))return PlayReview.back();
  const dojoQueue=msJob?.live_miai;
  if(msJob?.study){
    if(!silent) return ReviewDesk.finish(msJob);
    if(finishedJob!==msJob && !ReviewDesk.canLeave(msJob))return false;
    ReviewDesk.leave(msJob);
    pzNumChoices=msJob.originalChoices;
    document.getElementById("pzChoiceSel").value=String(pzNumChoices);
  }
  // An earlier restore or generation may still be waiting on the network.
  pzLoadGeneration++;
  pzLoading = false;
  invalidatePrewarm();
  msJob = null;
  msJobIdx = 0;
  syncPuzzleNavigation();
  renderMajsoulQueueBar();
  if (!silent) {
    showToast(dojoQueue?"已退出全局错题，回到常规何切":"已退出雀魂错题本，回到常规「一念之间」");
    loadPuzzle(true);
  }
}

function wallDescription(meta) {
  const source = meta.wall_source === "recorded" ? "原牌山" :
    meta.wall_source === "reconstructed" ? "重建牌山" : "牌山来源未明";
  return meta.wall_mode === "random" ? source + " · 余牌重洗" : source;
}

function renderMajsoulPlayBar() {
  const bar = document.getElementById("msPlayBar");
  if (!bar) return;
  if (!msPlayContext) {
    bar.style.display = "none";
    bar.innerHTML = "";
    return;
  }
  const m = msPlayContext;
  const modeTag = wallDescription(m);
  const base = wallDescription({...m, wall_mode:"original"});
  const note = m.wall_source === "reconstructed" ? "缺少原牌山，未记录的牌序由本机补全。" : "";
  bar.style.display = "inline-flex";
  bar.innerHTML = `
    <span title="${note}">${m.source === "tenhou" ? "天凤" : "雀魂"} · ${paipuHtml(m.label || "")} 第${paipuHtml(m.turn || "?")}巡（${modeTag}）</span>
    <button class="ms-q-btn" onclick="reloadMajsoulPlayTurn('original')" title="${note}回到本巡重打">${base}</button>
    <button class="ms-q-btn" onclick="reloadMajsoulPlayTurn('random')" title="保留已摸的牌与王牌，重洗剩余可摸牌">余牌重洗</button>
  `;
}

function clearMajsoulPlayBar() {
  msPlayContext = null;
  renderMajsoulPlayBar();
}

async function loadMajsoulMistakeItem(idx) {
  if (!msJob || !msJob.items || idx < 0 || idx >= msJob.items.length || pzLoading) return;
  if(msJob.study){
    msJob.loadError=null;
    syncCurrentPuzzleHistory();
    if(pzData && pzData===msJob.items[idx].saved)return;
  }
  if(msJob.study && idx!==msJobIdx){
    const known=pzHistory.findLastIndex(e=>e.job===msJob && e.itemIndex===idx);
    if(known>=0){
      syncCurrentPuzzleHistory();
      restorePuzzleFromHistory(known);
      return;
    }
  }
  const adjacent = pzHistIdx + Math.sign(idx - msJobIdx);
  const entry = pzHistory[adjacent];
  if (idx !== msJobIdx && entry?.job === msJob && entry.itemIndex === idx && entry.choices === pzNumChoices) {
    syncCurrentPuzzleHistory();
    restorePuzzleFromHistory(adjacent);
    return;
  }
  const generation = ++pzLoadGeneration;
  const previousIdx = msJobIdx;
  msJobIdx = idx;
  clearPuzzleAnswers();
  stopPuzzlePoll();
  if (typeof stopDeepRolloutPoll === "function") stopDeepRolloutPoll(true);
  pzLoading = true;
  renderMajsoulQueueBar();
  const btn = document.getElementById("genPuzzleBtn");
  if (btn) { btn.textContent = "还原中…"; btn.disabled = true; }
  const optsEl = document.getElementById("pzOptions");
  if (optsEl) {
    optsEl.className = "pz-options";
    optsEl.innerHTML = `<span style="grid-column:1/-1;color:#fde68a;font-size:12.5px;">正在还原牌谱并启动推演…</span>`;
  }
  try {
    if(msJob.study){
      const item=msJob.items[idx];
      const data=await ReviewDesk.load(item);
      if(generation!==pzLoadGeneration)return;
      item.saved=pzData=data;
    } else if (
      msPrewarmed &&
      msPrewarmed.jobId === msJob.job_id &&
      msPrewarmed.idx === idx &&
      msPrewarmed.numChoices === pzNumChoices
    ) {
      pzData = msPrewarmed.data;
      invalidatePrewarm();
    } else {
      const res = await fetch("/api/majsoul_load_turn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: msJob.job_id,
          item_index: idx,
          target_mode: "puzzle",
          wall_mode: "original",
          num_choices: pzNumChoices,
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      if (generation !== pzLoadGeneration) return;
      pzData = data;
    }
    if(pzData?.linked_review&&typeof ReviewDesk!=="undefined")ReviewDesk.link(pzData,msJob,idx);
    resetPuzzlePicks();
    pushPuzzleToHistory(msJob, idx);
    if(msJob.study && msJob.items[idx].assisted)ReviewDesk.takeover(msJob.items[idx].key);
    renderPuzzle();
    if (pzData.puzzle_id && (pzData.analysis_status === "computing" || pzData.analysis_status === "partial")) {
      pollPuzzleAnalysis(pzData.puzzle_id);
    }
    if(!msJob.study&&!msJob.live_miai&&!msJob.miai_mistakes)prewarmNextMajsoulMistake(msJob.job_id, idx + 1, pzNumChoices);
  } catch (e) {
    if (generation !== pzLoadGeneration) return;
    console.error(e);
    msJobIdx = previousIdx;
    if (pzData) {
      restorePuzzleContext(pzHistory[pzHistIdx]);
      renderPuzzle();
      if (["computing", "partial"].includes(pzData.analysis_status)) pollPuzzleAnalysis(pzData.puzzle_id);
    }
    if(msJob?.study){
      msJob.loadError={idx,message:e.message || String(e)};
      if(!pzData){
        msJobIdx=idx;
        if(optsEl)optsEl.textContent="可重新加载本题或跳过，跳过不计成绩。";
        for(const id of ["pzHumanHand","pzActionBar"])document.getElementById(id).textContent="";
      }
    }
    showToast("局面还原失败：" + (e.message || e));
  } finally {
    if (generation === pzLoadGeneration) {
      pzLoading = false;
      syncPuzzleNavigation();
      renderMajsoulQueueBar();
    }
  }
}

async function loadMajsoulPlayTurn(jobId, itemIndex, wallMode = "original", studyKey=null) {
  const diffs = [
    document.getElementById("diff1").value || "konten",
    document.getElementById("diff2").value || "konten",
    document.getElementById("diff3").value || "konten",
  ];
  showToast(wallMode === "random" ? "正在重洗余牌…" : "正在按记录还原局面…");
  try {
    if (!await playRequest("/api/majsoul_load_turn", {
      job_id: jobId, item_index: itemIndex, target_mode: "play",
      wall_mode: wallMode, difficulties: diffs,
    })) return;
    msPlayContext = gState.majsoul_meta || { job_id: jobId, item_index: itemIndex, wall_mode: wallMode };
    if(typeof ReviewDesk!=="undefined") ReviewDesk.takeover(studyKey);
    switchTab("play");
    renderMajsoulPlayBar();
    showToast(`已接管 ${msPlayContext.label || ""} 第${msPlayContext.turn || "?"}巡（${wallDescription(msPlayContext)}）`);
  } catch (e) {
    console.error(e);
    showToast("接管失败：" + (e.message || e));
  }
}

function reloadMajsoulPlayTurn(wallMode) {
  if (!msPlayContext) return;
  loadMajsoulPlayTurn(msPlayContext.job_id, msPlayContext.item_index || 0, wallMode);
}

async function startMajsoulMistakeJob(job, itemIndex=0) {
  if(exitMajsoulQueue(true)===false)return;
  msJob = job;
  if(job.study){
    ReviewDesk.enter(job);
    pzNumChoices=0;
    document.getElementById("pzChoiceSel").value="0";
  }
  msJobIdx = itemIndex;
  activeTab = "puzzle";
  _applyDockModeUi("puzzle");
  renderPuzzleStats();
  requestAnimationFrame(rescaleAllTableStages);
  await loadMajsoulMistakeItem(itemIndex);
}

async function initMajsoulImportFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const jobId = params.get("import_job");
  if (!jobId) return false;
  try {
    window.history.replaceState({}, "", window.location.pathname);
    const res = await fetch(`/api/majsoul_import_job/${encodeURIComponent(jobId)}`);
    if (!res.ok) throw new Error(await res.text());
    const job = await res.json();
    if (job.mode === "play") {
      await loadMajsoulPlayTurn(job.job_id, 0, job.wall_mode || "original");
      return true;
    }
    await startMajsoulMistakeJob(job);
    return true;
  } catch (e) {
    console.error(e);
    showToast("雀魂导入任务已过期或无效：" + (e.message || e));
    return false;
  }
}

document.addEventListener("click", (e) => {
  for (const item of DOCK_POPOVERS) {
    const pop = document.getElementById(item.pop);
    const btn = document.getElementById(item.btn);
    if (pop && pop.classList.contains("show") && !pop.contains(e.target) && (!btn || !btn.contains(e.target))) {
      pop.classList.remove("show");
    }
  }
});

mountTableStage("playTableWrap", "");
mountTableStage("pzTableWrap", "pz");
initTableStageScaler();
initTileBack();
initSelectors();
updatePlayCfgSummary();
initHandHoverHighlight("humanHand", "playTableWrap");
initHandHoverHighlight("pzHumanHand", "pzTableWrap");
function openAugustLink() {
  if (window.location.hash === "#play") {
    onMainModeChange("play");
    return;
  }
  if (typeof MiaiReview !== "undefined" && MiaiReview.hasTarget()) {
    _applyDockModeUi("paipu");
    // The review loads the requested game first. Refresh the underlying
    // library when the dialog closes, not during the opening request.
    return MiaiReview.open(true);
  }
  if (window.location.hash==="#trends") {
    _applyDockModeUi("paipu");
    refreshPaipuLibrary();
    TrendView.open();
    return;
  }
  if (window.location.hash==="#sync") {
    _applyDockModeUi("paipu");
    refreshPaipuLibrary();
    AccountSync.open();
    return;
  }
  if (["#training","#jade14","#august"].includes(window.location.hash) && !document.getElementById("coachDialog").open) {
    CoachTraining.training(window.location.hash==="#august"?1:0);
    return;
  }
  if (["#growth","#intake"].includes(window.location.hash) || (typeof ReplayIntake !== "undefined" && ReplayIntake.hasTarget())) {
    _applyDockModeUi("paipu");
    refreshPaipuLibrary();
    if (window.location.hash==="#growth") GrowthReport.open();
    else ReplayIntake.openLink();
    return;
  }
  if (window.location.hash === "#sequence" && !document.getElementById("sequenceDialog")?.open) {
    _applyDockModeUi("paipu");
    refreshPaipuLibrary().then(()=>{
      if(window.location.hash==="#sequence" && !document.getElementById("seqFeatured").hidden)SequenceReview.series();
    });
    return;
  }
}
window.addEventListener("hashchange", openAugustLink);
(async () => {
  const handled = await initMajsoulImportFromUrl();
  if (!handled) {
    if (window.location.hash === "#play") {
      switchTab("play");
      return;
    }
    fetchState();
    const directCourse = ["#training","#august","#jade14","#sequence","#growth","#intake","#sync","#trends"].includes(window.location.hash) || (typeof ReplayIntake !== "undefined" && ReplayIntake.hasTarget()) || (typeof MiaiReview !== "undefined" && MiaiReview.hasTarget());
    switchTab("puzzle", !directCourse);
    if (directCourse) {
      // Direct entry should not queue an unrelated Miai C analysis underneath.
      openAugustLink();
      if(window.location.hash==="#trends" || (typeof MiaiReview !== "undefined" && MiaiReview.hasTarget()))return; // Closes onto the library.
      const target = (typeof ReplayIntake !== "undefined" && ReplayIntake.hasTarget())?"intakeDialog":
        ({"#sequence":"sequenceDialog","#growth":"growthDialog","#intake":"intakeDialog","#sync":"syncDialog"})[window.location.hash] || "coachDialog";
      document.getElementById(target)?.addEventListener("close", () => {
        if (activeTab === "puzzle" && !pzData && !pzLoading && !msJob) loadPuzzle();
      }, {once:true});
    }
  }
})();
