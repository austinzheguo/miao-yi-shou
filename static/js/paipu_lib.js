/* ===== Unified Right-Dock Paipu Manager ===== */
let paipuLibFilter = "majsoul";
const librarySections = {majsoul:"雀魂",play:"本地 AI 对战",tenhou:"天凤",other:"其他"};
const libraryViews = new Map();
const libraryPageSize = 25;
let libraryPage = 0;
function replaySection(e){
  if(e.section && (Object.hasOwn(librarySections,e.section)||e.section==="puzzle"))return e.section;
  if(e.category!=="majsoul")return e.category==="play"?"play":"puzzle";
  if(_isDojoReviewEntry(e)||/^(dojo_|dojo-)/.test(e.ms_uuid)||["play","local"].includes(e.source))return "play";
  if(_isTenhouEntry(e)||/^tenhou-/.test(e.ms_uuid))return "tenhou";
  return ["majsoul","mjsoul","雀魂"].includes(e.source)||!e.source?"majsoul":"other";
}
function sectionRows(){return paipuLibEntries.filter(e=>replaySection(e)===paipuLibFilter);}
function libraryGoto(page){
  libraryPage=page;
  paipuLibExpandedId=null;
  paipuLibGrade="low";
  renderPaipuLibrary();
  document.getElementById("paipuLibList").scrollTop=0;
  document.getElementById("paipuSideBody").scrollTop=0;
}
function historicalGrades(seat,disabled){
  const rows=Array.isArray(seat.bads)?seat.bads:null;
  const n=Number.isInteger(seat.bad_count)&&seat.bad_count>=0?seat.bad_count:rows?.length;
  const counted=rows?.length||n;
  const text="历史恶手（明显分歧） "+(counted??"未存");
  if(!Number.isInteger(seat.seat)||!counted)return '<span class="pl-grade-na">'+text+'</span>';
  return `<div class="pl-grades"><button class="pl-grade pl-low" data-action="grade-list" data-filter="low" data-seat="${seat.seat}" ${disabled}>${text}<i aria-hidden="true">›</i></button></div>`;
}
let paipuLibEntries = [];
let paipuLibExpandedId = null;
let paipuLibSeatByEntry = Object.create(null);
let paipuLibGrade = "low";
let paipuPendingRefreshOnFocus = false;
const MIAI_REVIEW_MODEL = "Miai C 2612";
const paipuRescoring = new Set();

function liveMiaiScores(entry) {
  return entry?.source==="dojo" && entry.model_tag==="Miai C 2612" && entry.score_version==="miai-c-2612-policy-1";
}

function currentReplayScores(entry) {
  if(liveMiaiScores(entry))return true;
  return entry?.ledger_version === "ledger-v3" && entry?.model_tag === MIAI_REVIEW_MODEL && entry.score_version === MIAI_SCORE_VERSION;
}

function currentReplayLedger(entry) {
  if (!currentReplayScores(entry) || entry.ledger_version!=="ledger-v3" ||
      !entry.ruleset || !Array.isArray(entry.seats)) return false;
  const seat=entry.seats.find(s=>s?.seat===entry.pov_seat);
  return typeof StudyPlan==="undefined" ? !!seat?.by_topic : StudyPlan.hasLedger(seat);
}

function replayScoreLabel(entry) {
  const score = formatPracticeScore(entry.overall_play);
  return currentReplayScores(entry) ? score : "旧算法 " + score;
}

// Old library entries contain each seat's luck score without its label.
function replayLuckLabel(seat) {
  const n = seat?.overall_luck;
  if (!Number.isFinite(n)) return "—";
  return String(n);
}

// The two grades stay separate, including in archived play. No rounded-rate subtraction.
function libraryGrades(seat,lead,disabled="",expanded=false) {
  const slot=Number(seat.seat);
  const chip=(kind,n,text)=>{
    if(!Number.isInteger(n)||n<0)return "";
    const what=kind==="low"?"非首选且权重低于 1%":"非首选、权重至少 1%，训练差达到 0.40";
    const label=`${text} ${paipuHtml(n)}`;
    const action=lead?"lead":"grade-list";
    const ref=lead?` data-ref="${paipuHtml(lead.ref)}" aria-haspopup="dialog"`:"";
    const pressed=expanded&&!lead?` aria-pressed="${paipuLibGrade===kind}"`:"";
    return `<button type="button" class="pl-grade pl-${kind}" data-action="${action}" data-seat="${slot}" data-filter="${kind}"${ref}${pressed} ${n?disabled:"disabled"} title="${what}${n?" · 点击查看对应巡目、何切和讲解":""}">${label}${n?'<i aria-hidden="true">›</i>':""}</button>`;
  };
  const low=lead?.bad??seat.bad_count,mid=lead?.mid??seat.improvements?.length;
  const prior=mid==null?'<small class="pl-grade-na" title="旧存档没有逐巡保存这些动作，无法还原对应巡目。">可改进 · 未存</small>':"";
  return `<div class="pl-grades"><small>当前恶手</small>${chip("low",low,"明显分歧")||'<small>明显分歧 · 未存</small>'}${chip("mid",mid,"可改进")}${prior}</div>`;
}

