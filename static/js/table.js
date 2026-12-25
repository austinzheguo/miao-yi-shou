const Z_CN = { E:"东", S:"南", W:"西", N:"北", P:"白", F:"发", C:"中" };
const DIFF_OPTS = [
  ["konten", "魂天"],
  ["saint",  "雀圣"],
  ["master", "雀豪"],
  ["expert", "雀杰"],
];

let gState = null;
let hoveredPlayPai = null;
const playPanels = { ukeire: true, eval: true, hint: false };
let modelTagStr = "Miai C 2612";
let busy = false;
let botTimer = null;

function clearBotTimer() {
  if (botTimer !== null) {
    clearTimeout(botTimer);
    botTimer = null;
  }
}

function tileSvgName(pai) {
  // Each of the 34 faces and three red fives has its own view in the sprite.
  return "riichi.svg?v=celadon2#tile-" + pai;
}

function initSelectors() {
  for (const id of ["diff1", "diff2", "diff3"]) {
    const sel = document.getElementById(id);
    sel.innerHTML = DIFF_OPTS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
    sel.addEventListener("change", () => {
      updateDifficultiesLive();
      if (typeof updatePlayCfgSummary === "function") updatePlayCfgSummary();
    });
  }
}

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById("toastMsg");
  el.textContent = msg;
  el.classList.add("show");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
}

function deaka(p) { return p && p.endsWith("r") ? p.slice(0, -1) : p; }

function tileHtmlForBoard(pai, doraTiles, size="sm", extraCls="", onClickJs="", skipDoraGlow=false) {
  if (typeof pai !== "string" || !/^(?:[1-9][mps]|5[mps]r|[ESWNPFC])$/.test(pai)) return "";
  const isRed = pai.endsWith("r");
  const d = deaka(pai);
  const isDora = !skipDoraGlow && doraTiles && doraTiles.includes(d);
  let cls = `tile ${size} `;
  if (isRed) cls += "red5 ";
  if (isDora) cls += "dora ";
  cls += extraCls;
  const clickAttr = onClickJs ? `onclick="${onClickJs}"` : "";
  const source=typeof TileFaces==="undefined"?"/static/tiles/"+tileSvgName(pai):TileFaces.url(pai);
  return `<div class="${cls}" data-tile-key="${d}" ${clickAttr} title="${pai}"><span class="tile-surface"><img src="${source}" alt="${pai}" /></span></div>`;
}

function initHandHoverHighlight(handId, viewId) {
  const handEl = document.getElementById(handId);
  const viewEl = document.getElementById(viewId);
  if (!handEl || !viewEl) return;
  let activeTile = null;
  const clear = () => {
    activeTile = null;
    viewEl.querySelectorAll(".tile.same-hi").forEach(el => el.classList.remove("same-hi"));
  };
  handEl.addEventListener("mouseover", (e) => {
    const tile = e.target.closest(".tile[data-tile-key]");
    if (!tile || !handEl.contains(tile) || tile === activeTile) return;
    clear();
    activeTile = tile;
    const key = tile.dataset.tileKey;
    viewEl.querySelectorAll(
      `.river-box .tile[data-tile-key="${key}"], .melds-wrap .tile[data-tile-key="${key}"], .side-melds .tile[data-tile-key="${key}"], .corner-dora .tile[data-tile-key="${key}"]`
    ).forEach(el => el.classList.add("same-hi"));
  });
  handEl.addEventListener("mouseleave", clear);
}

function actionSealMeta(kind) {
  if (kind === "tsumo" || kind === "ron" || kind === "hora") return { ch: "和", cls: "win" };
  if (kind === "riichi" || kind === "reach") return { ch: "立", cls: "riichi" };
  if (kind === "pon") return { ch: "碰", cls: "call" };
  if (kind === "chi") return { ch: "吃", cls: "call" };
  if (kind === "ankan" || kind === "kakan" || kind === "daiminkan") return { ch: "杠", cls: "call" };
  if (kind === "kyushu" || kind === "ryukyoku") return { ch: "流", cls: "pass" };
  return { ch: "过", cls: "pass" };
}

