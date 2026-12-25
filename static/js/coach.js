// The exercise table lives outside ordinary puzzle history. No old answer or
// rollout is attached to a blind card, including the unchanged score variant.
const CoachTraining = (()=>{
  const supported=new Set(["riichi","discard","pressure","call"]);
  const id=x=>document.getElementById(x);
  const esc=x=>paipuHtml(String(x??""));
  const move=o=>esc(decisionReview.moveName(o));
  const grade={ok:"妙手",mid:"可改进",bad:"恶手"};
  const title=mode=>({jade:"训练",august:"训练",august_fresh:"同类新题",august_check:"隔日盲测",
    check:"隔日盲测",similar:"同类新题",variation:"点差变式"})[mode];
  const isTransfer=mode=>mode==="august_check" || mode==="august_fresh";
  const count=n=>Math.abs(n).toLocaleString("zh-CN");
  const link=(act,text,primary=false,disable=false)=>`<button type="button" data-ct="${act}" class="${primary?"ct-primary":""}" ${disable?"disabled":""}>${text}</button>`;
  let dialog,body,foot,felt,scopeIds=[],focus=null,state=null,request=null;
  let lastCard=null,lastPick=null;
  const byAction=o=>JSON.stringify([o.mjai_type,o.pai,(o.consumed||[]).slice().sort()]);
  const canVary=p=>{
    const r=p?.replay, init=r?.init_state, last=Number(r?.game_mode==="4p-red-half");
    return !!init && r.ruleset==="mjsoul" && [3,4].includes(p.board?.seat_ranks?.[0]) &&
      (init.round_wind===last && init.oya===3 || init.round_wind===last+1);
  };
  function sourcePick(p,pick){
    const actual=p.all_legal?.find(o=>o.is_actual);
    if(actual && p.diagnoses?.[pick.action_idx]?.grade==="ok" &&
        p.diagnoses?.[actual.action_idx]?.grade==="bad")return actual;
    return pick;
  }
  function card(p,pick){
    const el=id("pzCoach");
    if(!el || (lastCard===p && lastPick===pick))return;
    lastCard=p;lastPick=pick;
    const panel=MoveDiagnosis.render(p,pick);
    el.hidden=!panel;
    el.innerHTML=panel;
    el.onclick=null;
    if(!panel || !p.puzzle_id || p.replay?.ruleset!=="mjsoul")return;
    const chosen=sourcePick(p,pick), why=p.diagnoses?.[chosen.action_idx];
    const fresh=why && why.grade!=="ok" && supported.has(why.topic);
    if(!fresh && !canVary(p))return;
    el.insertAdjacentHTML("beforeend",`<div class="ct-follow">
      ${fresh?link("similar","练同类新题"):""}${canVary(p)?link("variation","换点差再打"):""}</div>`);
    el.onclick=e=>{
      const mode=e.target.closest("[data-ct]")?.dataset.ct;
      if(!mode || p!==lastCard || pick!==lastPick)return;
      const item=p._study?.item;
      // A corrected review question still trains the original mistake.
      const anchor=item
        ? {entry_id:item.entry_id,key:item.key,action_idx:chosen.action_idx,action_label:chosen.label}
        : {puzzle_id:p.puzzle_id,action_idx:chosen.action_idx};
      begin({home:false});
      start({mode,...anchor});
    };
  }

  function scope(games,topic){
    scopeIds=games.map(x=>x.entry.id);
    focus=topic;
  }
  function mount(){
    if(dialog)return;
    dialog=id("coachDialog"); body=id("coachBody"); foot=id("coachFoot"); felt=id("coachFelt");
    mountTableStage("coachFelt","ct");
    initHandHoverHighlight("ctHumanHand","coachFelt");
    dialog.onclick=click;
    dialog.oninput=e=>{
      if(!state?.jade || !state.round || state.frozen)return;
      if(e.target.id==="jMark")state.marks[state.index]=e.target.checked;
      if(e.target.id==="jWhy")state.notes[state.index]=e.target.value;
    };
    dialog.oncancel=e=>{e.preventDefault();close();};
    dialog.onchange=e=>{
      if(e.target.closest(".dr-select"))compare(Number(e.target.value));
      if(e.target.id==="ctFocus")renderHome(e.target.value);
    };
    window.addEventListener("beforeunload",e=>{
      if(unsubmitted()){e.preventDefault();e.returnValue=true;}
    });
    window.addEventListener("pagehide",()=>cancelDraft(state));
  }
  function begin(options){
    mount();
    state={bag:new Map(),...options,profiles:[],history:[],errors:[]};
    if(!dialog.open)dialog.showModal();
  }
  function unsubmitted(){
    return !!(state?.round && !state.results && (state.picks.some(x=>x!=null) ||
      state.jade && (state.marks.some(Boolean) || state.notes.some(Boolean))));
  }
  function canLeave(){
    return !state?.saving && (!unsubmitted() || confirm("本组尚未交卷，退出将放弃本组答案。确定退出吗？"));
  }
  function close(){
    if(!state || !canLeave())return;
    stop();
    if((state.august||state.jade||state.hub) && ["#training","#august","#jade14"].includes(window.location?.hash)){
      window.history.replaceState(window.history.state,"",window.location.pathname+window.location.search);
    }
    const onClose=state.pairOptions?.onClose;
    state=null;
    dialog.close();
    onClose?.();
  }
  function stop(keep=null){
    state?.loadingStats?.abort();
    CoachRollout.stop();
    if(state?.draft && state.draft!==keep)cancelDraft(state);
    request?.abort();
    request=null;
  }
  function frame(text,wide=false){
    id("coachTitle").textContent=text;
    dialog.classList.toggle("ct-wide",wide);
    dialog.classList.toggle("j-mode",!!state.jade||!!state.hub);
    dialog.classList.toggle("th-open",false);
    const label=dialog.querySelector(".ct-header small");
    if(label)label.textContent="MIAI C · 专项训练";
    felt.hidden=!wide;
    body.scrollTop=0;
    body.innerHTML=foot.innerHTML="";
    dialog.querySelector('[data-ct="close"]').disabled=!!state.saving;
  }
  function busy(text,desc,progress=""){
    frame(text);
    body.innerHTML=`<div class="ct-busy" role="status"><i></i><b>${esc(desc)}</b>
      <span id="ctProgress">${esc(progress)}</span></div>`;
    foot.innerHTML=link("close","关闭");
  }
  async function post(path,data,timeout=70000,controller=new AbortController()){
    if(path!=="prepare")request=controller;
    const timer=setTimeout(()=>controller.abort(),timeout);
    try{
      const r=await fetch("/api/coach/"+path,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify(data),signal:controller.signal});
      const response=await r.json().catch(()=>null);
      if(!r.ok || !response){
        const ex=Error(typeof response?.detail==="string"?response.detail:"本机未返回完整训练数据，请重试。");
        ex.expired=r.status===410;
        ex.delay=r.status===428;
        throw ex;
      }
      return response;
    }catch(err){
      if(controller.signal.aborted)throw Error("本机计算超时，请稍后再试。");
      if(err instanceof TypeError)throw Error("无法连接喵之一手，请确认本机服务正在运行。");
      throw err;
    }finally{
      clearTimeout(timer);
      if(request===controller)request=null;
    }
  }
  function homeFailure(message,retry){
    frame("暂时无法训练");
    body.innerHTML=`<p class="ct-alert" role="alert">${esc(message)}</p>`;
    const back=state.home && state.profiles.length;
    foot.innerHTML=(state.jade && state.params?link("jhome",JadeTraining.backLabel(state)):state.august && state.params?link("catalog",JadeTraining.backLabel(state)||"返回训练"):
      link(back?"back":"close",back?"返回诊断":"关闭"))+link("retry","再试一次",true);
    state.retry=retry;
  }
  // Plan and lesson records keep their original identities. Reopen the same
  // tab on return, but re-read both sets of grades after every submission.
  async function training(view=0,day=0,context=TrainingHub.session()){
    if(!canLeave())return;
    stop();
    begin({home:false,hub:true,view,day,context});
    const s=state;
    busy("训练","正在核对原谱与训练记录");
    // An older Python service may still be finishing a game while serving
    // the new static files. Its fixed plan must never overwrite adaptive packs.
    if(/^v5\.[0-7]\./.test(id("brandVer")?.textContent||"")){
      frame("训练已升级");
      body.innerHTML='<p class="ct-alert">这个窗口仍连接旧版服务。请双击桌面「喵之一手」，在 v5.8.0 或更新版本继续动态训练。已交卷的记录会保留。</p>';
      foot.innerHTML=link("close","关闭");
      return;
    }
    const controller=new AbortController();
    const [plan,course]=await Promise.allSettled(["jade","august"].map(path=>post(path,{},25000,controller)));
    if(s!==state)return;
    s.menu=plan.value?.days?.length===14?plan.value:null;
    s.course=course.value?.units?.length?course.value:null;
    s.planError=plan.reason?.message;
    s.courseError=s.course?"":(course.reason?.message||"暂时无法核对六项原题。");
    s.units=s.course?.units||[];
    if(!s.menu&&!s.course)return homeFailure(s.planError||s.courseError,()=>training(view,day,context));
    if(!s.menu&&view===0)s.view=1;
    s.day=day||Math.ceil((s.menu?.next||28)/2);
    hubMenu(s);
    loadStats(s);
  }
  function august(key=""){return training(1,0,TrainingHub.session(key));}
  function jade(view=0,day=0){return training(view,day);}
  function returnHub(s,view=s.view??1){
    return training(view,s.day||0,s.context||TrainingHub.session(s.params?.unit));
  }
  function hubMenu(s,keep=false){
    const y=keep?body.scrollTop:0;
    const key=document.activeElement?.dataset?.ct;
    const opened=keep?Array.from(body.querySelectorAll?.("details")||[],d=>d.open):[];
    frame("训练");
    dialog.classList.toggle("th-open",true);
    const label=dialog.querySelector(".ct-header small");
    if(label)label.textContent="本机玩家 · 玉南";
    body.innerHTML=TrainingHub.render(s);
    const practice=s.view===1&&TrainingHub.exercise(s,TrainingHub.data(s).focus.k);
    const main=practice||(s.menu?JadeTraining.mainAction(s):["threload","重新核对"]);
    foot.innerHTML=(s.view===1&&s.menu&&practice?link("jview-0","返回两周计划"):
      '<span class="th-note">'+(s.view===0?"加练不影响两周进度":s.view===1?"Miai C 仅在本机评分":"实战与训练分别统计")+'</span>')+link(...main,true);
    body.querySelectorAll?.("details").forEach((d,i)=>d.open=!!opened[i]);
    if(key&&/^[\w-]+$/.test(key))body.querySelector?.('[data-ct="'+key+'"]')?.focus({preventScroll:true});
    body.scrollTop=y;
  }
  async function loadStats(s,force=false){
    const c=s.context;
    if(!force&&(c.reports.has(c.size)||s.view===2||s.view===0&&s.menu?.adaptive))return;
    s.loadingStats?.abort();
    const ctrl=s.loadingStats=new AbortController();
    const timer=setTimeout(()=>ctrl.abort(),18000);
    c.failed=false;
    try{
      const data=await TrainingHub.report(c,ctrl.signal);
      if(s!==state||ctrl!==s.loadingStats)return;
      c.reports.set(c.size,data);
    }catch(e){
      if(s!==state||ctrl!==s.loadingStats)return;
      c.failed=true;
    }finally{clearTimeout(timer);}
    s.loadingStats=null;
    if(s.view!==2)hubMenu(s,true);
  }
  function jadeStart(params){
    if(!canLeave())return;
    const {view,day,menu,context}=state;
    stop();
    begin({home:false,jade:true,view,day:params.step?Math.ceil(params.step/2):day,menu,context});
    return start({mode:"jade",...params});
  }
  function lessonStart(s,params){
    stop();
    begin({home:false,august:true,units:s.units,view:s.view,day:s.day,context:s.context});
    return start(params);
  }
  function hubClick(s,act,num,i){
    if(act==="today"){
      if(msJob||pzLoading)return showToast("请先结束当前牌谱队列或等待题面加载。");
      const deck=s.menu?.daily?.[num]?.items;
      if(num!=="local"&&!deck?.length)return;
      close();
      return num==="local"?PracticeBook.nextDue():ReviewDesk.today(deck);
    }
    if(act==="jfocus")return jadeStart({kind:"focus",topic:num});
    const c=s.context;
    if(act==="threload")return training(s.view,s.day,{...TrainingHub.session(c.selected),size:c.size,metric:c.metric});
    if(!s.units)return;
    if(act==="jview"){
      s.view=i;
      hubMenu(s);
      if(!s.loadingStats&&!c.failed)loadStats(s);
      return;
    }
    if(act==="thweak"){
      c.selected="";c.metric="first";s.view=1;
      if(s.menu?.adaptive)c.size=200;
      hubMenu(s);
      return loadStats(s);
    }
    if(act==="thday"||act==="jday"){s.view=0;s.day=i;return hubMenu(s);}
    if(act==="thsize"||act==="threfresh"){
      s.loadingStats?.abort();s.loadingStats=null;
      if(act==="thsize"){c.size=i;c.selected="";}
      else{c.reports.clear();c.scope=null;}
      c.failed=false;hubMenu(s);return loadStats(s);
    }
    if(act==="thmetric"){c.metric=num;c.selected="";return hubMenu(s);}
    if(act==="thfocus"){
      const wasWeak=s.view===1;
      c.selected=num;s.view=1;hubMenu(s,wasWeak);
      if(!s.loadingStats&&!c.failed)loadStats(s);
      if(window.matchMedia?.("(max-width:760px)").matches)
        body.querySelector(".th-detail")?.scrollIntoView({block:"nearest"});
      return;
    }
    if(act==="thexample"){
      const x=TrainingHub.data(s).cases[i];
      if(x?.stamp)return SequenceReview.openEvent(x.entry_id,x.seat,x.hand,x.event,x.stamp);
      return;
    }
    if(act==="jplan"||act==="jread")return jadeStart({kind:act.slice(1),step:i});
    if(act==="jextra")return jadeStart({kind:"extra",topic:num});
    if(act==="jreview")return jadeStart({kind:"review"});
    if(act==="blind")return lessonStart(s,{mode:"august_check"});
    if(["unit","redo","fresh"].includes(act)){
      const u=s.units[i];
      if(!u?.available)return;
      return lessonStart(s,act==="fresh"?{mode:"august_fresh",unit:u.id}:{mode:"august",unit:u.id,review:act==="redo"});
    }
  }
  async function augustFresh(unit){
    if(!canLeave())return;
    return lessonStart({view:1,context:TrainingHub.session(unit)},{mode:"august_fresh",unit});
  }
  async function open(previous=null){
    begin({home:true,ids:[...new Set(previous?.ids||scopeIds)],focus:previous?.focus||focus||"all",
      filter:previous?.filter,bag:previous?.bag||new Map(),cached:0});
    const s=state;
    busy("实战诊断","按默认视角核对本机诊断记录","检查原谱、座位与 Miai C 评分版本");
    const ready=new Map();
    for(let i=0;i<s.ids.length;i+=256){
      const entry_ids=s.ids.slice(i,i+256);
      // If the batched read fails the ordinary single-match route still
      // checks the local cache, and reports any error at the right match.
      const page=await post("profiles",{entry_ids}).catch(()=>null);
      if(state!==s)return;
      for(const p of page?.profiles||[])ready.set(p.entry_id,p);
    }
    s.profiles=s.ids.filter(key=>ready.has(key)).map(key=>ready.get(key));
    s.cached=s.profiles.length;
    if(s.cached<s.ids.length)
      busy("实战诊断","核对原局选择与 Miai C 的完整候选","完成一场就保存在本机，可随时关闭");
    let offered=false;
    for(const [i,entry_id] of s.ids.entries()){
      if(ready.has(entry_id))continue;
      id("ctProgress").textContent=`已完成 ${s.profiles.length} / ${s.ids.length} 场 · 正在核对第 ${i+1} 场 · 关闭后可接续`;
      if(s.profiles.length && !offered){
        foot.innerHTML=link("partial","先看已完成的诊断",true)+link("close","关闭");
        offered=true;
      }
      try{
        const p=await post("profile",{entry_id});
        if(state!==s || s.partial)return;
        s.profiles.push({...p,entry_id});
      }catch(e){
        if(state!==s || s.partial)return;
        s.errors.push(`第 ${i+1} 场 · ${e.message}`);
      }
    }
    if(!s.profiles.length)return homeFailure(s.errors[0]||"当前范围没有可分析的牌谱。",()=>open(s));
    showProfiles(s);
  }
  function showProfiles(s){
    const order=new Map(s.ids.map((key,i)=>[key,i]));
    s.profiles.sort((a,b)=>order.get(a.entry_id)-order.get(b.entry_id));
    s.history=s.profiles.flatMap(p=>p.stats);
    const filter=s.filter;
    renderHome(filter && s.profiles.some(p=>p.items.some(x=>x.topic===filter))?filter:"all");
  }
  function summary(rows,mode){
    const sum=field=>rows.filter(x=>x.mode===mode).reduce((a,x)=>a+x[field],0);
    return `<div><span>${title(mode)} · 今日 ${sum("today")} 题</span>
      <b>${sum("n")?"累计 "+sum("good")+" / "+sum("n")+" 妙手":"尚未交卷"}</b></div>`;
  }
  function transferRows(history){
    const map=new Map();
    for(const x of history){
      if(!x.focus || !["similar","check"].includes(x.mode))continue;
      const multi=["call_method","call_both"].includes(x.focus);
      const name=multi?"多种鸣法与跳过":x.label;
      if(!name)continue;
      if(!map.has(name))map.set(name,{name,similar:{n:0,good:0},check:{n:0,good:0}});
      const row=map.get(name)[x.mode];
      row.n+=x.n;row.good+=x.good;
    }
    return [...map.values()].sort((a,b)=>b.check.n-a.check.n || b.similar.n-a.similar.n);
  }
  function transferReport(history){
    const rows=transferRows(history);
    if(!rows.length)return "";
    const cell=r=>r.n?r.good+" / "+r.n:"—";
    return `<table class="ct-progress"><caption>同一判断的妙手数 / 作答数</caption>
      <thead><tr><th>所练判断</th><th>同类新题</th><th>隔日盲测</th></tr></thead>
      <tbody>${rows.map(x=>`<tr><th scope="row">${esc(x.name)}</th>
        <td>${cell(x.similar)}</td><td>${cell(x.check)}</td></tr>`).join("")}</tbody></table>
      <p class="ct-caption">这里只对照匹配到具体判断的题。题目难度不同，少量答对还不能说明已经掌握。</p>`;
  }
  function groups(profiles,focus){
    const map=new Map();
    for(const p of profiles)for(const it of p.items){
      const k=it.topic+"/"+it.code;
      if(!map.has(k))map.set(k,{topic:it.topic,code:it.code,label:it.label,loss:0,sources:[],hands:new Set()});
      const row=map.get(k);
      row.loss+=it.gap;
      row.hands.add(p.entry_id+"/"+it.hand);
      row.sources.push({...it,entry_id:p.entry_id});
    }
    return [...map.values()].sort((a,b)=>Number(b.topic===focus)-Number(a.topic===focus) ||
      b.hands.size-a.hands.size || b.loss-a.loss);
  }
  function renderHome(filter){
    const s=state;
    frame("实战诊断");
    const all=groups(s.profiles,s.focus);
    s.filter=filter;
    s.rows=all.filter(t=>filter==="all" || t.topic===filter);
    const total=s.profiles.reduce((a,p)=>a+p.items.length,0);
    const topics=[...new Set(all.map(t=>t.topic))];
    const late=s.profiles.reduce((n,p)=>n+p.late,0);
    const hands=s.profiles.reduce((n,p)=>n+p.late_hands,0);
    const due=s.profiles.flatMap(p=>p.due.filter(x=>p.items.some(it=>it.key===x.key))
      .map(x=>({...x,entry_id:p.entry_id})));
    s.due=due;
    const filters=["all",...topics].map(x=>`<option value="${x}" ${x===filter?"selected":""}>${x==="all"?"全部分类":StudyPlan.labels[x]}</option>`).join("");
    body.innerHTML=`<div class="ct-subhead"><b>${s.profiles.length} 场 · ${total} 次恶手</b>
      <select id="ctFocus" aria-label="诊断类型">${filters}</select></div>
      <p class="ct-caption">已核对 ${s.profiles.length} / ${s.ids.length} 场，复用 ${s.cached} 场本机诊断。${s.partial?"未核对的牌谱暂不计入统计。":""}</p>
      ${s.errors.length?`<p role="alert" class="ct-alert">${s.errors.slice(0,3).map(esc).join("<br>")}${s.errors.length>3?`<br>共 ${s.errors.length} 场未能核对。`:""}</p>`:""}
      <section class="ct-late"><div><strong>末局点差变式</strong>
        <p>${late?`${hands} 个小局 · ${late} 次可选决策。每组 3 题，含原点差。`:"暂无末局三四位相距 8,000 点以内的决策。也可从「今日训练 → 南四避四」答后训练。"}</p></div>
        ${link("late","练 3 题",true,!late)}</section>
      ${due.length?`<div class="ct-late ct-check"><div><strong>隔日盲测</strong><p>换一手没练过的牌，检验之前练过的判断。交卷后显示匹配条件。</p></div>${link("check","开始盲测",true)}</div>`:""}
      <p class="ct-caption">每手只归一类。优先列出推荐类型，再按涉及的小局数排列。选择一项练习相似的新牌姿。</p>
      <div class="ct-rows">${s.rows.map((t,i)=>`<div class="ct-row">
        <div><small>${StudyPlan.labels[t.topic]}${t.topic===s.focus?" · 建议先练":""}</small>
        <strong>${esc(t.label)}</strong></div><span>${t.sources.length} 次 · ${t.hands.size} 小局</span>
        ${supported.has(t.topic)?link("train-"+i,"同类新题"):"<span>复习原题</span>"}</div>`).join("")||
        '<p class="ct-caption">当前范围没有该类恶手。</p>'}</div>
      <h3 id="ctHistory" tabindex="-1">专项成绩</h3>
      <div class="ct-summary">${summary(s.history,"similar")}${summary(s.history,"check")}${summary(s.history,"variation")}</div>
      ${transferReport(s.history)}
      <p class="ct-caption">仅统计从当前牌谱发起并已交卷的专项练习。练到对应的细分判断后，次日起可用新牌姿盲测。点差变式含同一手牌的多次判断。三者均不计入原题复习分。</p>`;
    foot.innerHTML=link("refresh",s.partial?"继续分析":s.errors.length?"重试未完成场次":"刷新诊断")+link("stats","专项成绩")+link("close","返回牌谱");
  }
  function draw(s,name,items,consume=true){
    const key=x=>x.key||x.entry_id;
    const current=new Map(items.map(x=>[key(x),x]));
    let bag=(s.bag.get(name)||[]).map(x=>current.get(key(x))).filter(Boolean);
    if(!bag.length){
      bag=items.slice().sort((a,b)=>(b.gap||0)-(a.gap||0));
    }
    if(!consume)return bag[0];
    s.bag.set(name,bag);
    return bag.shift();
  }
  function nextParams(s,consume,mode=s.params.mode){
    if(!s.home)return s.params;
    if(mode==="similar"){
      const row=s.anchorRow, it=draw(s,row.topic+"/"+row.code,row.sources,consume);
      return {mode,entry_id:it.entry_id,key:it.key};
    }
    const entry=draw(s,"late",s.profiles.filter(p=>p.late),consume);
    return {mode,entry_id:entry.entry_id};
  }

  // Never request a next set by default. During review the browser gets
  // only a ready flag. The normal "again" action retrieves the blind cards.
  function draftButton(s){
    if(state!==s || !s?.results)return;
    const button=foot.querySelector('[data-ct="prepare"]');
    if(!button)return;
    const status=s.draft?.status;
    button.textContent=status==="waiting"?"等待空闲 · 取消":status==="pending"?"预备中 · 取消":status==="ready"?"已备好 · 取消":
      status==="failed"?"未备好 · 重试":"预备下一组";
    button.title=s.draft?.error || (status==="waiting"?"Miai C 正在处理其他任务，空闲后自动预备。点击再练可直接出题。":
      status==="ready"?"点击再练即可开始，预备题保留 10 分钟":
      "在本机提前计算一组，不展示牌面、不计成绩。也可以直接再练。");
    button.setAttribute("aria-live","polite");
    button.dataset.status=status||"";
  }
  function release(key){
    fetch("/api/coach/discard",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify(key),keepalive:true}).catch(()=>{});
  }
  function cancelDraft(s){
    const d=s?.draft;
    if(!d)return;
    s.draft=null;
    clearTimeout(d.timer);
    d.resume?.();
    d.controller.abort();
    if(d.status!=="failed")release(d.key);
    draftButton(s);
  }
  async function prepareWhenIdle(s,d){
    const until=Date.now()+60000;
    while(s.draft===d){
      const result=await post("prepare",{...d.key,params:d.params},60000,d.controller);
      if(s.draft!==d)return false;
      if(result.ready){
        d.status="ready";
        d.timer=setTimeout(()=>{if(s.draft===d)cancelDraft(s);},result.expires_in*1000);
        draftButton(s);
        return true;
      }
      if(!result.busy)throw Error("未能预备下一组。");
      if(!s.results)return false; // Already clicked again. Start normally now.
      if(Date.now()>=until)throw Error("Miai C 仍在忙，请直接再练或稍后重试。");
      d.status="waiting";
      draftButton(s);
      await new Promise(resolve=>{d.resume=resolve;d.timer=setTimeout(resolve,1500);});
      d.resume=null;
      if(s.draft!==d || !s.results)return false;
      d.status="pending";
      draftButton(s);
    }
    return false;
  }
  function prepare(s){
    if(!s?.results || s.august || s.params.mode==="check")return;
    if(s.draft && s.draft.status!=="failed")return cancelDraft(s);
    const nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("");
    const key={token:s.round.token,nonce};
    const d=s.draft={key,params:nextParams(s,false),controller:new AbortController(),status:"pending"};
    draftButton(s);
    d.promise=prepareWhenIdle(s,d).catch(error=>{
      if(s.draft===d){
        d.status="failed";
        d.error=error.message;
        release(d.key);
        draftButton(s);
      }
      return false;
    });
  }
  async function start(params,draft=null){
    const s=state;
    if(draft && (draft.status==="waiting" || JSON.stringify(draft.params)!==JSON.stringify(params)))draft=null;
    stop(draft);
    s.params=params;s.round=null;s.results=null;s.index=0;s.picks=[];s.frozen=false;
    const similar=params.mode!=="variation";
    if(s.jade)busy(title("jade"),"正在核对 Miai C 的首选和候选权重","原局只展示当巡可见信息");
    else if(isTransfer(params.mode))busy(title(params.mode),"Miai C 正在挑选两道独立的新题",
      "只选满足课程条件的牌局。题量不足时保留待测资格。");
    else if(s.august)busy(title(params.mode),"正在还原牌桌，核对 Miai C 评分",params.review?"错题重练":"整组交卷后查看原局和讲解");
    else busy(title(params.mode),similar?"Miai C 正在生成同类新局面":"保持牌姿，重新核对不同点差下的合法动作",
      similar?"匹配威胁、向听和巡目，每题独立判断。题量不足时会减少题数。":"三题全部选完后再对照");
    try{
      let round;
      if(draft){
        const ready=await draft.promise;
        if(state!==s || s.draft!==draft)return;
        clearTimeout(draft.timer);
        if(ready){
          try{round=await post("claim",{...draft.key,params});}
          catch(e){if(!e.expired)throw e;}
        }
        if(state!==s)return;
        s.draft=null;
      }
      if(isTransfer(params.mode)){
        round=await post("august/transfer",params.mode==="august_check"?{check:true}:
          {unit:params.unit,postpone:params.postpone});
        if(round.mode!==params.mode || round.questions?.length!==2)throw Error("未找到两道符合条件的新题，请重新抽取。");
      }
      else if(s.jade)round=await post("jade/start",params);
      else if(s.august)round=await post("august/start",{unit:params.unit,review:params.review,postpone:params.postpone});
      else if(!round)round=await post("start",params);
      if(state!==s)return;
      if(!round.questions?.length)throw Error("本组暂时无题，请返回专项选择其他课题。");
      s.round=round;
      s.thoughts=null;
      s.picks=Array(round.questions.length).fill(null);
      if(s.jade){
        s.marks=s.picks.map(()=>false);s.notes=s.picks.map(()=>"");
        if(round.results){s.picks=round.picks;s.results=round.results;s.frozen=true;}
      }
      display();
    }catch(e){
      if(state===s && s.august && e.delay && !params.postpone){
        return confirm(e.message)?start({...params,postpone:true}):returnHub(s);
      }
      if(state===s)homeFailure(e.message,()=>start(params));
    }
  }

  function modeText(q){
    const east=q.game_mode==="4p-red-east";
    const overtime=q.board.round_label.startsWith(east?"南":"西");
    return (east?"东风战":"半庄")+(overtime?"延长":"");
  }
  function pair(round,pairOptions={}){
    if(!canLeave())return;
    stop();
    begin({home:false,pair:true,pairOptions,params:{mode:"pair"},round,index:0,
      picks:Array(round.questions.length).fill(null),frozen:false});
    display();
  }
  async function nextPair(s){
    if(!s.results||!s.pairOptions.next||s.loading)return;
    s.loading=true;
    stop();
    const c=request=new AbortController();
    const timeout=setTimeout(()=>c.abort(),70000);
    pairFooter(s);
    try{
      const round=await s.pairOptions.next(c.signal);
      if(state===s)pair(round,s.pairOptions);
    }catch(err){
      if(state!==s)return;
      s.loading=false;
      pairFooter(s);
      const alert=id("ctPairError");
      alert.hidden=false;
      alert.textContent=c.signal.aborted?"本机复核超时，请重试。":err.message;
      alert.scrollIntoView({block:"nearest"});
    }finally{
      clearTimeout(timeout);
      if(request===c)request=null;
    }
  }
  function pairFooter(s){
    const opts=s.pairOptions;
    body.querySelectorAll?.(".ct-pair button").forEach(b=>b.disabled=!!s.loading);
    foot.innerHTML=link("close",opts.fromMenu?"返回专项":"返回实战报告",!opts.next)+
      (opts.next?link("nextpair",s.loading?"正在复核…":"再练一组",true,!!s.loading):"");
  }
  function pairLesson(r){
    const p=r.pair, gap=p.gap.toFixed(3);
    const linkable=p.entry_id&&p.stamp&&Number.isInteger(p.hand)&&Number.isInteger(p.event);
    const label=p.label?esc(p.label)+" · ":"";
    const role=p.issue==null?"":p.issue?"实战分歧":"实战首选";
    return `<div class="aug-lesson aug-reveal ct-pair">
      <h3>${label}第 ${esc(p.turn)} 巡　${role}</h3>
      <p>实战　${esc(p.actual)}</p>
      <small>与首选的训练差　实战 ${gap} · 本次 ${r.gap.toFixed(3)}</small>
      <p class="aug-tip">${esc(p.tip)}</p>
      <small>${esc(p.at)} · 差值越小越接近首选，不代表点数。</small>
      ${linkable?`<div>${link("original","原谱重打此巡")}${link("whole","从头重打本局")}</div>`:""}
    </div><div id="ctPairError" role="alert" class="ct-alert" hidden></div>`;
  }
  function southVariation(round){
    if(!canLeave())return;
    stop();
    begin({home:false,south:true,params:{mode:"variation"},round,index:0,
      picks:Array(round.questions.length).fill(null),frozen:false});
    display();
  }
  function margin(board,rival){
    const rank=board.seat_ranks[0], target=rival??board.seat_ranks.indexOf(7-rank);
    const d=board.scores[0]-board.scores[target];
    return rank+"位 · "+(d===0?"同点":(d>0?"领先":"落后")+count(d));
  }
  function tiles(q,chosen,result){
    const b=q.board;
    renderSharedTable("ct",b,q.shanten,q.waits,q.at_furiten,q.actions.some(o=>o.mjai_type==="hora"));
    const best=result?.all_legal[0], tagged=new Set();
    id("ctHumanHand").innerHTML=b.human_hand.map((pai,i)=>{
      const pos=q.actions.findIndex(o=>o.mjai_type==="dahai" && o.pai===pai);
      const marked=o=>o?.pai===pai && (o.mjai_type==="dahai" ||
        state.jade && o.mjai_type==="reach") && !tagged.has(pai);
      const picked=marked(chosen), top=marked(best);
      tagged.add(pai);
      let cls=b.has_drawn_gap && i===b.human_hand.length-1?"drawn-gap ":"";
      const active=pos>=0 && !result && !state.frozen;
      if(active)cls+="playable ";
      if(picked||top)cls+="hint-pick ";
      const tile=tileHtmlForBoard(pai,b.dora_tiles,"lg",cls);
      const tag=state.jade?JadeTraining.actionTag(picked&&chosen,top&&best):
        picked||top?`<span class="tile-opt-tag ${top?"best":""}">${top?"★ ":""}${picked?"我":""}</span>`:"";
      return active?`<button class="hand-slot ct-tile" data-ct="pick-${pos}" aria-label="${move(q.actions[pos])}" aria-pressed="${picked&&chosen.mjai_type==='dahai'}">${tag}${tile}</button>`
        :`<div class="hand-slot">${tag}${tile}</div>`;
    }).join("");
    rescaleTableStage(felt);
  }

  function tabs(){
    const s=state;
    return `<nav class="ct-tabs" aria-label="题号">${s.picks.map((x,i)=>{
      const label=s.results?grade[s.results[i].grade]:x==null?"待答":"已选";
      const tone=s.results?s.results[i].grade:"";
      return `<button class="ct-${tone}" aria-pressed="${i===s.index}" data-ct="tab-${i}">${i+1} · ${label}</button>`;
    }).join("")}</nav>`;
  }

  function contrast(rows){
    const head=rows.map(r=>byAction(r.all_legal[0]));
    const good=rows.map(r=>new Set(r.all_legal.filter(o=>r.all_legal[0].q-o.q<Q_BEST_MAX).map(byAction)));
    if(new Set(head).size===1)return "三组首选相同。点差变化时，也有值得坚持的打法。";
    if([...good[0]].some(k=>good.every(set=>set.has(k))))
      return "首选有变化，但存在三组都算妙手的打法。";
    if(good.some((a,i)=>good.slice(i+1).some(b=>![...a].some(k=>b.has(k)))))
      return "有两组的妙手完全不同。回看两组点差下各自的评价差。";
    return "三组没有共同的妙手，部分局面仍有多种选择。";
  }
  function resultsTable(s){
    const variation=s.params.mode==="variation";
    const summary=s.results.map((r,i)=>{
      const row=variation?margin(s.round.questions[i].board,s.round.rival):"第 "+(i+1)+" 题";
      const picked=r.all_legal.find(x=>x.action_idx===r.chosen);
      return `<button class="ct-comprow" data-ct="tab-${i}" aria-pressed="${i===s.index}">
        <span>${row}${r.variation?.original?"<small>原点差</small>":""}</span>
        <span class="ct-${r.grade}">${move(picked)}</span><span>${move(r.all_legal[0])}</span></button>`;
    });
    const head=s.south?"与"+["自己","下家","对家","上家"][s.round.rival]+"点差":variation?"点差":"题号";
    return `<div class="ct-comp"><div class="ct-comprow"><span>${head}</span><span>我的选择</span><span>模型首选</span></div>
      ${summary.join("")}</div>`+(variation?`<p class="ct-caption">${contrast(s.results)} 变式仅比较给定局面，不推断固定的攻守分界。</p>`:"");
  }
  function across(rows,action){
    const key=byAction(action);
    return rows.map(r=>{
      const o=r.all_legal.find(o=>byAction(o)===key);
      return o?r.all_legal[0].q-o.q:null;
    });
  }
  function compare(other){
    const s=state;
    if(!s?.results)return;
    const r=s.results[s.index];
    const pick=r.all_legal.find(x=>x.action_idx===r.chosen);
    const pz={...r,board:s.round.questions[s.index].board};
    const view=decisionReview.compare(pz,pick,other);
    if(!view)return;
    decisionReview.mountDetail(id("ctEvidence"),view);
    if(r.variation){
      const keys=[view.best,view.other];
      const head=keys.map(o=>`<span>${move(o)}</span>`).join("");
      const gaps=keys.map(o=>across(s.results,o));
      const rows=s.results.map((_,i)=>{
        const cells=gaps.map(list=>{
          const x=list[i];
          return x===null?"<span>—</span>":`<span class="ct-${x<Q_BEST_MAX?"ok":x>=Q_BAD_MIN?"bad":"mid"}">${esc(decisionReview.gapText(x))}</span>`;
        }).join("");
        return `<div class="ct-comprow"><span>${margin(s.round.questions[i].board,s.round.rival)}</span>${cells}</div>`;
      });
      id("ctPairs").innerHTML=`<summary>同两种打法在不同点差下的评价差</summary>
        <div class="ct-comp"><div class="ct-comprow"><span>点差</span>${head}</div>${rows.join("")}</div>
        <p>每行按该局面自己的首选计算，越小越好。更换下方对照打法可更新此表。</p>`;
    }
    CoachRollout.mount(id("ctRollout"),s.round.token,s.index,view);
  }
  function augustLesson(r,picked){
    const lesson=r.lesson;
    const actual=r.all_legal.find(o=>o.is_actual || o.label===lesson.actual);
    return `<section class="aug-review" aria-label="本题复盘">
      <p class="aug-source">${esc(lesson.source)}</p>
      <dl class="aug-moves">
        <div><dt>我的选择</dt><dd class="ct-${r.grade}">${move(picked)}</dd></div>
        <div><dt>${r.primary?"Miai C":"历史"} 首选</dt><dd>${move(r.all_legal[0])}</dd></div>
        <div><dt>实战原选</dt><dd>${actual?move(actual):esc(lesson.actual)}</dd></div>
      </dl>
      <p>${esc(lesson.feedback)}</p>
      <div class="aug-lesson">
        <h3>本手讲解 <small>按当巡牌面解读</small></h3>
        <p>${esc(lesson.explain)}</p>
        <p class="aug-tip"><b>下次要领</b> ${esc(lesson.tip)}</p>
      </div>
    </section>`;
  }
  function outcome(s,q,r){
    const picked=r.all_legal.find(x=>x.action_idx===r.chosen);
    const good=s.results.filter(x=>x.grade==="ok").length;
    const extra=r.similar;
    const pro=document.body?.dataset?.detail==="pro";
    body.innerHTML=`<div class="ct-subhead"><b>本组妙手 ${good} / ${s.results.length}</b><span>${s.jade?(s.params.kind==="read"?"回看 · 不计成绩":"本机已保存"):s.august?"按题号查看讲解":"已单独记录"}</span></div>
      ${tabs()}${q.game_mode==="4p-red-east"?`<p class="ct-caption">${modeText(q)} · ${MIAI_MODE_NOTE}</p>`:""}
      ${s.jade&&typeof ReviewLens!=="undefined"?ReviewLens.summary(s.results):""}
      ${typeof ReviewLens!=="undefined"?ReviewLens.button(r,picked):""}
      ${r.transfer?`<div class="aug-lesson aug-reveal">
        <h3>${esc(r.transfer.title)}</h3><p>${esc(r.transfer.facts)}</p>
        <p class="aug-tip">${esc(r.transfer.guide)}</p>
        <small>${s.params.mode==="august_check"?"本次盲测已单独记录":"本课次日起可盲测"} · Miai C 自对局</small>
      </div>`:""}
      ${typeof Thinking!=="undefined"?Thinking.explain(r):""}
      ${r.review_due?`<small class="rv-note">${r.review_saved?"已同步个人复习":"今日已练"} · 下次 ${esc(r.review_due)}</small>`:r.review_error?"<small>计划已保存，个人复习未能同步。</small>":r.review_early?"<small>提前练习，保留原复习日期。</small>":""}
      ${r.jade?JadeTraining.lesson(r,picked):r.lesson?augustLesson(r,picked):resultsTable(s)}
      ${r.pair?pairLesson(r):""}
      <details class="ct-info" data-level ${pro?"open":""}>
      <summary>决策分析 · 候选、牌效与模型权重</summary>
      ${typeof TeacherUI!=="undefined"?TeacherUI.compare(r,picked,s.params.kind==="read"):""}
      ${MoveDiagnosis.render({...r,board:q.board},picked)}
      ${extra?`<details class="ct-info"><summary>${extra.level==="close"?"相近局面":extra.exact?"同一判断":"仅匹配大类"} · 查看匹配条件</summary>
        <p>${esc(extra.note)}</p><p>相同　${esc(extra.matches.join("、")||"决策类型")}</p>
        ${extra.differences.length?`<p>变化　${esc(extra.differences.join("、"))}</p>`:""}</details>`:""}
      ${r.variation?'<details class="ct-info" id="ctPairs" open></details>':""}
      <div class="decision-review"><div id="ctEvidence" class="dr-body"></div></div>
      </details>
      <div id="ctRollout"></div>
      ${s.august||s.south||s.pair||s.jade?"":`<details class="ct-info"><summary>查看${s.params.entry_id?"本场来源":"独立题来源"}的专项成绩</summary>
        <div class="ct-summary">${summary(s.stats,"similar")}${summary(s.stats,"check")}${summary(s.stats,"variation")}</div>
        <p>记录每组第一次交卷。点差变式包含同手牌的多次判断。${s.params.entry_id?"匹配到细分判断的同类新题会安排隔日盲测。":"从个人复习开始练习可安排隔日盲测。"}</p>
      </details>`}`;
    if(typeof ReviewLens!=="undefined") ReviewLens.bind(body,{...r,board:q.board,turn:q.turn},picked);
    if(s.jade){
      const more=s.index<s.results.length-1;
      foot.innerHTML=link("jhome",JadeTraining.backLabel(s))+(more?link("tab-"+(s.index+1),"下一题讲解 →",true):
        link(...JadeTraining.afterPack(s),true));
      compare(r.jade.reference);
      return;
    }
    if(s.august){
      const catalog=link("catalog",JadeTraining.backLabel(s)||"返回训练");
      if(r.transfer){
        foot.innerHTML=catalog+link("more","再练同类新题",true);
      }else{
        const eligible=s.units?.some(u=>u.id===s.params.unit && u.progress);
        foot.innerHTML=catalog+link("again","本课下一组",!eligible)+
          (eligible?link("more","练同类新题",true):"");
      }
      compare();
      return;
    }
    if(s.pair){
      pairFooter(s);
      compare(r.all_legal.find(o=>o.is_actual && o.action_idx!==r.all_legal[0].action_idx)?.action_idx);
      return;
    }
    foot.innerHTML=s.south?link("close","返回南场追分",true):link(s.home?"back":"close",s.home?"返回诊断":"返回原题")+
      (s.params.mode==="check"?"":link("prepare","预备下一组")+
        link("again",s.params.mode==="variation" && !s.home?"再次变式":"再练一组",true));
    if(!s.south)draftButton(s);
    // When the best changes, show its value against the same concrete
    // alternative here. IDs of red-five and kan variants aren't interchangeable.
    const counterpart=s.params.mode==="variation" && r.chosen===r.all_legal[0].action_idx &&
      s.results.map(x=>byAction(x.all_legal[0])).find(k=>k!==byAction(r.all_legal[0]));
    compare(counterpart?r.all_legal.find(o=>byAction(o)===counterpart)?.action_idx:undefined);
  }
  function display(){
    const s=state;
    CoachRollout.stop();
    const q=s.round.questions[s.index], b=q.board, v=s.params.mode==="variation";
    const chosen=q.actions[s.picks[s.index]], result=s.results?.[s.index];
    const heading=s.jade?s.round.title:s.pair?(s.round.title||"玉南实战")+" · 对照盲练":s.south?"南场点差变式":s.params.mode==="august"?s.round.title:title(s.params.mode);
    frame(heading+(result?" · 复盘":s.params.review?" · 错题重练":""),true);
    tiles(q,chosen,result);
    if(result)return outcome(s,q,result);
    const think=typeof Thinking!=="undefined"?Thinking.state(s,q):null;
    const guide=think?Thinking.head(s,q):"";
    const actions=freeActionOrder(q.actions).map(o=>
      `<button class="ct-option" aria-pressed="${o===chosen}" data-ct="pick-${q.actions.indexOf(o)}" ${s.frozen?"disabled":""}>${move(o)}</button>`).join("");
    const discards=q.actions.some(o=>o.mjai_type==="dahai");
    const done=s.picks.every(x=>x!=null)&&!think?.active;
    body.innerHTML=`${tabs()}
      <section class="ct-round"><span>${modeText(q)} · ${esc(b.round_label)} · ${b.honba} 本场 · 第 ${q.turn} 巡</span>
        <strong>${v?margin(b,s.round.rival):b.seat_ranks[0]+"位 · "+count(b.scores[0])+" 点"}</strong>
        ${v?`<span>与${["自己","下家","对家","上家"][s.round.rival??b.seat_ranks.indexOf(7-b.seat_ranks[0])]}比较 · 供托 ${b.kyotaku} 根</span>`:""}</section>
      ${q.game_mode==="4p-red-east"?`<p class="ct-caption">${MIAI_MODE_NOTE}</p>`:""}
      ${s.jade?JadeTraining.recent(q):""}
      <p class="ct-instruction">${s.jade||s.pair?esc(s.round.guide||"分别判断每一局，整组交卷后对照原谱。"):s.south?"只调整你与指定对手的开局点数。牌姿与此前动作相同，逐题判断要不要改变打法。":s.params.mode==="august"?esc(s.round.guide):v?"相同牌姿，只调整第三、四位点数。分别选出当前最合适的打法。":"独立判断新局面。每道题的选择都可以不同。"}
        ${!s.jade && !s.august && !v && s.picks.length<2?"本次只找到一道符合条件的新题。":""}</p>
      ${guide}
      <div class="ct-actions" ${think?.active?"hidden":""}>${think?.active?"":actions}</div>
      <div class="ct-choice" ${think?.active?'style="display:none"':""} aria-live="polite"><small>当前选择</small><strong>${chosen?move(chosen):discards?"点击手牌切牌":"请选择一个动作"}</strong></div>
      ${s.jade?JadeTraining.reason(s):""}
      <p class="ct-caption">${think?.active?"当前是推理步骤，点选后还需要做最终决定。":discards&&actions?"点手牌为普通切牌，特殊动作请用上方按钮。":""}
        ${s.pair||s.jade||s.params.mode==="august"?"交卷前可改选，整组交卷后逐题查看原谱和对照讲解。":"交卷前可改选，整组完成后统一查看答案。成绩与原题复习分开。"}</p>
      <div id="ctError" role="alert" class="ct-alert" hidden></div>`;
    foot.innerHTML=(s.jade?link("jhome",JadeTraining.backLabel(s)):s.august?link("catalog",JadeTraining.backLabel(s)||"返回训练"):link("close","退出本组"))+
      (done?link("submit","整组交卷",true):link("next",think?.active?"请完成分步推理":"确认并下一题",true,!chosen||!!think?.active));
  }

  function jadeSaveError(s,message,expired){
    s.saving=false;
    display();
    const error=id("ctError");
    body.prepend(error);
    error.hidden=false;
    error.textContent=message;
    // Only reissue on a definite expiry. After a lost response the original
    // token is the only one that can be retried without double counting.
    s.canRecover=expired && !s.uncertain && s.params.kind!=="extra";
    if(!expired)s.uncertain=true;
    if(expired){
      const note=s.uncertain?"上次交卷结果未确认，请先返回查看记录。":
        s.canRecover?"可以重新核对本组。牌面和选项完全相同才会恢复，恢复后请自己确认交卷。":
        "加练题为随机抽取，请先留存下方选择和理由，再返回加练。";
      error.textContent=(message||"本组已过期。")+note;
      const list=document.createElement("ol");
      s.round.questions.forEach((q,i)=>{
        const li=document.createElement("li");
        li.textContent=decisionReview.moveName(q.actions[s.picks[i]])+(s.marks[i]?" · 犹豫":"")+
          (s.notes[i]?"　"+s.notes[i]:"");
        list.append(li);
      });
      error.append(list);
    }
    foot.innerHTML=link("jhome",JadeTraining.backLabel(s))+
      (s.canRecover?link("jrecover","核对并恢复答案",true):expired?"":link("submit","重试原答案",true));
  }
  async function recoverJade(s){
    if(!s.canRecover || s.results || !s.frozen)return;
    s.saving=true;
    busy(title("jade"),"正在核对原题和选项");
    foot.innerHTML="";
    try{
      const round=await post("jade/start",s.params);
      if(state!==s)return;
      if(!round.token || round.results || round.mode!=="jade" ||
          JSON.stringify(round.questions)!==JSON.stringify(s.round.questions)){
        jadeSaveError(s,"重新取得的局面或选项发生了变化，没有套用原答案。",true);
        return;
      }
      s.round=round;
      s.thoughtRound=round;
      s.saving=s.frozen=s.canRecover=false;
      display();
      const info=id("ctError");
      body.prepend(info);
      info.hidden=false;
      info.className="j-recovered";
      info.setAttribute("role","status");
      info.textContent="已核对并恢复本组的选择、理由和犹豫标记。尚未交卷，请确认后提交。";
    }catch(e){
      if(state!==s)return;
      jadeSaveError(s,e.message+" ",true);
    }
  }
  async function submit(){
    const s=state;
    if(s.saving || s.results || s.picks.some(x=>x==null))return;
    s.saving=true;s.frozen=true;
    display();
    foot.innerHTML=link("submit",s.jade?"正在保存本组答案…":"正在保存首次答案…",true,true);
    try{
      const d=await post("submit",{token:s.round.token,picks:s.picks,postpone:s.params.postpone,
        ...(typeof Thinking!=="undefined"?Thinking.payload(s):{}),
        ...(s.jade?{marked:s.marks,reasons:s.notes}:{})},25000);
      if(!Array.isArray(d.results) || d.results.length!==s.picks.length)throw Error("答卷未能核对，请重试。");
      if(s.august && d.results.some(r=>isTransfer(s.params.mode)?!r.transfer:!r.lesson))
        throw Error("本组讲解未能加载，请重试。");
      if(s.pair && d.results.some(r=>!r.pair))throw Error("原谱对照未能加载，请重试。");
      if(s.jade && d.results.some(r=>!r.jade))throw Error("未取得完整的题后讲解，请重试。");
      // A second group can start directly from the last explanation. Keep
      // its navigation current until we fetch the complete catalog again.
      if(s.jade && s.params.kind==="plan")s.menu.days[s.day-1].steps[(s.params.step-1)%2].done=true;
      if(s.jade && s.params.kind==="extra"){
        const t=s.menu.topics.find(row=>row.code===s.params.topic);
        t.left=Math.max(0,t.left-d.results.length);
      }
      if(s.august||s.pair||s.jade)s.index=0;
      s.results=d.results;
      s.stats=d.stats;
      const origin=s.profiles.find(p=>p.entry_id===s.params.entry_id);
      if(origin){origin.stats=d.stats;origin.due=d.due;}
      s.history=s.profiles.flatMap(p=>p.stats);
    }catch(e){
      s.saving=false;
      if(s.jade)return jadeSaveError(s,e.expired?"":e.message,e.expired);
      if(s.august && e.delay && !s.params.postpone){
        if(confirm(e.message)){
          s.params.postpone=true;
          return submit();
        }
        s.frozen=false;
        return display();
      }
      display();
      id("ctError").hidden=false;
      id("ctError").textContent=e.message;
      foot.innerHTML=(s.august?link("catalog",JadeTraining.backLabel(s)||"返回训练"):link("close","退出本组"))+
        (e.expired?"":link("submit","重试原答案",true));
      return;
    }
    s.saving=false;
    display();
  }
  function click(e){
    const btn=e.target.closest("button");
    if(!state || !btn || btn.disabled || state.saving || btn.dataset.labOpen)return;
    if(btn.hasAttribute("data-choice"))return compare(Number(btn.dataset.choice));
    const [act,num]=(btn.dataset.ct||"").split("-");
    const s=state, i=Number(num);
    if(act==="close")return close();
    if(act==="retry")return s.retry();
    if(s.hub)return hubClick(s,act,num,i);
    if(act==="jfocus")return jadeStart({kind:"focus",topic:num});
    if(s.jade){
      if(act==="jhome")return returnHub(s);
      if(act==="jrecover")return recoverJade(s);
      if(act==="jcalendar")return returnHub(s,0);
      if(act==="jfinish")return returnHub(s,2);
      if(act==="jplan")return jadeStart({kind:"plan",step:i});
      if(act==="jextra")return jadeStart({kind:"extra",topic:num});
      if(s.results && (act==="joriginal"||act==="jwhole")){
        const x=s.results[s.index].jade;
        CoachRollout.stop();
        return act==="joriginal"?SequenceReview.openEvent(x.entry_id,x.seat,x.hand,x.event,x.stamp)
          :SequenceReview.openHand(x.entry_id,x.seat,x.hand,null,x.stamp);
      }
    }
    if(s.pair&&s.results){
      if(act==="nextpair")return nextPair(s);
      if(act==="original"||act==="whole"){
        const p=s.results[s.index].pair;
        if(s.loading||!p?.entry_id||!p.stamp)return;
        CoachRollout.stop();
        return act==="original"?SequenceReview.openEvent(p.entry_id,p.seat,p.hand,p.event,p.stamp)
          :SequenceReview.openHand(p.entry_id,p.seat,p.hand,null,p.stamp);
      }
    }
    if(s.august){
      if(act==="catalog")return returnHub(s);
      if(act==="more" && s.results){
        return start({mode:"august_fresh",unit:s.results[s.index].transfer?.unit||s.params.unit});
      }
      if(act==="again" && s.results)return start({mode:"august",unit:s.params.unit,review:false});
    }
    if(act==="back"){
      stop();
      s.round=null;s.results=null;s.picks=[];
      return renderHome(s.filter);
    }
    if(act==="stats"){
      id("ctHistory").focus({preventScroll:true});
      return id("ctHistory").scrollIntoView({block:"start"});
    }
    if(act==="partial" && s.profiles.length){
      s.partial=true;
      stop();
      return showProfiles(s);
    }
    if(act==="refresh"){stop();return open(s);}
    if(act==="check"){
      const it=s.due[Math.floor(Math.random()*s.due.length)];
      return start({mode:"check",entry_id:it.entry_id,key:it.key,focus:it.code});
    }
    if(act==="prepare")return prepare(s);
    if(act==="train"){
      s.anchorRow=s.rows[i];
      return start(nextParams(s,true,"similar"));
    }
    if(act==="late")return start(nextParams(s,true,"variation"));
    if(act==="again" && s.results && s.params.mode!=="check")return start(nextParams(s,true),s.draft);
    if(!s.round)return;
    if(act==="tab" && !s.saving && (!s.frozen || s.results)){
      s.index=i;display();
    }
    if(s.results)return;
    if(typeof Thinking!=="undefined"&&Thinking.handle(s,act,num,i)){
      display();
      const step=body.querySelector(".think-panel h3");
      if(step){
        step.focus({preventScroll:true});
        step.closest(".think-panel").scrollIntoView({block:"nearest"});
      }
      return;
    }
    if(act==="pick" && !s.frozen){
      const top=body.scrollTop;
      s.picks[s.index]=i;
      display();
      body.scrollTop=top;
    }
    if(act==="next" && !s.frozen){
      s.index=s.picks.findIndex((x,k)=>k>s.index && x==null);
      if(s.index<0)s.index=s.picks.indexOf(null);
      display();
    }
    if(act==="submit")return submit();
  }
  return {scope,open,training,august,jade,augustFresh,southVariation,pair,card,groups,canVary,sourcePick,contrast,margin,across,modeText,transferRows};
})();
if(typeof module!=="undefined" && module.exports)module.exports=CoachTraining;