function renderScorePair(seat, current, lead, disabled="",expanded=false) {
  // The turn counts supplement the archived seat scores. A hit rate is not a play score.
  const stats = current && lead ? `<div class="pl-turn-counts">
    <span title="命中首选的手数 / 已核对的决策数">首选 ${paipuHtml(lead.hit)}/${paipuHtml(lead.count)}</span>
    ${lead.waiting ? `<span class="pl-pending">待核 ${paipuHtml(lead.waiting)} 手</span>` : ""}
  </div>` : "";
  return `<div class="pl-score-pair">
    <span title="${current ? PRACTICE_HELP : "沿用旧版存档评分"}">操作分 <b>${formatPracticeScore(seat.overall_play)}</b>${current ? "" : "（旧算法）"}</span>
    <span class="ws-luck" title="${replayLuckLabel(seat)}　按配牌、摸牌及和牌等情况估算，独立于操作分">运气分 <b>${replayLuckLabel(seat)}</b></span>
    ${stats}${current&&Number.isInteger(seat.seat)?libraryGrades(seat,lead,disabled,expanded):historicalGrades(seat,disabled)}
  </div>`;
}

function categoryReport(groups) {
  if (!groups) return "";
  const labels = {dahai:"切牌",reach:"立直",call:"吃碰杠",pass:"跳过",kan:"暗杠/加杠",hora:"和牌",kyushu:"九种九牌"};
  const rows = Object.entries(labels).flatMap(([kind,label])=>{
    const row=groups[kind];
    if(!Number.isInteger(row?.decisions) || row.decisions<1) return [];
    return ['<tr><th>'+label+'</th><td>'+row.decisions+'</td><td>'+formatPracticeScore(row.overall_play)+
      '</td><td>'+formatPracticeRate(row.good_rate)+'</td><td>'+formatPracticeRate(row.mistake_rate)+'</td></tr>'];
  });
  if (!rows.length) return "";
  return '<details class="rk-panel pl-categories"><summary>分项成绩 · '+rows.length+' 类决策</summary>'+
    '<table><thead><tr><th>动作</th><th>手数</th><th>操作分</th><th>妙手</th><th>明显分歧</th></tr></thead><tbody>'+
    rows.join("")+'</tbody></table><small>按实际动作分类。立直与宣言切牌合计一手，能鸣而不鸣计入跳过。样本少时优先看具体错题。总分由全部有效决策的平均训练差换算。</small></details>';
}

function renderSeatStats(seat, current, regrade="", live=false, lead=null,disabled="") {
  const pair = renderScorePair(seat, current, lead,disabled,true);
  if (!current) return pair;
  const count = Number.isInteger(seat.decisions) ? seat.decisions : 0;
  if(live)return `<div class="tm-strip"><b>全局复盘</b><span>${count} 手 · 明显分歧 ${seat.bad_count??0} 手</span></div>
    ${pair}${categoryReport(seat.by_kind)}<div class="pl-bad-row" style="display:block;line-height:1.7">
    首选命中率 ${formatPracticeRate(seat.match_rate)} · 接近首选率（含首选） ${formatPracticeRate(seat.good_rate)} · 明显分歧率 ${formatPracticeRate(seat.mistake_rate)}
    <details><summary>评分说明</summary>${PlayReview.help}</details></div>`;
  return `${pair}${categoryReport(seat.by_kind)}<div class="pl-bad-row" style="display:block;line-height:1.7;" title="${PRACTICE_HELP} ${GAP_HELP}">
    ${count} 手有效决策 · 待核 ${seat.pending_count??0} 手（不计分） · 平均训练差 ${Number.isFinite(seat.mean_loss)?(seat.mean_loss*200).toFixed(3):"—"}<br>
    首选命中率 ${formatPracticeRate(seat.match_rate)} · 接近首选率（含首选） ${formatPracticeRate(seat.good_rate)} · 明显分歧率 ${formatPracticeRate(seat.mistake_rate)}
    <details style="color:#9ec4b6;">
      <summary style="cursor:pointer;">评分说明</summary>
      ${GAP_HELP} ${PRACTICE_HELP} 运气分由系统按配牌、摸牌及和牌等情况估算，不计入操作分。${MIAI_MODE_NOTE}
      ${regrade}
    </details>
  </div>`;
}