function tileHtml(pai, size="sm", extraCls="", onClickJs="", skipDoraGlow=false) {
  const dt = gState ? gState.dora_tiles : null;
  return tileHtmlForBoard(pai, dt, size, extraCls, onClickJs, skipDoraGlow);
}

const TILE_BACK_KEY = "konten_dojo_tile_back_v1";
const TABLE_CLOTH_KEY = "konten_dojo_table_cloth_v1";

function setTableCloth(value) {
  const cloth = ["plain", "indigo"].includes(value) ? value : "sakura";
  document.body.dataset.cloth = cloth;
  try { localStorage.setItem(TABLE_CLOTH_KEY, cloth); } catch (_) {}
  document.querySelectorAll(".cloth-choice").forEach(btn => {
    btn.setAttribute("aria-pressed", String(btn.dataset.cloth === cloth));
  });
}

function tileBackKey(){
  const mode=document.body.dataset.face;
  return !mode||mode==="celadon"?TILE_BACK_KEY:TILE_BACK_KEY+"."+mode;
}
function restoreTileBack(){
  let saved;
  try{saved=localStorage.getItem(tileBackKey());}catch{}
  setTileBack(saved);
}
function setTileBack(color) {
  const valid = ["red", "green", "amber", "blue", "black", "navy"];
  const c = valid.includes(color) ? color : tileBackKey()===TILE_BACK_KEY?"amber":"navy";
  document.body.dataset.tileBack = c;
  try { localStorage.setItem(tileBackKey(), c); } catch (_) {}
  document.querySelectorAll(".back-dot").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.back === c);
    btn.setAttribute("aria-pressed", String(btn.dataset.back === c));
  });
}
function initTileBack() {
  const dots = [
    ["navy", "靛蓝"], ["red", "朱红"], ["green", "翡翠绿"], ["amber", "琥珀黄"], ["blue", "宝蓝"], ["black", "黑金"],
  ].map(([c, t]) => `<button class="back-dot c-${c}" data-back="${c}" onclick="setTileBack('${c}')" aria-label="${t}牌背" title="${t}"></button>`).join("");
  document.querySelectorAll(".corner-back").forEach(el => {
    el.innerHTML = `<button class="cloth-choice" data-cloth="sakura" onclick="setTableCloth('sakura')" title="樱月桌布">樱月</button>
      <button class="cloth-choice" data-cloth="indigo" onclick="setTableCloth('indigo')" title="蓝绒桌布">蓝绒</button>
      <button class="cloth-choice" data-cloth="plain" onclick="setTableCloth('plain')" title="素绒桌布">素绒</button>
      <span class="back-picker-lbl">牌背</span>${dots}
      <button class="cloth-choice face-open" type="button" aria-haspopup="dialog" aria-controls="faceDialog">牌面</button>`;
  });
  let cloth;
  try {
    cloth = localStorage.getItem(TABLE_CLOTH_KEY);
  } catch (_) {}
  setTableCloth(cloth);
  if(typeof TileFaces!=="undefined")TileFaces.init();
  restoreTileBack();
}

