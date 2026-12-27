// Navigation changes visibility, never the puzzle, match, score or saved POV.
const Workspace=(()=>{
  const $=id=>document.getElementById(id);
  const key="myi.display.detail";
  const scopes={
    growth:"只统计已核实的本人雀魂实战。可按房间、场次范围与专项对比。",
    trends:"四人玉南 · 按实际对局顺序绘图。默认对比本人前期，统计范围以图内标注为准。",
    transfer:"四人玉南 · 对照专项练习前后的实战表现，样本不足时暂不下结论。"
  };
  let report="growth", pendingCheck=null, current=null;
  function level(value,save=true){
    const pro=value==="pro";
    document.body.dataset.detail=pro?"pro":"simple";
    document.querySelectorAll("[data-detail-mode]").forEach(btn=>{
      btn.setAttribute("aria-pressed", String(btn.dataset.detailMode===document.body.dataset.detail));
    });
    const coach=$("coachDetail");
    if(coach){
      coach.setAttribute("aria-pressed",String(pro));
      coach.textContent=pro?"切到简洁":"切到专业";
    }
    if(save){
      try{ localStorage.setItem(key,document.body.dataset.detail); }
      catch{ showToast("浏览器无法保存偏好，本次切换仍然有效"); }
    }
    for (const el of document.querySelectorAll("#puzzleSideBody details[data-level], #reportHost details[data-level], #coachDialog details[data-level]")) el.open=pro;
    if(typeof TrendView!=="undefined")TrendView.level?.(pro);
    requestAnimationFrame(rescaleAllTableStages);
  }
  function toggle(){
    level(document.body.dataset.detail==="pro"?"simple":"pro");
  }
  function answer(revealed){
    document.body.classList.toggle("answered",revealed);
    const detail=$("moreReview");
    detail.hidden=!revealed || ($("pzCoach").hidden && $("pzPlacement").hidden);
    if(!revealed)detail.open=document.body.dataset.detail==="pro";
  }
  function review(){
    const info=PracticeBook.daily();
    const btn=$("localDue");
    btn.hidden=!info?.due || !!msJob;
    if(!btn.hidden)btn.textContent="普通何切 · 到期 "+info.due+" 题，复练下一题 →";
  }
  function match(){
    const empty=!gState;
    document.body.classList.toggle("no-match",empty);
    $("emptyMatch").hidden=$("matchChoices").hidden=!empty;
    $("matchStatus").textContent=empty?"暂无进行中的牌局，确认设置后开始。":"";
    $("resumeCheck").hidden=true;
    updatePlayCfgSummary();
  }
  async function checkMatch(){
    if(pendingCheck)return pendingCheck;
    $("matchStatus").textContent="正在检查本机对局…";
    $("resumeCheck").hidden=true;
    pendingCheck=(async()=>{
      try{
        const res=await fetch("/api/state?existing=true",{cache:"no-store"});
        if(!res.ok) throw Error();
        const state=await res.json();
        if(state!==null&&!state?.state_token)throw Error();
        if(!gState && !busy && state?.state_token){
          applyPlayState(state);
          if(document.body.dataset.page==="play"){render();resumeMatchBots();}
        }
        match();
      }catch{
        $("matchStatus").textContent="未能核对当前牌局，请检查本机服务后重试。";
        $("resumeCheck").hidden=false;
      }finally{pendingCheck=null;}
    })();
    return pendingCheck;
  }
  function dismiss(){
    const old=current;
    current=null;
    if(!old)return;
    if(old.open)old.close();
    document.body.append(old);
  }
  // Use the existing controllers and their cleanup events. Only the active
  // report is mounted and requested. Standalone links can still open a modal.
  function present(dialog){
    if(document.body.dataset.page!=="progress" || document.querySelector("dialog:modal")){
      dialog.showModal();
      return;
    }
    current=dialog;
    $("reportHost").append(dialog);
    dialog.show();
  }
  function select(name){
    const next=Object.hasOwn(scopes,name)?name:"growth";
    if(report===next&&current?.open)return;
    dismiss();
    report=next;
    document.querySelectorAll("[data-report]").forEach(el=>el.setAttribute("aria-pressed",String(report===el.dataset.report)));
    $("reportScope").textContent=scopes[report];
    if(report==="growth")GrowthReport.open();
    if(report==="trends")TrendView.open();
    if(report==="transfer")StudyLab.open("transfer");
  }
  function progress(name){
    if(document.body.dataset.page==="progress")select(name);
    else{
      report=name;
      _applyDockModeUi("progress");
    }
  }
  function page(mode){
    document.body.dataset.page=mode;
    for(const el of $("modeSeg").querySelectorAll("button")){
      if(el.dataset.mode===mode)el.setAttribute("aria-current","page");
      else el.removeAttribute("aria-current");
    }
    $("progressPage").hidden=mode!=="progress";
    if(mode==="progress")select(report);
    else dismiss();
    if(mode==="puzzle" && typeof PracticeBook!=="undefined")review();
    if(mode==="play")match();
    if(mode!=="play")clearBotTimer();
    requestAnimationFrame(rescaleAllTableStages);
  }
  function init(){
    let value;
    try{value=localStorage.getItem(key);}catch{}
    level(value,false);
    for(const b of document.querySelectorAll("[data-detail-mode]"))b.onclick=()=>level(b.dataset.detailMode);
    for(const b of document.querySelectorAll("[data-report]"))b.onclick=()=>select(b.dataset.report);
    $("coachDetail").onclick=toggle;
    $("prefsOpen").onclick=()=>$("preferences").showModal();
    $("preferences").addEventListener("close",resumeMatchBots);
    $("coachDialog").addEventListener("close",review);
    review();
  }
  document.addEventListener("DOMContentLoaded",init);
  return {answer,page,progress,present,level,toggle,review,match,checkMatch,checking:()=>!!pendingCheck};
})();