function paipuHtml(value) {
  const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "").replace(/[&<>"']/g, ch => entities[ch]);
}

window.addEventListener("focus", () => {
  if (paipuPendingRefreshOnFocus) {
    paipuPendingRefreshOnFocus = false;
    refreshPaipuLibrary();
  }
});

function replayStatus(text, failed = false) {
  const el = document.getElementById("plImportStatus");
  el.hidden = !text;
  el.textContent = text;
  el.classList.toggle("failure", failed);
}

function setReplayBusy(busy) {
  document.getElementById("plUrlInput").disabled = busy;
  const btn = document.getElementById("plUrlBtn");
  btn.disabled = busy;
  btn.textContent = busy ? "处理中…" : "复盘";
}

async function replayRequest(path, options) {
  const res = await fetch(path, { method: "POST", ...options });
  const out = await res.json().catch(() => ({}));
  if (res.status === 409 && out.detail?.code === "choose_seat" && !/[?&]seat=/.test(path)) {
    const answer = prompt(out.detail.message + "\n" +
      out.detail.players.map((p,i) => i + " · " + String(p).slice(0,32)).join("\n") + "\n输入 0 至 3，取消则保留现有牌谱。");
    if (answer === null) throw new Error("已取消，原牌谱未变更。");
    if (!/^[0-3]$/.test(answer.trim())) throw new Error("座位无效，请重新导入并选择 0 至 3。");
    return replayRequest(path + (path.includes("?") ? "&" : "?") + "seat=" + answer.trim(), options);
  }
  if (!res.ok || !out.ok) throw new Error(typeof out.detail === "string"
    ? out.detail : "导入失败，请检查链接或文件格式。");
  return out;
}

async function openImportedReplay(data) {
  const entry = data.entry;
  if (!entry?.id) throw new Error("没有生成牌谱记录，请检查本地目录。");
  if(typeof ReviewDesk!=="undefined") ReviewDesk.close();
  setPaipuLibFilter(replaySection(entry));
  paipuLibExpandedId = entry.id;
  const selected = data.view_seat ?? entry.pov_seat;
  paipuLibSeatByEntry[entry.id] = selected;

  // Publish the verified entry first. Study schedules and the rest of the
  // archive can refresh without blocking use of the new recommendations.
  if(entry.lead || !data.cached){
    paipuLibEntries=[entry,...paipuLibEntries.filter(e=>e.id!==entry.id)].sort(newestGameFirst);
    renderPaipuLibrary();
    void refreshPaipuLibrary();
  }else{
    await refreshPaipuLibrary();
  }
  const label = data.cached ? "已打开本地记录" : "复盘完成";
  const pov = Array.isArray(entry.seats) && entry.seats.find(s => s?.seat === selected);
  replayStatus(label + " · 席" + selected + " · 操作分 " + replayScoreLabel({...entry,overall_play:pov?.overall_play}) + (document.body?.dataset?.detail==="pro" ? " · 运气分 " + replayLuckLabel(pov) : "")
    + " · 明显分歧 " + (pov?.bad_count ?? "—"));
  const row = Array.from(document.querySelectorAll("#paipuLibList [data-entry-id]"))
    .find(el => el.dataset.entryId === entry.id);
  if (row) {
    const container = document.getElementById("paipuSideBody");
    const list = document.getElementById("paipuLibList");
    container.scrollTop = row === list.firstElementChild ? 0 :
      Math.max(0, row.getBoundingClientRect().top - container.getBoundingClientRect().top + container.scrollTop - 6);
  }
}

async function associateReport(entryId) {
  const input = document.getElementById("plUrlInput");
  if (input.disabled) return;
  const link = input.value.trim();
  if (!/paipu=/i.test(link)) {
    input.focus();
    replayStatus("请在上方粘贴同一局的雀魂链接，然后点报告内的「关联链接」。只修改本地索引。");
    return;
  }
  setReplayBusy(true);
  try {
    const result = await replayRequest("/api/paipu/associate_report", {
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entry_id: entryId, url: link }),
    });
    input.value = "";
    await openImportedReplay(result);
    replayStatus("已关联本机存档。再次粘贴同一雀魂链接即可直接打开。");
  } catch (e) {
    replayStatus(e.message || "未能关联链接", true);
  } finally {
    setReplayBusy(false);
  }
}

function chooseOriginal(entryId) {
  const input=document.createElement("input");
  input.type="file";
  input.accept=".json,.gz";
  input.onchange=()=>{
    const file=input.files[0];
    if(file && confirm("将用这份原生牌谱重新评分，核对对局号、座位、局序、开局点数与各局牌山后替换当前转换谱。若核对失败，保留现有记录。继续吗？")){
      importReportFile(file,entryId);
    }
  };
  input.click();
}

async function importReportFile(file, upgradeId="") {
  if (document.getElementById("plUrlBtn").disabled) return;
  onMainModeChange("paipu");
  setReplayBusy(true);
  replayStatus("正在本机读取牌谱并复盘…");
  try {
    const data = await replayRequest("/api/paipu/import_report"+(upgradeId?"?upgrade_id="+encodeURIComponent(upgradeId):""), {
      headers: { "Content-Type": "application/octet-stream" }, body: file,
    });
    await openImportedReplay(data);
  } catch (e) {
    replayStatus(e.message || "本地文件导入失败", true);
  } finally {
    setReplayBusy(false);
  }
}

async function importPaipuFromUrl() {
  const input = document.getElementById("plUrlInput");
  if (input.disabled) return;
  const raw = input.value.trim();
  if (!raw) {
    replayStatus("请粘贴雀魂分享文字、天凤牌谱或 mjai 检讨报告链接。", true);
    return;
  }
  const report = /mjai\.ekyu\.moe\//i.test(raw);
  const majsoul = !report && /maj-soul|mahjongsoul|雀魂牌[谱譜]|paipu=/i.test(raw);
  const provider = report ? "report" : "local";
  setReplayBusy(true);
  replayStatus(report ? "正在下载检讨报告并复盘…"
    : majsoul ? "正在检查本地记录…" : "正在获取天凤牌谱并复盘…");
  try {
    const data = await replayRequest("/api/paipu/import_url", {
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: raw, provider }),
    });
    if (data.needs_provider) {
      paipuPendingRefreshOnFocus = true;
      const a = document.createElement("a");
      a.href = data.web_url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = "打开雀魂回放";
      replayStatus("载入后由脚本归档。如未自动打开，请点击 ");
      document.getElementById("plImportStatus").append(a);
      a.click();
      return;
    }
    input.value = "";
    await openImportedReplay(data);
  } catch (e) {
    replayStatus(e instanceof TypeError ? "无法连接本机服务，请检查启动窗口。" : e.message, true);
  } finally {
    setReplayBusy(false);
  }
}

// Older running servers can still return insertion order after the UI updates.
function librarySeconds(value) {
  if (typeof value === "string" && /^\d{10}(?:\d{3})?$/.test(value)) value = Number(value);
  if (!Number.isSafeInteger(value)) return 0;
  if (value >= 1e12) value = Math.floor(value / 1000);
  return value >= 1483228800 && value < 4102444800 ? value : 0;
}

function libraryStart(entry) {
  const native = librarySeconds(entry.start_time);
  if (native) return native;
  const link = entry.linked_start;
  if (entry.converted && entry.ms_uuid && link?.uuid === entry.ms_uuid) {
    return librarySeconds(link.start_time);
  }
  return 0;
}