/** Shared Tenhou-style wide table renderer used by BOTH 实战练习 (prefix="") and 一念之间 (prefix="pz"). */
function renderSharedTable(prefix, board, shanten, waits, atFuriten, canWin = false, revealHands = null) {
  const id = (base) => prefix ? prefix + base[0].toUpperCase() + base.slice(1) : base;
  const dt = board.dora_tiles || [];

  document.getElementById(id("roundTitle")).textContent = board.round_label;
  document.getElementById(id("liveLeft")).textContent = board.live_left;
  document.getElementById(id("kyotaku")).textContent = board.kyotaku;
  const honbaEl = document.getElementById(id("honbaVal"));
  if (honbaEl) honbaEl.textContent = board.honba;

  // Compact top-left Dora Indicator strip (standard 5 slots: 1 initial + up to 4 Kan)
  const markers = (board.dora_markers || []).slice(0, 5);
  let doraHtml = markers.map(m => tileHtmlForBoard(m, dt, "dora-sm", "", "", true)).join("");
  for (let i = markers.length; i < 5; i++) {
    doraHtml += `<div class="tile dora-sm back"></div>`;
  }
  document.getElementById(id("doraBox")).innerHTML = doraHtml;

  // Helper: render meld with authentic called-tile position (上家/对家/下家), kakan stacked pair & ankan hidden ends
  const renderMeld = (m, seat) => {
    const isSide = (seat === 1 || seat === 3);
    const isAnkan = m.type === "ankan";
    const isKakan = m.type === "kakan";
    const rawTiles = m.tiles || [];
    let cIdx = (typeof m.called_idx === "number") ? m.called_idx : -1;
    if (!isAnkan && cIdx < 0 && m.called) {
      cIdx = m.type === "chi" ? 0 : rawTiles.indexOf(m.called);
    }
    if (isKakan && cIdx < 0) cIdx = 0;

    let items;
    if (isKakan && rawTiles.length === 4) {
      const addIdx = (typeof m.added_idx === "number" && m.added_idx >= 0 && m.added_idx < 4 && m.added_idx !== cIdx)
        ? m.added_idx
        : (cIdx + 1 < 4 ? cIdx + 1 : 0);
      const addedTile = rawTiles[addIdx];
      items = [];
      for (let idx = 0; idx < rawTiles.length; idx++) {
        if (idx === addIdx) continue;
        items.push({
          t: rawTiles[idx],
          isCalled: idx === cIdx,
          addedTile: idx === cIdx ? addedTile : null,
          isEnd: false,
        });
      }
    } else {
      items = rawTiles.map((t, idx) => ({
        t,
        isCalled: !isAnkan && idx === cIdx,
        addedTile: null,
        isEnd: idx === 0 || idx === rawTiles.length - 1,
      }));
    }

    // For seat 1 (下家, right) and seat 2 (对家, top), reverse display order so the called tile sits on the side facing its source player
    if (seat === 1 || seat === 2) items.reverse();
    const tilesHtml = items.map(({ t, isCalled, addedTile, isEnd }) => {
      if (isAnkan && isEnd) {
        return `<div class="tile ${isSide ? 'meld-v' : 'meld-h'} back"></div>`;
      }
      if (isSide) {
        if (addedTile) {
          const baseHtml = tileHtmlForBoard(t, dt, "meld-v called-upright");
          const addHtml = tileHtmlForBoard(addedTile, dt, "meld-v called-upright");
          // Protrude added tile toward the table center (left for seat 1 right-side, right for seat 3 left-side)
          return `<div class="kakan-stack-v">${seat === 1 ? addHtml + baseHtml : baseHtml + addHtml}</div>`;
        }
        const cls = isCalled ? "meld-v called-upright" : (seat === 3 ? "meld-v left-rot" : "meld-v");
        return tileHtmlForBoard(t, dt, cls);
      }
      if (addedTile) {
        const sizeCls = seat === 0 ? "sm" : "meld-h";
        const baseHtml = tileHtmlForBoard(t, dt, sizeCls, "called-side");
        const addHtml = tileHtmlForBoard(addedTile, dt, sizeCls, "called-side");
        // Stack added tile above for bottom seat 0, below (toward center) for top seat 2
        return `<div class="kakan-stack-h">${seat === 0 ? addHtml + baseHtml : baseHtml + addHtml}</div>`;
      }
      return tileHtmlForBoard(t, dt, seat === 0 ? "sm" : "meld-h", isCalled ? "called-side" : "");
    }).join("");
    return isSide ? `<div class="meld-col">${tilesHtml}</div>` : `<div class="meld-group">${tilesHtml}</div>`;
  };

  // Today's dealer is not necessarily the starting East. Old snapshots may lack seat IDs.
  const seatRanks = Array.isArray(board.seat_ranks) && board.seat_ranks.length === 4
    && board.seat_ranks.every(r => Number.isInteger(r) && r >= 1 && r <= 4)
    && new Set(board.seat_ranks).size === 4 ? board.seat_ranks
    : board.scores.map(score => 1 + board.scores.filter(s => s > score).length);
  const selfScore = Number(board.scores[0] || 0);

  for (let s = 0; s < 4; s++) {
    const isOya = s === board.oya;
    const isRiichi = !!board.riichi_declared[s];
    // Center Box embedded wind + score + 1000-pt Riichi bar
    const edgeEl = document.getElementById(id("seatEdge") + s);
    if (edgeEl) {
      edgeEl.innerHTML = `<span class="wind-badge ${isOya ? 'oya' : ''}">${paipuHtml(board.seat_winds[s])}</span><span class="score-val">${paipuHtml(board.scores[s])}</span>`;
    }
    const rBar = document.getElementById(id("riichiBar") + s);
    if (rBar) rBar.classList.toggle("show", isRiichi);

    // Seat info chip
    if (s === 0) {
      const rTag = isRiichi ? `<span class="riichi-tag">立直</span>` : "";
      document.getElementById(id("seatInfo") + "0").innerHTML = `<div class="seat-bar">
        <span class="wind-badge ${isOya ? 'oya' : ''}">${paipuHtml(board.seat_winds[0])}</span>
        <span>${seatRanks[0]}位</span>
        <span class="score-val">${paipuHtml(board.scores[0])}</span>
        ${rTag}
      </div>`;
    } else {
      const diff = selfScore - Number(board.scores[s] || 0);
      const diffTxt = diff > 0 ? `+${diff.toLocaleString("en-US")}` : (diff < 0 ? diff.toLocaleString("en-US") : "±0");
      const diffCol = diff > 0 ? "#86efac" : (diff < 0 ? "#fca5a5" : "#9ec4b6");
      const chipCls = "seat-chip" + (isRiichi ? " riichi-on" : "") + (board.last_actor === s ? " active-turn" : "");
      const rTxt = isRiichi ? ` <span style="color:#fde68a;font-weight:700;">· 立直</span>` : "";
      document.getElementById(id("seatInfo") + s).innerHTML = `<div class="${chipCls}" title="${paipuHtml(board.names[s])} · ${paipuHtml(board.scores[s])}点"><span>${seatRanks[s]}位</span> <span style="color:${diffCol};font-weight:700;">${diffTxt}</span>${rTxt}</div>`;
    }

    // Melds
    document.getElementById(id("melds") + s).innerHTML = (board.melds[s] || []).map(m => renderMeld(m, s)).join("");

    // Rivers: strictly 6 tiles/row (rows 0, 1, and row 2 holds 12..end)
    const discs = board.discards[s] || [];
    const rSize = (s === 0 || s === 2) ? "river-tb" : "river-lr";
    const rows = [];
    for (let i = 0; i < discs.length; i++) {
      const rIdx = Math.min(2, Math.floor(i / 6));
      if (!rows[rIdx]) rows[rIdx] = [];
      const d = discs[i];
      let ex = "";
      if (d.tsumogiri) ex += "tsumogiri ";
      if (d.riichi) ex += "riichi-tile ";
      if (d.called) ex += "called-away ";
      rows[rIdx].push(tileHtmlForBoard(d.pai, dt, rSize, ex));
    }
    document.getElementById(id("river") + s).innerHTML = rows.map(r => `<div class="river-row">${r.join("")}</div>`).join("");
  }

  // Opponent hands (backs by default, or face-up real hands when revealHands is enabled)
  if (revealHands && revealHands["对家"] && revealHands["上家"] && revealHands["下家"]) {
    document.getElementById(id("oppBacks") + "2").innerHTML = revealHands["对家"].map(p => tileHtmlForBoard(p, dt, "opp-face-h")).join("");
    document.getElementById(id("oppBacks") + "3").innerHTML = revealHands["上家"].map(p => tileHtmlForBoard(p, dt, "opp-face-v", "left-rot")).join("");
    document.getElementById(id("oppBacks") + "1").innerHTML = revealHands["下家"].map(p => tileHtmlForBoard(p, dt, "opp-face-v")).join("");
  } else {
    document.getElementById(id("oppBacks") + "2").innerHTML = Array(board.opp_hand_counts[2]).fill(`<div class="tile back opp-back-h"></div>`).join("");
    document.getElementById(id("oppBacks") + "3").innerHTML = Array(board.opp_hand_counts[3]).fill(`<div class="tile back opp-back-v"></div>`).join("");
    document.getElementById(id("oppBacks") + "1").innerHTML = Array(board.opp_hand_counts[1]).fill(`<div class="tile back opp-back-v"></div>`).join("");
  }

  const shEl = document.getElementById(id("shantenBadge"));
  if (shanten < 0 && canWin) {
    shEl.innerHTML = `<span class="tenpai-pill" style="background:rgba(34,197,94,0.22);border-color:rgba(74,222,128,0.65);color:#86efac;">可和牌</span>`;
  } else if (shanten < 0) {
    shEl.innerHTML = `<span class="tenpai-pill" style="background:rgba(148,163,184,0.18);border-color:rgba(148,163,184,0.5);color:#cbd5e1;">无役 (和牌形)</span>`;
  } else if (shanten === 0 && waits && waits.length > 0) {
    shEl.innerHTML = `<span class="tenpai-pill">听牌：${waits.map(w => paipuHtml(Z_CN[w] || w)).join(" ")}</span>`;
  } else if (shanten === 0) {
    shEl.innerHTML = `<span class="tenpai-pill">0 向听 (可听牌)</span>`;
  } else {
    shEl.innerHTML = `<span style="color:#9ec4b6;">当前 ${paipuHtml(shanten)} 向听</span>`;
  }
  document.getElementById(id("furitenBadge")).innerHTML = atFuriten ? `<span class="furiten-pill">振听</span>` : "";
}

