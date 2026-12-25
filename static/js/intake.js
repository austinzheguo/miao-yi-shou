/* A read-only catalog until the user selects files or starts local analysis. */
const ReplayIntake = (() => {
  "use strict";
  let dialog, panel, data, active, ledger, timer, generation=0, scrollTop=0;
  let status="all", rank="all", limit=200, topic="", bad=false, running=false, stop=false;
  let lastImport="", failures=[], pending=[], pinned=false;
  const esc=x=>String(x??"").replace(/[&<>"']/g,v=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[v]));
  const $=id=>dialog.querySelector("#ri-"+id);
  const fmt=n=>n==null?"—":Number(n).toLocaleString("zh-CN");
  const btn=(act,txt,idx="",cls="")=>`<button type="button" data-act="${act}" data-i="${idx}" class="${cls}">${txt}</button>`;
  const select=(id,name,options,value)=>`<select id="ri-${id}" aria-label="${name}">${Object.entries(options).map(([k,v])=>`<option value="${esc(k)}" ${String(value)===k?"selected":""}>${esc(v)}</option>`).join("")}</select>`;
  const download=(key,label)=>`<a href="/api/intake/csv/${key}" download>${label} ↓</a>`;
  const byIndex=i=>data.rows.find(r=>r.index===Number(i));
  async function request(path,init){
    const response=await fetch("/api/"+path,{cache:"no-store",...init});
    const result=await response.json();
    if(!response.ok)throw Error(typeof result.detail==="string"?result.detail:"请求失败，请稍后重试。");
    return result;
  }
  function note(message){$("note").textContent=message;}
  function mount(){
    if(dialog)return;
    dialog=document.createElement("dialog");
    dialog.id="intakeDialog";
    dialog.setAttribute("aria-labelledby","ri-title");
    dialog.innerHTML=`<header><div><small id="ri-scope">本机玩家　/　玉之间 · 四人南</small>
      <h2 id="ri-title">玉南原谱 · 导入与导出</h2></div>${btn("close","关闭")}</header>
      <div id="ri-panel"></div><footer><span id="ri-note" role="status"></span>
      <input id="ri-files" type="file" accept=".json,.gz,.json.gz" multiple hidden></footer>`;
    document.body.append(dialog);
    panel=$("panel");
    dialog.addEventListener("click",ev=>{
      const b=ev.target.closest("button[data-act]");
      if(b&&!b.disabled)action(b).catch(err=>note(err.message));
    });
    dialog.addEventListener("change",ev=>{
      switch(ev.target.id){
        case "ri-status":status=ev.target.value;break;
        case "ri-rank":rank=ev.target.value;break;
        case "ri-limit":limit=Number(ev.target.value);break;
        case "ri-topic":topic=ev.target.value;drawTurns();return;
        case "ri-bad":bad=ev.target.checked;drawTurns();return;
        case "ri-files":{
          const files=[...ev.target.files];ev.target.value="";
          if(files.length)upload(files);
          return;
        }
        default:return;
      }
      drawList();
    });
    dialog.addEventListener("close",()=>{
      if(dialog.open)return;
      ++generation;
      clearTimeout(timer);
      if(running)stop=true;
      active=ledger=null;
      if(location.hash===dialog.dataset.link && (location.hash==="#intake" || hasTarget()))
        history.replaceState(null,"",location.pathname+location.search);
    });
    window.addEventListener("focus",()=>{
      if(dialog.open && !active && !running && pinned){pinned=false;refresh(true);}
    });
    window.addEventListener("beforeunload",e=>{if(running){e.preventDefault();e.returnValue="";}});
  }
  async function open(){
    mount();
    dialog.dataset.link=location.hash;
    if(dialog.open){dialog.focus();return;}
    $("scope").textContent="本机玩家　/　玉之间 · 四人南　/　按开局时间取近 200 场";
    dialog.showModal();
    data=null;active=ledger=null;
    panel.textContent="正在核对本机牌谱与逐巡缓存…";
    await refresh();
  }
  async function refresh(keep=false){
    clearTimeout(timer);
    const token=++generation;
    const saved=keep?($("list")?.scrollTop||0):scrollTop;
    try{
      const d=await request("intake/catalog");
      if(token!==generation||!dialog.open)return;
      data=d;
      active=ledger=null;
      home(saved);
      if(d.job.running)poll();
    }catch(err){
      if(token===generation)panel.innerHTML=`<p>${esc(err.message)}</p>${btn("reload","重试")}`;
    }
  }
  function poll(){
    clearTimeout(timer);
    timer=setTimeout(async()=>{
      if(!dialog.open||active)return;
      try{
        const j=await request("intake/status");
        if(!dialog.open||active)return;
        if(!j.running || j.done!==data.job.done)await refresh(true);
        else{data.job=j;jobText();poll();}
      }catch(err){note(err.message+"，请刷新查看进度。");}
    },1200);
  }
  function jobText(){
    const j=data.job;
    const issues=j.errors.length?"　需重新评分或检查源文件 "+j.errors.map(n=>"#"+n).join("、"):"";
    $("job").textContent=(j.running?`本机分析 ${j.done}/${j.count}　正在核对第 ${j.current||"…"} 场`:j.paused?"已暂停，已完成的整场将自动跳过。":"")+issues;
  }
  function importText(){
    if(!$("import"))return;
    $("import").innerHTML=`${esc(lastImport)} ${pending.length&&!running?btn("resume","继续导入 "+pending.length+" 份"):""}
    ${failures.length?`<details><summary>查看 ${failures.length} 份跳过原因</summary>${failures.map(x=>`<p>${esc(x)}</p>`).join("")}</details>`:""}`;
  }
  function home(y=0){
    const rows=data.rows, ready=rows.filter(r=>r.status==="ready"), missing=rows.filter(r=>r.status==="missing").length;
    const sum=k=>ready.reduce((n,r)=>n+r[k],0), todo=rows.length-ready.length-missing;
    const s=data.summary;
    const rate=(a,b)=>b?(a/b*100).toFixed(2)+"%":"—";
    $("title").textContent="玉南原谱 · 导入与导出";
    panel.innerHTML=`<section class="ri-stats">
       <div><small>已逐巡分析 / 最近对局</small><b>${ready.length} <em>/ ${rows.length}</em></b></div>
       <div><small>待补完整牌谱</small><b>${missing}</b></div>
       <div><small>已核对小局</small><b>${fmt(sum("hands"))}</b></div>
       <div><small>逐巡选择数</small><b>${fmt(sum("turns"))}</b></div>
       <div><small>明显分歧</small><b>${fmt(sum("bad"))}</b></div>
      </section>
      ${s?`<div class="ri-info"><strong>牌谱屋 · 近 200 场共 ${fmt(s.hands)} 局</strong>　和牌 ${rate(s.won,s.hands)}　放铳 ${rate(s.lost,s.hands)}　自己副露后放铳 ${s.loss_open} / ${s.opens}（${rate(s.loss_open,s.opens)}）</div>`:""}
      <div class="ri-info">目录截至 ${esc(data.date)} · 东八区　仅有终局点数的场次不参与逐巡诊断。新牌谱入库后点「刷新」。</div>
      <div class="ri-row">${btn(running?"stop":"upload",running?"暂停导入":"批量导入 JSON","","ri-main")}
      ${data.job.running?btn("pause","暂停分析"):todo?btn("start","分析待处理 "+todo+" 场","","ri-main"):""}
      ${btn("reload","刷新")}${btn("growth","打法成长报告")}${btn("practice","实战专项盲练","","ri-open-practice")}
      <span class="ri-space"></span>${download("missing","缺谱清单")}${download("all","全部场次")}${download("turns","逐巡明细")}</div>
      <details class="ri-guide"><summary>如何补谱？</summary>已登录雀魂网页版并启用道场脚本时，点「看回放」打开官方牌谱，等脚本将完整牌谱交给本机 Miai C。也可一次选择多份带对局编号的雀魂 JSON 或 gzip 文件。只核对最近 200 场，跳过重复、视角冲突和得分不符的文件。未编号的报告可在牌谱库单独关联。此页不会把链接批量发给第三方。</details>
      <div id="ri-job" role="status"></div><div id="ri-import" role="status"></div>
      <div class="ri-row ri-filter">
      ${select("limit","场次范围",{200:"最近 200 场",100:"最近 100 场",50:"最近 50 场"},limit)}
      ${select("status","分析状态",{all:"全部状态",priority:"优先补 20 场",missing:"待补谱",pending:"待分析",ready:"已分析"},status)}
      ${select("rank","终局顺位",{all:"全部顺位",last:"全部四位",far:"四位 · 差 ≥ 8,000",close:"四位 · 差 < 8,000",top:"一二位",third:"三位"},rank)}
      <span id="ri-count"></span></div>
      <div id="ri-list" tabindex="0" aria-label="逐场核对"></div>`;
    jobText();importText();drawList();
    $("list").scrollTop=y;
  }
  function drawList(){
    const rows=data.rows.slice(0,limit).filter(r=>{
      if(status==="priority"?r.status!=="missing":status!=="all" && r.status!==status)return false;
      switch(rank){
        case "last":return r.rank===4;
        case "far":return r.rank===4 && r.gap>=8000;
        case "close":return r.rank===4 && r.gap!=null && r.gap<8000;
        case "top":return [1,2].includes(r.rank);
        case "third":return r.rank===3;
        default:return true;
      }
    });
    if(status==="priority")rows.sort((a,b)=>a.priority-b.priority).splice(20);
    note(status==="priority"?"每 40 场分一段，优先补齐每段缺少的终局顺位。入库后自动调整顺序，此列表用于训练选样。":
      "分差指终局三、四位点差。筛选只改变下方列表，导出和本机队列覆盖完整目录窗口。");
    $("count").textContent=rows.length+" 场";
    $("list").innerHTML=rows.map(r=>{
      const i=r.index;
      return `<div class="ri-game" data-num="${i}">
        <span class="ri-index">#${i}</span>
        <div><b>${esc(r.at.slice(5,16))}</b><small>起家${"东南西北"[r.seat]} · ${esc(r.uuid.slice(-8))}</small></div>
        <div><strong class="${r.rank===4?"ri-warn":""}">${r.rank||"—"} 位</strong>　${fmt(r.score)}<small>三四位差 ${fmt(r.gap)}</small></div>
        <div>${r.status==="ready"?`<strong>${r.turns} 次有效选择 · 待核 ${r.pending_count??0}</strong><small>${r.hands} 局 · ${r.primary?"Miai C":"历史"} ${r.bad} 次明显分歧</small>`:r.status==="pending"?"待分析":"待补谱"}</div>
        <div class="ri-row">${r.entry_id?`${r.status==="ready"?btn("turns","逐巡",i,"ri-main"):""}${btn("south","南场",i)}${btn("review","盲练",i)}`:
          `<a href="${esc(r.link)}" target="_blank" rel="noopener noreferrer" data-replay>看回放 ↗</a>${btn("copy","复制链接",i)}`}</div>
      </div>`;
    }).join("") || '<p class="ri-empty">这个筛选条件下没有对局。试试切换范围或状态。</p>';
    $("list").scrollTop=0;
    $("list").onclick=ev=>{if(ev.target.closest("a[data-replay]"))pinned=true;};
  }
  function unitCard(unit,index){
    const {title,guide,available,reason,n,bad,hands,games,training:t}=unit;
    const percent=n?(bad*100/n).toFixed(1)+"%":"—";
    const trained=t.n?`已答 ${fmt(t.n)} 题 · 妙手 ${fmt(t.good)} · 恶手 ${fmt(t.bad)} · 涉及 ${fmt(t.hands)} 局`:"尚未交卷";
    const byHand=hands&&unit.bad_at_first!=null?
      `<small>首次就有明显分歧 ${fmt(unit.bad_at_first)} / ${fmt(hands)} 局　整局出现过 ${fmt(unit.bad_hands)} / ${fmt(hands)} 局</small>`:"";
    return `<article class="ri-unit">
      <div class="ri-lesson"><h3>${esc(title)}</h3><p>${esc(guide)}</p>${byHand}<small>${trained}</small></div>
      <div class="ri-rate"><strong>${percent}</strong>
        <span>明显分歧 ${fmt(bad)} / ${fmt(n)} 次</span>
        <small>${fmt(games)} 场 · ${fmt(hands)} 局有机会</small></div>
      <div class="ri-start">${available?
        `<button type="button" class="ri-main" data-act="set" data-i="${index}" aria-label="开始${esc(title)}盲练">${t.n?"继续盲练":"开始盲练"}</button>`:
        `<b>样本不足</b><small>${esc(reason)}</small>`}</div>
      </article>`;
  }
  async function practiceMenu(focus){
    const token=++generation;
    clearTimeout(timer);
    if(!active)scrollTop=$("list")?.scrollTop||0;
    const saved=focus!=null?panel.scrollTop:0;
    const view=active={};
    $("title").textContent="实战专项盲练";
    panel.innerHTML=`<div class="ri-row">${btn("back","← 返回目录")}${btn("practice","刷新课题")}</div>
      <div id="ri-units">正在按原谱核对课题…</div>`;
    note("只从近 200 场玉南中已完成逐巡分析的牌谱抽题，目录筛选不会影响这里。");
    try{
      const menu=await request("practice_sets");
      if(token!==generation||!dialog.open)return;
      view.topics=menu.topics;
      $("units").innerHTML=`<div class="ri-window"><b>近 ${fmt(menu.total)} 场玉南 · 已分析 ${fmt(menu.covered)} 场</b>
        <span>截至 ${esc(menu.as_of)} · ${menu.topics.length} 个课题 · 每组 2 至 3 题</span></div>
        <p class="ri-info">明显分歧按 Miai C 的实战权重低于 1% 统计。「首次」只看每局第一次同类机会，「整局」包含之后才分歧的小局。盲练搭配实战首选或相反方向的判断，交卷后揭晓原谱与讲解。</p>
        ${menu.topics.map(unitCard).join("")}`;
      panel.scrollTop=saved;
      panel.querySelector(focus==null?'[data-act="back"]':'[data-act="set"][data-i="'+focus+'"]')?.focus({preventScroll:true});
      note(menu.note);
    }catch(err){
      if(token===generation&&dialog.open)$("units").textContent=err.message;
    }
  }
  async function startSet(index){
    const view=active, key=view?.topics?.[index]?.key;
    if(!key||view.loading)return;
    const buttons=panel.querySelectorAll('[data-act="set"]');
    view.loading=true;
    buttons.forEach(b=>b.disabled=true);
    note("正在从不同小局抽题，并用本机 Miai C 复核…");
    try{
      await launchSet(key,dialog,()=>active===view,()=>practiceMenu(index));
      if(active===view)note("已核对原谱。交卷后可以回到原局继续复盘。");
    }catch(err){
      if(active===view)note(err.message);
    }finally{
      view.loading=false;
      buttons.forEach(b=>b.disabled=false);
    }
  }
  async function fromSync(r,doc,roomName){
    mount();
    if(dialog.open || running)throw Error("请先关闭玉南原谱 · 导入与导出窗口。");
    dialog.dataset.link="";
    data={...doc,fromSync:true};
    $("scope").textContent="本机玩家　/　"+roomName+"　/　雀魂同步";
    panel.innerHTML='<div id="ri-list">正在读取本场逐巡记录…</div>';
    dialog.showModal();
    try{await detail(r);}
    catch(err){if(dialog.open && data?.fromSync)dialog.close();throw err;}
  }
  async function detail(r){
    const token=++generation;
    clearTimeout(timer);
    scrollTop=$("list").scrollTop;
    note("正在读取本场选择…");
    const value=data.fromSync?
      await request("account-sync/turns/"+encodeURIComponent(r.entry_id)+"?room="+data.room,{headers:{"X-Dojo-Sync":"1"}}):
      await request("intake/turns/"+encodeURIComponent(r.entry_id));
    if(token!==generation || !dialog.open)return;
    active=r; ledger=value; topic=""; bad=false;
    $("title").textContent="#"+r.index+" · "+r.at.slice(0,16)+"　逐巡明细";
    panel.innerHTML=`<div class="ri-row ri-filter">${btn("back","← 返回目录")}
       ${select("topic","选择类型",{"":"全部类型",...ledger.topics},"")}
       <label><input type="checkbox" id="ri-bad"> 只看明显分歧</label><span id="ri-count"></span>
       <span class="ri-space"></span>${btn("south","南场追分",r.index)}${btn("review","逐局盲练",r.index,"ri-main")}</div>
       <div class="ri-info">Miai C · 实战权重低于 1% 标为恶手，训练差越低越接近首选。</div>
       <div id="ri-list" tabindex="0" aria-label="按小局排列的选择"></div>`;
    note("每行对应一次可选动作。同一巡可能有多次选择，点小局标题旁的「重做本局」可按原局顺序盲练。");
    drawTurns();
  }
  function drawTurns(){
    const ds=ledger.decisions.filter(d=>(!topic || d.topic===topic) && (!bad || (d.is_bad&&!d.pending_teacher)));
    $("count").textContent=ds.length+" / "+ledger.decisions.length+" 次";
    $("list").innerHTML=ledger.rounds.map(rd=>{
      const matches=ds.filter(d=>d.round_idx===rd.round_idx);
      if(!matches.length)return "";
      return `<section class="ri-hand"><div class="ri-row"><b>${esc(rd.label)}</b>
        <span>开局 ${fmt(rd.scores_start[active.seat])} 点 · ${matches.length} 次选择</span>
        <span class="ri-space"></span>${btn("hand","重做本局",rd.round_idx)}</div>
        ${matches.map(d=>{
          const label=d.pending_teacher?"时点待核":d.is_bad?"明显分歧":d.is_match?"首选":d.is_best?"接近":"小分歧";
          const threats=d.riichi.filter((v,i)=>i!==active.seat&&v).length;
          return `<div class="ri-choice ${d.is_bad?"ri-flag":""}">
          <div><button type="button" data-act="event" data-i="${d.ev_idx}" data-hand="${d.round_idx}">重打第 ${d.turn} 巡</button><small>${esc(ledger.topics[d.topic])} · 事件 ${d.ev_idx}</small></div>
          <div><small>实战${d.actual_tsumogiri===true?" · 摸切":""}</small>${esc(d.actual_label)}</div>
          <div><small>${d.primary?"Miai C":"历史"} 首选</small><strong>${esc(d.best_label)}</strong>
          <small>首选权重 ${esc(TeacherUI.pct(d.miai_top))}</small></div>
          <div>${label}<small>${d.primary?"实战权重 "+esc(TeacherUI.pct(d.miai_prob)):"时点待核"}</small></div>
          <small>${d.shanten==null?"":d.shanten===0?"听牌":d.shanten<0?"和牌形":d.shanten+" 向听"} · ${d.melds[active.seat]} 副露${threats?" · "+threats+" 家立直":""}</small>
          </div>`;
        }).join("")}</section>`;
    }).join("")||'<p class="ri-empty">这个条件下没有匹配的选择。</p>';
    $("list").scrollTop=0;
  }
  async function upload(files){
    if(running || !files.length)return;
    pending=files;failures=[];running=true;stop=false;
    let added=0,duplicates=0,total=pending.length;
    home($("list")?.scrollTop||0);
    while(pending.length && !stop){
      const f=pending.shift();
      lastImport=`本机核对 ${total-pending.length}/${total} · ${f.name}`;
      importText();
      try{
        if(f.size>24*1024*1024)throw Error("文件超过 24 MiB。");
        const result=await request("paipu/import_report?recent=true",{method:"POST",body:f});
        if(result.cached)duplicates++;else added++;
      }catch(err){failures.push(f.name+"　"+err.message);}
    }
    lastImport=`本批入库 ${added} 场，已存在 ${duplicates} 场，跳过 ${failures.length} 份。`;
    running=false;
    if(dialog.open)await refresh(true);
    if(added)refreshPaipuLibrary();
  }
  async function action(b){
    const i=Number(b.dataset.i);
    const r=i && data?byIndex(i):null;
    switch(b.dataset.act){
      case "close":dialog.close();break;
      case "reload":return refresh(true);
      case "back":active=ledger=null;if(data?.fromSync)return dialog.close();return refresh();
      case "copy":
        try{await navigator.clipboard.writeText(r.link);note("已复制第 "+i+" 场雀魂牌谱链接。");}
        catch{note(r.link);}
        break;
      case "turns":if(!running)return detail(r);note("本批导入结束后可以查看逐巡。");break;
      case "review":return SequenceReview.open(r.entry_id,r.seat);
      case "practice":if(!running)return practiceMenu();note("导入结束后可以开始专项盲练。");break;
      case "set":return startSet(i);
      case "south":return SouthTraining.open(r.entry_id,r.seat);
      case "hand":return SequenceReview.openHand(active.entry_id,active.seat,i);
      case "event":return SequenceReview.openEvent(active.entry_id,active.seat,Number(b.dataset.hand),i,ledger.stamp);
      case "growth":
        if(document.getElementById("growthDialog")?.open)dialog.close();
        return GrowthReport.open();
      case "upload":$("files").click();break;
      case "stop":stop=true;note("将在当前文件处理完毕后暂停。");break;
      case "resume":return upload(pending);
      case "start":case "pause":
        b.disabled=true;
        try{await request("intake/"+b.dataset.act,{method:"POST"});await refresh(true);}
        finally{b.disabled=false;}
        break;
    }
  }
  async function launchSet(key,caller,current=()=>true,refreshMenu=null){
    const next=async signal=>{
      const round=await request("practice_sets/"+encodeURIComponent(key),{method:"POST",signal});
      if(!round?.questions?.length||round.mode!=="pair")throw Error("未能读取整组题目，请重试。");
      return round;
    };
    const loading=new AbortController();
    const cancel=()=>loading.abort();
    const timeout=setTimeout(cancel,70000);
    caller?.addEventListener("close",cancel,{once:true});
    try{
      const round=await next(loading.signal);
      if(loading.signal.aborted||!current()||caller&&!caller.open)return;
      CoachTraining.pair(round,{next,fromMenu:!!refreshMenu,onClose:()=>{
        if(refreshMenu&&caller.open&&current())refreshMenu();
      }});
    }catch(err){
      if(!current()||caller&&!caller.open)return;
      if(loading.signal.aborted)throw Error("本机复核超时，请重试。");
      throw err;
    }finally{
      clearTimeout(timeout);
      caller?.removeEventListener("close",cancel);
    }
  }
  function openContrast(key){
    return launchSet(key,document.querySelector("#growthDialog[open]"));
  }
  const practiceTarget=()=>/^#intake\/practice(?:\/(guard|riichi|call|threat|open|chase))?$/.exec(location.hash);
  const hasTarget=()=>practiceTarget()||/^#intake\/([a-f0-9]{12})\/(\d{1,3})\/(\d{1,5})$/i.exec(location.hash);
  async function openLink(){
    const key=location.hash, match=hasTarget();
    await open();
    if(!match || key!==location.hash || !dialog.open || !data)return;
    if(practiceTarget()){
      if(running){note("导入完成后再打开专项盲练。");return;}
      await practiceMenu();
      if(!match[1] || key!==location.hash || !dialog.open || !active?.topics)return;
      const i=active.topics.findIndex(t=>t.key===match[1]);
      if(i<0)return;
      const action=panel.querySelector('[data-act="set"][data-i="'+i+'"]');
      const lesson=panel.querySelectorAll(".ri-unit")[i];
      lesson?.scrollIntoView({block:"center"});
      action?.focus({preventScroll:true});
      return;
    }
    const candidates=[...data.rows.filter(r=>r.status==="ready"),...(data.archive_links||[])]
      .filter(r=>r.uuid.toLowerCase().endsWith(match[1].toLowerCase()));
    if(candidates.length!==1){note("该例局未在本机完成分析，或已移出当前目录。");return;}
    const [r]=candidates;
    return SequenceReview.openEvent(r.entry_id,r.seat,Number(match[2]),Number(match[3]));
  }
  return {open,openContrast,hasTarget,openLink,fromSync};
})();