function libraryTime(entry) {
  const snapshot = entry.category === "puzzle" || entry.category === "play" || entry.source === "dojo";
  return libraryStart(entry) || (snapshot ? librarySeconds(entry.created_at) : 0);
}

function newestGameFirst(a, b) {
  return libraryTime(b) - libraryTime(a) || librarySeconds(b.created_at) - librarySeconds(a.created_at);
}

function libraryClock(sec) {
  if (!sec) return "";
  return new Date((sec + 8 * 3600) * 1000).toISOString().slice(0, 16).replace("T", " ");
}

let libraryGeneration = 0;
async function refreshPaipuLibrary() {
  const seq=++libraryGeneration;
  const version=typeof ReviewDesk==="undefined"?null:ReviewDesk.current();
  try {
    const res = await fetch("/api/paipu/list?category=all"+(version===null?"":"&study=true"));
    const d = await res.json().catch(()=>null);
    if(seq!==libraryGeneration)return;
    if(!res.ok || !Array.isArray(d?.entries)) {
      throw new Error(typeof d?.detail==="string" ? d.detail : "牌谱库读取失败，请检查本机服务后重试。");
    }
    if(version!==null)ReviewDesk.sync(d,version);
    paipuLibEntries = d.entries.filter(e=>e?.id && e.category!=="puzzle").sort(newestGameFirst);
    if(typeof SequenceReview !== "undefined")SequenceReview.sync(d.sequence_featured);
    renderPaipuLibrary();
  } catch (e) {
    if(seq!==libraryGeneration)return;
    // Keep the last good library visible. Never start a session with stale progress.
    const msg=e instanceof TypeError ? "未能连接本机服务，请检查启动窗口后重试。" : e.message;
    if(version!==null){
      ReviewDesk.sync({study_error:msg},version);
      ReviewDesk.refresh();
    }
    if(typeof showToast==="function")showToast(msg);
    console.error("refreshPaipuLibrary failed:", e);
  }
}

async function rescorePaipuEntry(entryId) {
  const current = paipuLibEntries.find(e => e.id === entryId);
  if (current?.category !== "majsoul" || paipuRescoring.size ||
      (typeof ReplayTools!=="undefined" && ReplayTools.busy(current))) return;
  if (gState?.live_eval && !gState.live_eval.primary && gState.live_eval.score_version !== MIAI_SCORE_VERSION) {
    showToast("请在对局结束后重启喵之一手，再使用新算法重评");
    return;
  }
  paipuRescoring.add(entryId);
  renderPaipuLibrary();
  try {
    const data = await replayRequest("/api/paipu/rescore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entry_id: entryId }),
    });
    if (!data.entry) {
      throw new Error(typeof data.detail === "string" ? data.detail : "请稍后重试");
    }
    // Keep the updated scores visible even if the follow-up refresh goes offline.
    paipuLibEntries = paipuLibEntries.map(e => e.id === entryId ? data.entry : e).sort(newestGameFirst);
    paipuLibSeatByEntry[entryId]=data.entry.pov_seat;
    const elapsed=Number.isFinite(data.review_ms)?" · 本机用时 "+(data.review_ms/1000).toFixed(1)+" 秒":"";
    showToast("已更新四家评分和错题"+elapsed);
    void refreshPaipuLibrary();
  } catch (err) {
    showToast("重新评分失败，" + (err instanceof TypeError ? "请检查本地服务是否已启动" : err.message));
  } finally {
    paipuRescoring.delete(entryId);
    renderPaipuLibrary();
  }
}

// Keep imported strings in HTML data/text only, never inside JavaScript handlers.
function handlePaipuClick(event) {
  const btn = event.target.closest("button[data-action]");
  if (!btn || btn.disabled) return;
  const entryId = btn.closest("[data-entry-id]").dataset.entryId;
  const { action, seat, index } = btn.dataset;
  switch (action) {
    case "grade-list":{
      paipuLibGrade=btn.dataset.filter==="mid"?"mid":"low";
      paipuLibExpandedId=entryId;
      setPaipuSeat(entryId,Number(seat));
      const el=Array.from(document.querySelectorAll("#paipuLibList [data-entry-id]")).find(x=>x.dataset.entryId===entryId);
      el?.querySelector(".pl-grade-head")?.scrollIntoView({block:"start"});
      return;
    }
    case "grade-puzzle":
      return openSavedMajsoulEntry(entryId,btn.dataset.filter==="mid"?"improvements":"mistakes",Number(seat),Number(index));
    case "grade-explain":
      return explainSavedTurn(entryId,Number(seat),Number(index),btn.dataset.filter,btn);
    case "miai-mistakes": return openSavedMajsoulEntry(entryId, "miai_mistakes", Number(seat));
    case "lead": return MiaiReview.open(false,btn.dataset.ref,btn.dataset.filter||"low");
    case "match-replay": return MatchRoom.replay(entryId);
    case "sequence": return SequenceReview.open(entryId, Number(seat));
    case "south": return SouthTraining.open(entryId, Number(seat));
    case "expand": return togglePaipuExpand(entryId);
    case "seat": paipuLibGrade="low"; return setPaipuSeat(entryId, Number(seat));
    case "rescore": return rescorePaipuEntry(entryId);
    case "associate": return associateReport(entryId);
    case "upgrade": return chooseOriginal(entryId);
    case "delete": return ReplayFiles.remove(entryId);
    case "full":
    case "share": return ReplayFiles.download(entryId, Number(seat), action);
    case "mistakes":
    case "play":
    case "puzzle":
      if (seat === undefined) return openSavedDojoEntry(entryId, action);
      return openSavedMajsoulEntry(entryId, action, Number(seat), index === undefined ? null : Number(index));
  }
}