// The model returns relative action utilities. Only compare actions in the same position.
const MIAI_SCORE_VERSION = "miai-c-2612-policy-1";
const Q_BEST_MAX = 0.40;
const Q_BAD_MIN = 1.00;
const LEGACY_BEST_MAX = 0.10;
const GAP_HELP = "首选动作的训练差为 0，其他动作按模型权重换算。权重不等于和牌率。";
const PRACTICE_HELP = "操作分 = 100 ÷ (1 + 平均训练差)。首选命中率只计首选，妙手率含训练差小于 0.40 的所有选择，非首选权重低于 1% 计为明显分歧。模型权重表示偏好，训练差不等于实际失点。";
const MIAI_MODE_NOTE = "按四麻规则复盘，东风与半庄分别使用对应的局长设置。";

function practiceScore(meanLoss) {
  if (!Number.isFinite(meanLoss)) return null;
  const meanGap = meanLoss * 200;
  return Math.round(1000 / (1 + meanGap / Q_BAD_MIN)) / 10;
}

function formatPracticeScore(value) {
  return Number.isFinite(value) ? value.toFixed(1) : "—";
}

function formatPracticeRate(value) {
  return Number.isFinite(value) ? value.toFixed(1) + "%" : "—";
}

function formatMeanLoss(value) {
  return Number.isFinite(value) ? value.toFixed(5) : "—";
}

function verdictFromQLoss(qLoss, bestMax = Q_BEST_MAX) {
  // Earlier non-Miai C files used an inclusive boundary. Round only for display.
  if (bestMax === LEGACY_BEST_MAX ? qLoss <= bestMax : qLoss < bestMax) return "ok";
  return qLoss >= Q_BAD_MIN ? "bad" : "mid";
}

function candidateGrade(gap, first = false, legacy = false) {
  if (!Number.isFinite(gap) || gap < 0) return { label: "暂无评价", kind: "unknown" };
  const kind = verdictFromQLoss(gap, legacy ? LEGACY_BEST_MAX : Q_BEST_MAX);
  const label = gap === 0 ? (first ? (legacy ? "存档首选" : "AI首选") : "同值首选")
    : kind === "ok" ? "近似首选" : kind === "mid" ? "可改进" : "明显失误";
  return { label, kind };
}

function actionGap(bestQ, q, legacy = false) {
  const gap = Number.isFinite(bestQ) && Number.isFinite(q) ? bestQ - q : NaN;
  if (!Number.isFinite(gap) || gap < 0) return { text: "—", width: 0, tip: "暂无评价" };
  const rounded = gap.toFixed(2);
  // Do not display an exact match or a higher grade boundary after formatting.
  const boundary = [legacy ? LEGACY_BEST_MAX : Q_BEST_MAX, Q_BAD_MIN].find(n => Number(rounded) === n);
  const prefix = gap > 0 && Number(rounded) === 0 ? "< 0.01"
    : boundary && gap !== boundary ? (gap < boundary ? "< " : "> ") + rounded : rounded;
  return {
    text: "差 " + prefix,
    width: legacy ? 100 * Math.max(0, 1 - gap / 2.2) : 100 / (1 + gap),
    tip: legacy ? "与存档首选的评价差，沿用存档评分尺度。"
      : GAP_HELP + " 本手训练差 " + prefix + "。"
  };
}