let paipuCleanMode = false;

function setPaipuCleanMode(flag) {
  const next = !!flag;
  if (paipuCleanMode === next) return;
  paipuCleanMode = next;
  renderPaipuLibrary();
}

function togglePaipuCleanMode() {
  paipuCleanMode = !paipuCleanMode;
  renderPaipuLibrary();
}

function setPaipuLibFilter(cat) {
  if(!Object.hasOwn(librarySections,cat))cat="majsoul";
  const list=document.getElementById("paipuLibList");
  const side=document.getElementById("paipuSideBody");
  if(cat!==paipuLibFilter){
    libraryViews.set(paipuLibFilter,{page:libraryPage,id:paipuLibExpandedId,grade:paipuLibGrade,
      top:list?.scrollTop||0,outer:side?.scrollTop||0});
    const saved=libraryViews.get(cat);
    paipuLibFilter=cat;
    libraryPage=saved?.page||0;
    paipuLibExpandedId=saved?.id||null;
    paipuLibGrade=saved?.grade||"low";
    paipuCleanMode=false;
    renderPaipuLibrary();
    if(list)list.scrollTop=saved?.top||0;
    if(side)side.scrollTop=saved?.outer||0;
  }else renderPaipuLibrary();
}

function togglePaipuExpand(entryId) {
  paipuLibGrade="low";
  paipuLibExpandedId = (paipuLibExpandedId === entryId) ? null : entryId;
  renderPaipuLibrary();
}

function setPaipuSeat(entryId, seat) {
  paipuLibSeatByEntry[entryId] = seat;
  renderPaipuLibrary();
}

let savingSnapshot=false;
async function saveCurrentToLibrary() {
  if (savingSnapshot) return;
  const built = (typeof buildCurrentExportPayload === "function") ? buildCurrentExportPayload() : null;
  if (!built || !built.payload) {
    showToast("当前局面尚未就绪，稍后再存局");
    return;
  }
  const cat = activeTab === "puzzle" ? "puzzle" : "play";
  try {
    savingSnapshot=true;
    const res = await fetch("/api/paipu/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ category: cat, payload: built.payload }),
    });
    if (!res.ok) throw new Error(await res.text());
    const d = await res.json();
    showToast(`已存局：${d.entry.title}`);
    await refreshPaipuLibrary();
  } catch (e) {
    console.error(e);
    showToast("存局失败：" + (e.message || e));
  } finally { savingSnapshot=false; }
}

async function openSavedDojoEntry(entryId, targetTab) {
  const ticket = beginSavedPuzzleOpen();
  let opening = false;
  try {
    const res = await fetch(`/api/paipu/file/${encodeURIComponent(entryId)}`);
    if (!res.ok) throw new Error(await res.text());
    const { payload } = await res.json();
    if (!savedPuzzleOpenCurrent(ticket)) return;
    // From here the import owns its generation and any conversion errors.
    opening = true;
    const tgt = targetTab === "play" ? "play" : "puzzle";
    switchTab(tgt, false);
    await applyImportedJson(payload, tgt);
  } catch (e) {
    if (!opening && !savedPuzzleOpenCurrent(ticket)) return;
    console.error(e);
    showToast("打开牌谱失败：" + (e.message || e));
  }
}

async function explainSavedTurn(entryId,seat,item,grade,button){
  button.disabled=true;
  const post=async (route,payload)=>{
    const r=await fetch("/api/"+route,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
    const v=await r.json();
    if(!r.ok)throw Error(typeof v.detail==="string"?v.detail:"请刷新牌谱后再试。");
    return v;
  };
  try{
    const job=await post("paipu/open_majsoul",{entry_id:entryId,pov_seat:seat,item_index:item,
      mode:grade==="mid"?"improvements":"puzzle"});
    if(!button.isConnected)return;
    const p=await post("majsoul_load_turn",{job_id:job.job_id,item_index:0,num_choices:0,explain_only:true});
    if(button.isConnected&&button.getClientRects().length>0)ReviewLens.fromArchive(p,job.items[0],job.historical);
  }catch(e){showToast("未能加载讲解，"+e.message);}
  finally{button.disabled=false;}
}

async function openSavedMajsoulEntry(entryId, mode, povSeat = null, itemIndex = null, origin = null) {
  const ticket = beginSavedPuzzleOpen();
  try {
    const res = await fetch("/api/paipu/open_majsoul", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        entry_id: entryId,
        mode,
        pov_seat: povSeat,
        item_index: itemIndex,
        wall_mode: "original",
      }),
    });
    const job = await res.json();
    if (!res.ok) throw new Error(typeof job.detail==="string"?job.detail:"未能读取该巡，请刷新。");
    if (!savedPuzzleOpenCurrent(ticket)) return;
    if (mode === "play") {
      const saved=paipuLibEntries.find(e=>e.id===entryId);
      const bad=Array.isArray(saved?.seats) && saved.seats.find(s=>s?.seat===job.pov_seat)?.bads?.[itemIndex??0];
      await loadMajsoulPlayTurn(job.job_id, 0, "original",bad?.study_key);
      return;
    }
    if(job.live_miai||job.miai_mistakes||job.review_grade)job.returnToLibrary=entryId;
    let start=0;
    if(origin){
      if(!origin.button.closest("dialog[open]")||!origin.button.isConnected)return;
      const pos=origin.back;
      start=job.items.findIndex(it=>it.round_idx===pos.hand&&it.ev_idx===pos.event&&
        it.actual===pos.actual&&it.best===pos.best);
      if(start<0)throw Error("无法核对原巡，请重新载入这场牌谱。");
      job.returnToReview=pos;
      origin.button.closest("dialog").close();
    }
    await startMajsoulMistakeJob(job,start);
  } catch (e) {
    if (!savedPuzzleOpenCurrent(ticket)) return;
    console.error(e);
    if(origin)throw e;
    showToast("打开雀魂牌谱失败：" + (e.message || e));
  }
}