function candidateRating(bestQ, q, legacy = false) {
  const gap = actionGap(bestQ, q, legacy);
  if (legacy || gap.text === "—") return gap;
  return {
    text: formatPracticeScore(gap.width) + " / 100",
    width: gap.width,
    tip: "单手分 = 100 ÷ (1 + 评价差)，不代表胜率。本手评价" + gap.text + "。" + gap.tip,
  };
}

// Use one denominator for the whole displayed group, including any extra choice.
// The display temperatures follow mahjong_engine.py and the original Mortal-S42.
function candidateWeights(list, legacy = false) {
  if (!Array.isArray(list) || !list.length) return [];
  if(list.every(o=>Number.isFinite(o?.miai_prob)))return list.map(o=>o.miai_prob*100);
  const qs = Array.from(list, item => item?.q);
  if (!qs.every(Number.isFinite)) return qs.map(() => null);
  const best = Math.max(...qs);
  const temperature = legacy ? 0.85 : 0.40;
  const weights = qs.map(q => Math.exp((q - best) / temperature));
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  return weights.map(weight => 100 * weight / total);
}

function deakaPai(pai) {
  return (pai === "5mr" || pai === "5pr" || pai === "5sr") ? pai.slice(0, 2) : pai;
}

function syncRevealHandsBtn(btnId, hasHidden, isShown) {
  const btn = document.getElementById(btnId);
  if (!btn) return;
  if (hasHidden) {
    btn.style.display = "inline-flex";
    btn.className = "fab-reveal" + (isShown ? " active" : "");
    btn.textContent = isShown ? "隐暗牌" : "看暗牌";
  } else {
    btn.style.display = "none";
  }
}

function renderRecentPipsPill(pillId, recent10, buildTitle) {
  const pillEl = document.getElementById(pillId);
  if (!pillEl) return;
  const list = Array.isArray(recent10) ? recent10 : [];
  let pipsHtml = "";
  let okCnt = 0;
  for (let i = 0; i < 10; i++) {
    if (i < list.length) {
      const v = list[i];
      if (v === "ok") okCnt++;
      pipsHtml += `<i class="pz-pip ${v}"></i>`;
    } else {
      pipsHtml += `<i class="pz-pip"></i>`;
    }
  }
  if (typeof buildTitle === "function") {
    pillEl.title = buildTitle(okCnt, list.length);
  }
  pillEl.innerHTML = `<span class="pz-pips">${pipsHtml}</span><span class="pz-sb-chev">▾</span>`;
}