function _isTenhouEntry(e) {
  return e.category === "majsoul" && (e.source === "tenhou" || String(e.room || "").startsWith("天凤"));
}

function _isDojoReviewEntry(e) {
  return e.category === "majsoul" && (e.source === "dojo" || /^(?:道场|喵之一手)/.test(String(e.room || "")));
}

function _shortDate(timeStr) {
  const s = String(timeStr || "").trim();
  const m = s.match(/(\d{2}-\d{2})/);
  return m ? m[1] : s;
}

function _shortKyokuTitle(title) {
  return String(title || "")
    .replace(/局/g, "")
    .replace(/\s*[·•]\s*第/g, " ")
    .replace(/第(\d+巡)/g, "$1")
    .trim();
}

function renderPaipuLibrary() {
  const listEl = document.getElementById("paipuLibList");
  if (!listEl) return;
  listEl.onclick = handlePaipuClick;
  if(typeof ReviewDesk!=="undefined")ReviewDesk.refresh();

  const cleanBtn = document.getElementById("plCleanBtn");
  if (cleanBtn) {
    cleanBtn.className = "fab-clean" + (paipuCleanMode ? " active" : "");
    cleanBtn.textContent = paipuCleanMode ? "完成" : "清理";
    cleanBtn.title = paipuCleanMode ? "退出清理模式" : "进入清理模式删除不需要的牌谱";
  }

  const rows=sectionRows();
  const selected=rows.findIndex(e=>e.id===paipuLibExpandedId);
  const pages=Math.ceil(rows.length/libraryPageSize);
  libraryPage=selected>=0?Math.floor(selected/libraryPageSize):Math.max(0,Math.min(pages-1,libraryPage));
  const shown=rows.slice(libraryPage*libraryPageSize,(libraryPage+1)*libraryPageSize);
  const panel=document.getElementById("paipuSideBody");
  if(panel?.dataset)panel.dataset.section=paipuLibFilter;
  const nav=document.getElementById("plSections");
  if(nav){
    nav.innerHTML=Object.entries(librarySections).map(([k,label])=>{
      const n=paipuLibEntries.filter(e=>replaySection(e)===k).length;
      if(!n&&k==="other"&&k!==paipuLibFilter)return "";
      return `<button type="button" data-section="${k}" aria-pressed="${k===paipuLibFilter}">${label} <span>${n}</span></button>`;
    }).join("");
    nav.onclick=event=>{
      const target=event.target.closest("button[data-section]");
      if(target)setPaipuLibFilter(target.dataset.section);
    };
  }
  const pager=document.getElementById("plPages");
  if(pager){
    pager.hidden=pages<2;
    pager.innerHTML=`<button ${libraryPage?"":"disabled"} onclick="libraryGoto(${libraryPage-1})">上一页</button>
      <span>${libraryPage+1} / ${pages} 页</span>
      <button ${libraryPage+1<pages?"":"disabled"} onclick="libraryGoto(${libraryPage+1})">下一页</button>`;
  }
  if(paipuLibFilter==="majsoul"&&typeof AccountSync!=="undefined")AccountSync.library();
  if(typeof ReplayTools!=="undefined")ReplayTools.render();
  if (!shown.length) {
    const msg={majsoul:document.documentElement?.dataset?.phone?"请在电脑端登录雀魂同步或导入牌谱。":"在上方选择房间和范围，登录同步或直接导入牌谱。",play:"在实战模拟中完成一场对局，或保存进度。",tenhou:"导入天凤牌谱文件或链接。",other:"可导入原始牌谱。"};
    listEl.innerHTML=`<div class="pl-empty">还没有${librarySections[paipuLibFilter]}牌谱。<br>${msg[paipuLibFilter]}</div>`;
    return;
  }

  listEl.innerHTML = shown.map(e => {
    const dtStr = paipuHtml(_shortDate(e.time_str));
    const queued = typeof ReplayTools!=="undefined" && ReplayTools.busy(e);
    const busy = paipuRescoring.has(e.id) || queued;
    const disabled = busy ? "disabled" : "";
    const delBtn = paipuCleanMode
      ? `<button class="pl-del-x" data-action="delete" title="删除该牌谱" ${disabled}>×</button>`
      : "";

    if (e.category === "majsoul") {
      const current = currentReplayScores(e);
      const live = liveMiaiScores(e);
      const isOpen = paipuLibExpandedId === e.id;
      const seats = Array.isArray(e.seats) ? e.seats.filter(s=>Number.isInteger(s?.seat)) : [];
      // The list always represents the saved point of view. Seat switches
      // affect the expanded score and mistake list together.
      const pov = seats.find(s => s.seat === e.pov_seat) || e;
      const activeSeat = isOpen ? (paipuLibSeatByEntry[e.id] ?? e.pov_seat) : e.pov_seat;
      const sObj = seats.find(s => s.seat === activeSeat) || seats[0] || { seat:e.pov_seat, bad_count:e.bad_count };
      const started = libraryClock(libraryStart(e));
      const dateLabel = started ? started.slice(5) : _isDojoReviewEntry(e) && e.time_str ? "存档 " + e.time_str : "开局时间未知";
      const times = "开局 " + (started ? started + "（UTC+8）" : "时间未知") + " · 入库 " + (e.time_str || "—") + "（本机）";
      const sequence = e.source==="majsoul" && e.ruleset==="mjsoul" && currentReplayLedger(e) && Number.isInteger(sObj.seat)
        ? `<button type="button" class="pl-mini-btn sq-launch" data-action="sequence" data-seat="${sObj.seat}" ${disabled} aria-haspopup="dialog" title="按所选视角逐局盲练，不显示后续选择和结算">连续复盘</button>` : "";
      const lead=current&&sObj.seat===e.pov_seat?e.lead:null;
      const leadBtn=(mode,text)=>`<button type="button" class="pl-mini-btn gold" data-action="lead" data-ref="${paipuHtml(lead.ref)}" data-filter="${mode}" ${disabled}>${text}</button>`;
      const mid=!!(isOpen&&!lead&&paipuLibGrade==="mid"&&sObj.improvements?.length);
      const bads = mid?sObj.improvements:Array.isArray(sObj.bads) ? sObj.bads : [];
      const filter=mid?"mid":"low";
      const restorable=b=>b && Number.isInteger(b.round_idx) && Number.isInteger(b.ev_idx) && b.ev_idx>0;
      const canTrain=bads.length>0 && bads.every(restorable);
      let badsHtml = "";
      if (isOpen) {
        const updated = currentReplayLedger(e);
        const button = `<button class="pl-mini-btn green" data-action="rescore" ${disabled}
          title="更新四家评分和错题，保留原始牌谱">${queued ? "批量任务中" : busy ? "评分中…" : "重新评分"}</button>`;
        const rescore = live || updated && !busy ? "" : `
          <div class="pl-bad-row">
            <span aria-live="polite">${queued ? "请在上方查看批量进度" : busy ? "正在计算四家评分…" : current ? "旧版记录，重评可更新结算与复习分类" : "手动重评会更新四家操作分和错题"}</span>
            ${button}
          </div>`;
        const seatPills = seats.map(s =>
          `<button class="pl-seat-pill ${s.seat === sObj.seat ? "active" : ""}" data-action="seat" data-seat="${Number(s.seat)}">${paipuHtml(s.rank)}位 ${paipuHtml(String(s.name || ("席" + s.seat)).slice(0, 5))}(${paipuHtml(s.bad_count??s.bads?.length??"未存")})</button>`
        ).join("");
        const rows = bads.length
          ? bads.map((b, bi) => {
            if(!b || typeof b!=="object") return "<small>旧记录缺少巡目，请重新评分。</small>";
            const usable=current||restorable(b);
            // Only the gap is archived. Its scale is known for tagged Miai C records,
            // even if the older match score used a different aggregation.
            const scored = e.model_tag===MIAI_REVIEW_MODEL && e.score_version===MIAI_SCORE_VERSION;
            const rating = !Number.isFinite(b.q_loss)?{text:"—",tip:"历史记录未保存训练差"}:live ? {text:(100/(1+b.q_loss)).toFixed(1),tip:"训练差 "+Number(b.q_loss).toFixed(3)}
              : candidateRating(b.q_loss, 0, !scored);
            return `
              <div class="pl-bad-row">
                <span class="pl-bad-txt" title="${paipuHtml(b.label)} ${paipuHtml(b.turn)}巡：实打 ${paipuHtml(b.actual)} → AI ${paipuHtml(b.best)}">
                  <b>${paipuHtml(b.label)} ${paipuHtml(b.turn)}巡</b> <span class="pl-actual">实打 ${paipuHtml(b.actual)}</span> → <span class="pl-best">推荐 ${paipuHtml(b.best)}</span>
                </span>
                <span style="color:#f87171;white-space:nowrap;" title="${paipuHtml(rating.tip)}">${scored||live ? "单手分 " : ""}${paipuHtml(rating.text)}</span>
                ${usable?`<button class="pl-mini-btn gold" data-action="grade-puzzle" data-filter="${filter}" data-seat="${Number(sObj.seat)}" data-index="${bi}" ${disabled}>何切</button>`:"缺少原巡索引，请重新评分"}
                ${usable?`<button class="pl-mini-btn green" data-action="grade-explain" data-filter="${filter}" data-seat="${Number(sObj.seat)}" data-index="${bi}" ${disabled}>讲解</button>`:""}
                ${mid||!current?"":`<button class="pl-mini-btn" data-action="play" data-seat="${Number(sObj.seat)}" data-index="${bi}" ${disabled}>接管</button>`}
              </div>`;
          }).join("")
          : `<div style="font-size:11px;color:#7fa699;padding:4px 2px;">${!Array.isArray(sObj.bads)||sObj.bad_count>0 ? "未保存完整巡目，请重新评分后查看。" : current && !sObj.decisions ? "该视角暂无可评分的决策" : "该视角本场无明显分歧"}</div>`;
        const associate = e.converted && (e.report_key || String(e.ms_uuid).startsWith("review-"))
          ? '<button class="pl-mini-btn" data-action="associate" title="在上方粘贴同一局的分享地址，再点这里。仅保存在本机。">' +
            (e.report_key ? "更改关联" : "关联链接") + "</button>" : "";
        const upgrade = e.converted && e.ms_uuid && !String(e.ms_uuid).startsWith("review-")
          ? '<button class="pl-mini-btn" data-action="upgrade" title="选择本机同场雀魂原生 JSON">补原谱</button>' : "";
        const files = `<div class="pl-converted">
          <button class="pl-mini-btn green" data-action="full" data-seat="${sObj.seat}">整场备份 · 含隐私</button>
          <button class="pl-mini-btn" data-action="share" data-seat="${sObj.seat}" title="仅含公开动作，不能重导评分">脱敏分享</button>
          ${e.seat_detected===false?"手动或未验证视角，不计本人统计。":""}
          ${e.wall_incomplete&&!e.converted?"缺少原始牌山，未知牌由本机补全，后续推演仅供参考。":""}
          ${e.score_history?.length?'<details><summary>历史评分</summary>'+e.score_history.map(h=>paipuHtml((h.ledger_version||"旧版")+" · 席"+h.pov_seat+" · 操作分 "+formatPracticeScore(h.overall_play))).join("<br>")+'</details>':""}
        </div>`;
        const sourceNote = e.converted
          ? '<div class="pl-converted">' +
            "转换牌谱仅重建已知摸牌，未知牌山由本机补全。" + associate + upgrade + "</div>" : "";
        const standing = _isTenhouEntry(e) || _isDojoReviewEntry(e) ? "" :
          `<details class="rk-history" data-seat="${Number(sObj.seat)}"><summary>顺位回顾</summary></details>`;
        badsHtml = `<div class="pl-bads-box"><div class="sq-times">${paipuHtml(times)}</div>${files}${sourceNote}${rescore}${lead?leadBtn("all","逐巡复盘"):""}<div class="pl-seat-pills">${seatPills}</div>${renderSeatStats(sObj, current, updated && !busy ? button : "",live,lead,disabled)}<div class="pl-grade-head pl-${filter}">${current?(mid?"可改进":"恶手（明显分歧）"):"历史恶手（明显分歧）"} · ${bads.length||sObj.bad_count||(Array.isArray(sObj.bads)?0:"未存")} 手</div>${current?"":"<small>沿用当时的判断，可按原巡练习。历史记录不计入新版评分和复习计划。</small>"}${rows}${standing}</div>`;
      }
      const isTenhou = replaySection(e)==="tenhou";
      const isDojo = replaySection(e)==="play";
      const badgeCls = isDojo ? "pl" : (isTenhou ? "th" : "ms");
      const badgeTxt = isDojo ? "本地 AI" : librarySections[replaySection(e)];
      const fullTip = `${e.room || badgeTxt} · ${e.rank ?? "—"}位 ${e.score ?? "—"} · 操作分 ${replayScoreLabel(e)} · 明显分歧 ${e.bad_count ?? "—"}`;
      return `<div class="pl-item pl-item-row${paipuCleanMode ? " clean-mode" : ""}" data-entry-id="${paipuHtml(e.id)}">
        <div class="pl-row-main pl-game">
          <span class="pl-badge ${badgeCls}">${badgeTxt}</span>
          <span class="pl-row-info" title="${paipuHtml(fullTip + " · " + times)}">
            <span class="pl-row-date${started ? "" : " unknown"}">${paipuHtml(dateLabel)}</span><b class="pl-rank">${paipuHtml(e.rank ?? "—")}位</b><span class="pl-points">${paipuHtml(e.score ?? "—")}</span>
          </span>
          <span class="pl-item-btns">
            ${isDojo ? `<button type="button" class="pl-mini-btn sq-launch" data-action="match-replay" aria-haspopup="dialog">整场回放</button>` : ""}
            ${sequence}
            ${sequence && e.game_mode==="4p-red-half" ? `<button type="button" class="pl-mini-btn sq-launch" data-action="south" data-seat="${sObj.seat}" ${disabled} aria-haspopup="dialog">南场追分</button>` : ""}
            ${lead?(lead.bad?`<button type="button" class="pl-mini-btn gold" data-action="miai-mistakes" data-seat="${Number(sObj.seat)}" ${disabled} title="按原局顺序连续练习明显分歧">连练明显分歧</button>`:leadBtn("all","逐巡")):(current && sObj.bad_count > 0 || !current && canTrain) ? `<button class="pl-mini-btn gold" data-action="mistakes" data-seat="${Number(sObj.seat)}" ${disabled}>${current?"连练明显分歧":"连练历史恶手"}</button>` : ""}
            <button class="pl-mini-btn" data-action="expand" aria-expanded="${isOpen}">${isOpen ? "收起▴" : "详情▾"}</button>
            ${delBtn}
          </span>
        </div>
        ${isOpen ? badsHtml : renderScorePair(pov, current, lead,disabled)}
      </div>`;
    }

    const isPz = e.category === "puzzle";
    const shortT = paipuHtml(_shortKyokuTitle(e.title || e.filename));
    const subTxt = String(e.subtitle || "").trim();
    const fullTip = `${e.title || e.filename}${subTxt ? " · " + subTxt : ""} · ${e.time_str || ""}`;
    return `<div class="pl-item pl-item-row${paipuCleanMode ? " clean-mode" : ""}" data-entry-id="${paipuHtml(e.id)}">
      <div class="pl-row-main">
        <span class="pl-badge ${isPz ? "pz" : "pl"}">${isPz ? "何切" : "全局"}</span>
        <span class="pl-row-info" title="${paipuHtml(fullTip)}">
          ${dtStr ? `<span class="pl-row-date">${dtStr}</span><span class="pl-row-dot">·</span>` : ""}<b>${shortT}</b>${subTxt ? `<span class="pl-row-dot">·</span><span class="pl-row-sub">${paipuHtml(subTxt)}</span>` : ""}
        </span>
        <span class="pl-item-btns">
          ${isPz
            ? `<button class="pl-mini-btn gold" data-action="puzzle">重做</button>
               <button class="pl-mini-btn green" data-action="play">接管</button>`
            : `<button class="pl-mini-btn green" data-action="play">续局</button>
               <button class="pl-mini-btn gold" data-action="puzzle">何切</button>`}
          ${delBtn}
        </span>
      </div>
    </div>`;
  }).join("");
  if (typeof RankPanel !== "undefined") RankPanel.attachHistory(listEl);
}