function renderPracticeCardHtml({
  heroTitle, count, unit, score, hitCount, goodCount, badCount, meanLoss,
  rightRowsHtml, showReset = false, note = "", policy=false,
}) {
  const formula="操作分 = 100 ÷ (1 + 平均训练差)。";
  const help=policy?"Miai C 策略权重换算为训练差，各题等权。"+formula:PRACTICE_HELP;
  const rate = value => formatPracticeRate(count && Number.isFinite(value) ? 100 * value / count : null);
  const progress = Number.isFinite(score) ? Math.min(100, Math.max(0, score)) : 0;
  const resetBtn = showReset
    ? `<button class="pz-reset-btn" onclick="resetPuzzleStats()" title="只重置当前算法的何切练习记录">重置</button>`
    : "";
  const kpi = (label, n, color) => `
    <div class="mini-kpi">
      <span class="mini-kpi-lbl">${label}</span>
      <span class="mini-kpi-val"><b style="color:${color};">${rate(n)}</b><small>${n}/${count}</small></span>
    </div>`;
  return `
    <div class="rank-hero-row">
      <div class="rank-hero" title="${help}">
        <div class="rank-hero-top"><span>${heroTitle}</span><span class="rank-score-pill">${count} ${unit}</span></div>
        <div class="rank-hero-mid">
          <div class="rank-title-lg" style="color:#fde68a;">${formatPracticeScore(score)}</div>
          ${resetBtn}
        </div>
        <div class="rank-prog-wrap">
          <div class="rank-prog-bg"><div class="rank-prog-fill" style="width:${progress}%;background:#f5c542;"></div></div>
          <div class="rank-prog-meta"><span>妙手率</span><span>${rate(goodCount)}</span></div>
          <div class="rank-prog-meta" title="由 Miai C 权重换算"><span>平均训练差</span><span>${Number.isFinite(meanLoss)?(meanLoss*200).toFixed(3):"—"}</span></div>
        </div>
      </div>
      <div class="rank-side-col" title="${help}">
        ${kpi("首选命中率", hitCount, "#7dd3fc")}
        ${kpi("明显分歧率", badCount, "#fca5a5")}
      </div>
      <div class="stage-col">${rightRowsHtml}</div>
    </div>
    <div class="rank-note" title="${policy?"":GAP_HELP} ${help}">
      ${formula}<br>
      差为 0 计一致，低于 0.40 为妙手，达到 1.00 为恶手。<br>
      ${note || MIAI_MODE_NOTE}
    </div>`;
}

/* ===== Shared 1180x880 Fixed-Canvas Table Stage Builder & Uniform Scaler ===== */
const TABLE_STAGE_W = 1180;
const TABLE_STAGE_H = 880;

function mountTableStage(wrapId, prefix = "") {
  const wrap = document.getElementById(wrapId);
  if (!wrap) return;
  const id = (name) => prefix ? prefix + name[0].toUpperCase() + name.slice(1) : name;
  const isPz = prefix === "pz";
  const roundInit = isPz ? "加载中..." : "东1局";
  const liveInit = isPz ? "--" : "70";
  const actionCls = isPz ? "pz-action-bar" : "action-bar";
  const bottomCls = isPz ? "bottom-zone pz-bottom" : "bottom-zone";

  wrap.innerHTML = `
    <div class="table-stage">
      <div class="corner-dora" id="${id("doraBox")}" title="宝牌指示牌（共5枚槽位）"></div>
      <div class="corner-back" role="group" aria-label="桌布、牌背和牌面"></div>

      <div class="opp-top-wrap">
        <div class="opp-top-center">
          <div id="${id("oppBacks2")}" class="opp-top-hand"></div>
          <div id="${id("seatInfo2")}"></div>
        </div>
        <div id="${id("melds2")}" class="melds-wrap"></div>
      </div>
      <div class="opp-left-wrap">
        <div class="opp-side-center">
          <div id="${id("seatInfo3")}"></div>
          <div id="${id("oppBacks3")}" class="opp-side-hand"></div>
        </div>
        <div id="${id("melds3")}" class="side-melds"></div>
      </div>
      <div class="opp-right-wrap">
        <div id="${id("melds1")}" class="side-melds"></div>
        <div class="opp-side-center">
          <div id="${id("oppBacks1")}" class="opp-side-hand"></div>
          <div id="${id("seatInfo1")}"></div>
        </div>
      </div>

      <div class="arena">
        <div class="square-core">
          <div class="center-box">
            <div class="center-info">
              <div class="round-title" id="${id("roundTitle")}">${roundInit}</div>
              <div class="round-meta">余 <b id="${id("liveLeft")}">${liveInit}</b> 枚</div>
              <div class="sticks-row">
                <span title="立直供托棒"><i class="stick-1000"></i><b id="${id("kyotaku")}">0</b></span>
                <span title="本场棒"><i class="stick-100"></i><b id="${id("honbaVal")}">0</b></span>
              </div>
            </div>
            <div class="seat-edge bottom" id="${id("seatEdge0")}"></div>
            <div class="seat-edge right" id="${id("seatEdge1")}"></div>
            <div class="seat-edge top" id="${id("seatEdge2")}"></div>
            <div class="seat-edge left" id="${id("seatEdge3")}"></div>
            <div class="riichi-bar on-bottom" id="${id("riichiBar0")}"></div>
            <div class="riichi-bar on-right" id="${id("riichiBar1")}"></div>
            <div class="riichi-bar on-top" id="${id("riichiBar2")}"></div>
            <div class="riichi-bar on-left" id="${id("riichiBar3")}"></div>
          </div>
          <div class="river-box river-bottom" id="${id("river0")}"></div>
          <div class="river-box river-right" id="${id("river1")}"></div>
          <div class="river-box river-top" id="${id("river2")}"></div>
          <div class="river-box river-left" id="${id("river3")}"></div>
        </div>
      </div>

      <div class="${bottomCls}">
        <div class="${actionCls}" id="${id("actionBar")}"></div>
        <div class="hand-wrap">
          <div class="hand-tiles" id="${id("humanHand")}"></div>
          <div id="${id("melds0")}" class="melds-wrap"></div>
        </div>
        <div class="status-strip">
          <div id="${id("seatInfo0")}"></div>
          <div id="${id("shantenBadge")}"></div>
          <div id="${id("furitenBadge")}"></div>
        </div>
      </div>
    </div>`;
}

function rescaleTableStage(wrap) {
  if (!wrap) return;
  const stage = wrap.querySelector(".table-stage");
  if (!stage) return;
  const rect = wrap.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  const scale = Math.min(rect.width / TABLE_STAGE_W, rect.height / TABLE_STAGE_H);
  // Expand stage along the non-limiting axis so outer hands & corner widgets always hug the felt edges
  stage.style.width = `${Math.max(TABLE_STAGE_W, rect.width / scale).toFixed(1)}px`;
  stage.style.height = `${Math.max(TABLE_STAGE_H, rect.height / scale).toFixed(1)}px`;
  stage.style.transform = `scale(${scale.toFixed(4)})`;
}

function rescaleAllTableStages() {
  document.querySelectorAll(".table-wrap").forEach(rescaleTableStage);
}

let _tableStageRO = null;
function initTableStageScaler() {
  if (_tableStageRO) _tableStageRO.disconnect();
  if (typeof ResizeObserver !== "undefined") {
    _tableStageRO = new ResizeObserver((entries) => {
      for (const entry of entries) {
        rescaleTableStage(entry.target);
      }
    });
    document.querySelectorAll(".table-wrap").forEach(w => _tableStageRO.observe(w));
  }
  window.addEventListener("resize", rescaleAllTableStages);
  rescaleAllTableStages();
}
