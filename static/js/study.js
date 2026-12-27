// Personal review uses the local server's calendar and queue-independent
// progress. History and imported files never mint new graded questions.
const ReviewDesk=(()=>{
  let day="", rows={}, error="", expanded=false;
  let player="", range="all", room="all", gameMode="all", topic="all", mode="all", size=5;
  let catalogs=[], catalogError="";
  let summary=null, deck=[], revision=0;
  const pending=new Set();
  const selKey="dojo.review.player.v1";
  try {player=localStorage.getItem(selKey)||"";} catch {}
  const escape=x=>paipuHtml(String(x));
  const option=(val,name,selected)=>`<option value="${escape(val)}" ${val===selected?"selected":""}>${escape(name)}</option>`;
  const labels=StudyPlan.labels;
  const pct=t=>(100*t.bad/t.n).toFixed(1)+"%";
  function sync(data,version) {
    // A slow page refresh must not roll back a newly saved answer.
    if(version!==revision) return;
    day=data.study_day||"";
    error=data.study_error||"";
    rows=data.study_rows||{};
    catalogs=Array.isArray(data.study_catalogs)?data.study_catalogs:[];
    catalogError=data.study_catalog_error||"";
  }
  function current() {return revision;}
  function title(text) {
    return `<button type="button" class="sd-header" data-sd="toggle" aria-expanded="${expanded}">
      <b>个人复习 · 错题</b><span>${text}</span><strong>${expanded?"收起 ▴":"展开 ▾"}</strong></button>`;
  }
  function reviewHistory(tasks) {
    const h=StudyPlan.history(tasks);
    if(!h.groups.length)return "";
    const body=h.groups.map(t=>`<tr><th scope="row">${labels[t.id]}</th><td>${t.cards}</td>
      <td>${t.attempts?t.good+" / "+t.attempts:"—"}</td><td>${t.streaks}</td></tr>`).join("");
    return `<details class="sd-help"><summary>累计复习 · 独立 ${h.attempts} 次 · 妙手 ${h.good} 次</summary>
      <table><thead><tr><th>决策机会</th><th>练过</th><th>妙手 / 作答</th><th>连对题数</th></tr></thead>
        <tbody>${body}</tbody></table>
      <small>连对指最近至少连续两次独立作答都达到妙手。辅助 ${h.helped} 次，单独记录。重复练同一道题可能记住答案，请结合新牌谱判断进步。</small>
    </details>`;
  }
  function groupsForStudy(){
    return StudyPlan.groups(paipuLibEntries.filter(e=>e.personal_match!==false && currentReplayLedger(e)),catalogs);
  }
  function singleLabel(game,i){
    const {entry:e,seat:s,start}=game;
    const time=StudyPlan.clock(start);
    const date=time?"开局 "+time:"开局未知";
    return `本机 ${i+1} · ${date} · ${s.rank}位 · 入库 ${StudyPlan.clock(e.created_at)||e.time_str||"未知"}`;
  }
  function scopeSummary(s){
    return s.coverage.map(({name,date,windows,newer})=>{
      const selected=windows.find(w=>w.id===s.range);
      const w=selected||windows[windows.length-1];
      const choices=windows.map(v=>`<button type="button" aria-pressed="${v.id===s.range}"
        aria-label="${v.name}，本机可分析 ${v.games.length} 场" data-sd-snap="${v.id}">近 ${v.n} 场</button>`).join("");
      return `<div class="sd-snapshot">
        <div><b>${name}快照</b><span>${date} · 牌谱屋</span></div>
        <div class="sd-snap-choices">${choices}</div>
        <div aria-live="polite"><span>${selected?"本次统计":"快照覆盖"}</span>
          <strong>${w.games.length} / ${w.n} 场可分析</strong></div>
        <small>仅计本机同一对局、同一视角的有效评分。${newer?`另有 ${newer} 场晚于快照，见本机范围。`:""}</small>
      </div>`;
    }).join("");
  }
  function render(){
    const box=document.getElementById("studyPanel");
    if(!box) return;
    const groups=groupsForStudy();
    const show=paipuLibFilter==="majsoul" && !paipuCleanMode;
    box.hidden=!show || (!day && !error);
    box.parentElement.classList.toggle("study-open",!box.hidden && expanded);
    if(box.hidden) return;
    const pos=Math.max(0,groups.findIndex(g=>g.id===player || g.games.some(x=>x.entry.id===player)));
    const g=groups[pos];
    if(!g || error){
      deck=[];
      if(typeof CoachTraining!=="undefined")CoachTraining.scope([],null);
      box.innerHTML=title(error?"读取失败":"暂无可练牌谱")+(expanded?
        '<div class="sd-body"><p>'+escape(error||"请先同步本人雀魂实战。旧谱可直接练历史恶手，重新评分后再纳入个人复习。")+'</p>'+
        (error?'<button data-sd="refresh" class="sd-retry">重新读取</button>':"")+'</div>':"");
      return;
    }
    if(player && g.id!==player && !g.games.some(x=>x.entry.id===player)){
      room=gameMode=range=topic=mode="all";summary=null;
    }
    player=g.id;
    const s=StudyPlan.scope(g,room,gameMode,range);
    ({room,mode:gameMode,range}=s);
    const games=s.games;
    const r=StudyPlan.summarize(games,rows,day);
    const heading=title(`到期 ${r.due} · 未练 ${r.fresh}`);
    if(!expanded){box.innerHTML=heading; return;}
    if(typeof CoachTraining!=="undefined")CoachTraining.scope(games,r.focus);
    if(topic!=="late" && !r.topics.some(t=>t.id===topic && t.bad))topic="all";
    deck=StudyPlan.plan(r,topic,mode,size);
    const most=r.topics.find(t=>t.id===r.focus);
    const options=groups.map((p,i)=>{
      const tag=p.unknown?"待核对 · "+(StudyPlan.clock(p.games[0].start)||p.games[0].entry.time_str||p.id.slice(-6))
        :"#"+p.key.slice(-6)+" · "+p.games.length+" 场";
      return option(i,p.name+" · "+tag,pos);
    }).join("");
    const rooms=option("all","全部房间",room)+s.rooms.map(name=>option(name,name,room)).join("");
    const lengths=option("all","全部场长",gameMode)+s.lengths.map(k=>option(k,StudyPlan.modes.get(k)||"场长未知",gameMode)).join("");
    const periods=s.periods.map(p=>option(p.id,p.name,range)).join("")+
      '<optgroup label="单场 · 开局时间 UTC+8">'+s.local.map((game,i)=>option(game.entry.id,singleLabel(game,i),range)).join("")+'</optgroup>';
    const countLate=r.tasks.filter(t=>t.late && t.ready).length;
    const filters=option("all","全部错题",topic)+option("late",`末局避四 · ${countLate}`,topic)+
      r.topics.filter(t=>t.bad).map(t=>option(t.id,labels[t.id]+" · "+t.ready,topic)).join("");
    const table=r.topics.map(t=>`<tr class="${t.id===topic?"sd-selected":""}"
      title="${t.opportunityGames} 场有机会，${t.games} 场出现恶手">
      <th scope="row">${labels[t.id]}</th><td>${t.bad} / ${t.n}</td>
      <td>${pct(t)}</td><td><button type="button" data-sd-topic="${t.id}" ${!t.ready?"disabled":""}
        aria-label="${labels[t.id]}可练 ${t.ready} 题">${t.ready?"练 "+t.ready:"—"}</button></td></tr>`).join("");
    const waiting=!r.due && !r.fresh;
    let hint='<b>先从已有错题练起</b><span>重复失误样本尚少</span>';
    if(most?.ready){
      const opportunities=most.opportunityGames===games.length
        ?`${games.length} 场共 ${most.n} 次机会`:`${games.length} 场中 ${most.opportunityGames} 场有机会，共 ${most.n} 次`;
      hint=`<b>建议先练${labels[most.id]}</b><span>${opportunities}，${most.games} 场出现 ${most.bad} 次恶手</span>`;
    }else if(most && r.tasks.filter(t=>t.topic===most.id && t.row).length===most.bad){
      hint=`<b>${labels[most.id]}已练完</b><span>${waiting?"本范围暂无到期题":"可继续练其他类型"}</span>`;
    }else if(waiting){
      hint=r.next && r.tasks.length===r.bad?"<b>本范围已练完</b><span>暂无到期题</span>":"<b>本范围暂无可练题目</b>";
    }
    if(!games.length)hint="<b>本机暂无匹配牌谱</b><span>可更换范围或导入同一视角的牌谱</span>";
    const next=r.next?"下次复习 "+r.next:"";
    const stat=summary?`<div class="sd-result" role="status">本轮 · ${summary}</div>`:"";
    const empty=!games.length?"暂无匹配牌谱":r.due+r.fresh?"此筛选暂无题目，可切换范围":next || "当前范围没有错题";
    const diary=(!r.today && !r.helped) ? "今日尚未复习" :
      `今日独立作答 ${r.today} · 妙手 ${r.good} · 辅助 ${r.helped}`;
    box.innerHTML=heading+`<div class="sd-body">
      <div class="sd-selects sd-scope">
        <select class="dock-select" aria-label="复习账号" data-sd-filter="player">${options}</select>
        <select class="dock-select" aria-label="房间" data-sd-filter="room">${rooms}</select>
        <select class="dock-select" aria-label="场长" data-sd-filter="length">${lengths}</select>
        <select class="dock-select" aria-label="统计场次" data-sd-filter="range">${periods}</select></div>
      ${g.unknown?"<small>账号或视角未核实，仅计这一场。请核对导入座位。</small>":""}
      ${catalogError?`<small role="status">${escape(catalogError)}</small>`:""}
      ${scopeSummary(s)}
      ${s.missing && range.startsWith("local-")?`<small>另有 ${s.missing} 场缺少开局时间，未纳入。</small>`:""}
      ${stat}
      <button class="ct-launch" type="button" data-sd="coach" ${games.length?"":"disabled"}><span>专项训练</span><span>失误诊断 · 同类新题 · 点差变式 ›</span></button>
      <div class="sd-recommend">${hint}</div>
      <div class="sd-line"><b>实战失误</b><span>${games.length} 场 · ${r.n} 次机会 · ${r.bad} 次恶手</span></div>
      <table><thead><tr><th>决策类型</th><th>恶手 / 机会</th><th>恶手率</th><th>选题</th></tr></thead><tbody>${table}</tbody></table>
      <div class="sd-line"><b>今日复习</b><span>${diary}</span></div>
      <div class="sd-selects sd-three">
        <select class="dock-select" data-sd-filter="topic" aria-label="复习类型">${filters}</select>
        <select class="dock-select" data-sd-filter="mode" aria-label="复习进度">${[["all","到期优先"],["due","仅到期"],["new","仅未练"]].map(a=>option(...a,mode)).join("")}</select>
        <select class="dock-select" data-sd-filter="size" aria-label="每组上限">${[5,10,15].map(n=>option(n,n+" 题",size)).join("")}</select>
      </div>
      <button class="sd-start" data-sd="start" type="button" ${deck.length && !pending.size?"":"disabled"}>${pending.size?"进度保存中…":deck.length?`开始自由切 · ${deck.length} 题`:empty}</button>
      <small>每轮同一小局最多一题。仅记每日首次，复习独立于常规练习分。${deck.length && next?" "+next:""}</small>
      ${reviewHistory(r.tasks)}
      <details class="sd-help"><summary>选题和复习规则</summary>
        <p>按当时合法选择分类。例如可立直却选择默听，也算一次立直取舍。受压指对手已立直或同一家至少两组明副露。避四题来自末局或延长，自己三、四位且两者相距不超过 8,000 点。</p>
        <p>按导入视角的账号分组，六位后缀是本机账号摘要的一部分。同一对局同一视角只统计一次。缺少账号的转换谱，须以确切对局号和已确认座位匹配目录才能合并。</p>
        <p>本机开局范围按对局时间取最近若干场，时间未知的牌谱只在全部、入库和单场范围显示。时间为 UTC+8。快照按牌谱屋的开局顺序取样，缺谱不前移补足。</p>
        <p>至少有 20 次机会且在两场以上出现恶手的类型，按恶手率推荐。到期题先练，未练题优先推荐类型和较大损失，穿插不同场次。小样本不代表长期水平。</p>
        <p>连续妙手后间隔 1、3、7、14、30 天再练。其余独立作答次日复习并重置连续次数。答前看暗牌或接管记为辅助，次日重练且保留原连续次数。跳过不留成绩。</p>
        <p>进度只保存在本机。旧牌谱需在详情里重评后加入。切换牌谱详情座位不改变统计视角。</p>
      </details>
    </div>`;
  }
  function refresh(){
    const el=document.getElementById("studyPanel");
    if(!el) return;
    el.onclick=e=>{
      const btn=e.target.closest("button");
      if(!btn || btn.disabled) return;
      if(btn.dataset.sdTopic){topic=btn.dataset.sdTopic;mode="all";}
      else if(btn.dataset.sdSnap){range=btn.dataset.sdSnap;topic=mode="all";summary=null;}
      else if(btn.dataset.sd==="toggle"){expanded=!expanded; summary=null;}
      else if(btn.dataset.sd==="refresh")return refreshPaipuLibrary();
      else if(btn.dataset.sd==="start")return start();
      else if(btn.dataset.sd==="coach")return CoachTraining.open();
      else return;
      render();
      if(btn.dataset.sdTopic)el.querySelector(".sd-start")?.focus();
      if(btn.dataset.sdSnap)el.querySelector('[data-sd-snap="'+btn.dataset.sdSnap+'"]')?.focus({preventScroll:true});
    };
    el.onchange=e=>{
      const x=e.target, val=x.value, f=x.dataset.sdFilter;
      if(!f)return;
      if(f==="player"){
        const g=groupsForStudy()[Number(val)];
        player=g?.id||"";
        try{localStorage.setItem(selKey,player);}catch{}
        room=gameMode=range=topic=mode="all";
      }else if(f==="room"){room=val;gameMode=range=topic=mode="all";}
      else if(f==="length"){gameMode=val;range=topic=mode="all";}
      else if(f==="range"){range=val;topic="all";mode="all";}
      else if(f==="topic")topic=val;
      else if(f==="mode")mode=val;
      else if(f==="size")size=Number(val);
      summary=null;
      render();
      const control=el.querySelector('[data-sd-filter="'+f+'"]');
      control?.focus({preventScroll:true});
      control?.scrollIntoView?.({block:"nearest"});
    };
    render();
  }

  async function request(endpoint,body,controller=new AbortController()) {
    const timer=setTimeout(()=>controller.abort(),endpoint==="answer"?30000:120000);
    try{
      const r=await fetch("/api/study/"+endpoint,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify(body),signal:controller.signal});
      const data=await r.json().catch(()=>null);
      if(!r.ok || !data)throw new Error(typeof data?.detail==="string"?data.detail:"无法读取复习数据，请重试。");
      return data;
    }catch(e){
      if(controller.signal.aborted)throw Error("本机响应超时，请重试。");
      throw e;
    }finally{clearTimeout(timer);}
  }
  function start(){
    if(!deck.length||pending.size)return;
    const job={study:true,job_id:"study-"+Date.now(),items:deck.map(t=>({...t})),
      originalChoices:msJob?.study?msJob.originalChoices:pzNumChoices};
    summary=null;
    syncCurrentPuzzleHistory();
    return startMajsoulMistakeJob(job);
  }
  function enter(job){
    // Review navigation must not take the user to a stale, unanswered
    // ticket after this session ends, or evict ordinary practice history.
    stopPuzzlePoll();
    stopDeepRolloutPoll(true);
    job.before={history:pzHistory,index:pzHistIdx,data:pzData,pick:pzBestPick,worst:pzWorstPick,
      revealed:pzRevealed,hidden:pzShowHiddenHands};
    pzHistory=[];
    pzHistIdx=-1;
    pzData=null;
    resetPuzzlePicks();
  }
  function leave(job){
    stopPreparing();
    stopPuzzlePoll();
    stopDeepRolloutPoll(true);
    const b=job.before;
    if(!b)return;
    pzHistory=b.history;
    pzHistIdx=b.index;
    pzData=b.data;
    pzBestPick=b.pick;
    pzWorstPick=b.worst;
    pzRevealed=b.revealed;
    pzShowHiddenHands=b.hidden;
    job.closed=true;
    window.removeEventListener?.("beforeunload",protectAnswer);
    clearPuzzleAnswers();
    document.getElementById("pzOptions").textContent="";
  }
  function unsavedItem(job) {
    if(!job?.items || job.closed)return -1;
    return job.items.findIndex(it=>{
      const s=it.saved?._study;
      return s?.inFlight || s?.error;
    });
  }
  function protectAnswer(event) {
    if(unsavedItem(msJob)<0)return;
    event.preventDefault();
    event.returnValue=true;
  }
  function canLeave(job) {
    // A scenario change, file import or replacement queue can bypass the
    // normal finish button. Keep the original answer and ticket reachable.
    const idx=unsavedItem(job);
    if(idx<0)return true;
    if(!puzzleBoardActive())switchTab("puzzle",false);
    if(idx!==msJobIdx && !pzLoading)loadMajsoulMistakeItem(idx);
    showToast(job.items[idx].saved._study.error?"有复习进度未保存，请重试或明确放弃。":"复习进度保存中，请稍候。");
    return false;
  }
  function takeover(key){
    if(!msJob?.study)return;
    const replay=gState?.replay;
    const item=msJob.items.find(it=>{
      if(key) return key===it.key;
      const other=it.saved?.replay;
      return replay?.init_state?.wall && other?.pov_seat===replay.pov_seat &&
        JSON.stringify(other.init_state)===JSON.stringify(replay.init_state) &&
        JSON.stringify(other.steps)===JSON.stringify(replay.steps);
    });
    // The library may open a later question before it has a study ticket.
    if(item && !item.saved){item.assisted=true;return;}
    const q=item?.saved;
    if(q?._study && !q._study.payload && !(q===pzData && pzRevealed)){
      q.assisted=true;
      q._assistedByTakeover=true;
      answer(q);
    }
  }
  let prepareTimer=null, preparing=null;
  function stopPreparing(){
    clearTimeout(prepareTimer);
    prepareTimer=null;
    preparing?.abort();
    preparing=null;
  }
  function prepareNext(job,item){
    if(!job?.study || job!==msJob || job.closed || job.items[msJobIdx]!==item)return;
    const next=job.items[msJobIdx+1];
    if(!next || next.saved)return;
    // Give the visible board time to render. A speculative CPU restore
    // never issues a ticket, fetches answers or mutates the review queue.
    prepareTimer=setTimeout(()=>{
      prepareTimer=null;
      if(job!==msJob || job.closed || job.items[msJobIdx]!==item ||
          !item.saved || pzData!==item.saved || next.saved || pzLoading)return;
      const controller=preparing=new AbortController();
      request("prepare",{entry_id:next.entry_id,key:next.key},controller)
        .catch(()=>{}) // A regular load will validate and report any errors.
        .finally(()=>{if(preparing===controller)preparing=null;});
    },250);
  }
  async function load(item){
    stopPreparing();
    if(item.saved) return item.saved;
    const job=msJob;
    const data=await request("load",{entry_id:item.entry_id,key:item.key});
    if(data.mode!=="free" || !data.study_token)throw Error("题型已更新，请重新打开个人复习。");
    const token=data.study_token;
    delete data.study_token;
    // The local ticket belongs to this attempt only. The ordinary export
    // path never copies this non-enumerable property into a replay.
    Object.defineProperty(data,"_study",{value:{item,token}});
    prepareNext(job,item);
    return data;
  }
  function link(pz,job,index){
    const data=pz?.linked_review,item=job?.items?.[index];
    if(!data||!item||job.study||!data.token)return;
    delete pz.linked_review;
    Object.assign(item,{entry_id:data.entry_id,key:data.key});
    Object.defineProperty(item,"saved",{configurable:true,writable:true,value:pz});
    Object.defineProperty(pz,"_study",{value:{item,token:data.token,direct:true,limited:data.limited}});
  }
  function status(pz) {
    const s=pz?._study;
    if(!s)return pz?.review_next?"已安排 "+escape(pz.review_next)+" 复练 · 提前练不改进度":escape(pz?.review_warning||"");
    if(s.error)return escape(s.error)+' <button type="button" class="ms-q-btn" data-study-retry>重试</button> <button class="ms-q-btn" data-study-leave>放弃未保存项并退出</button>';
    if(s.inFlight)return "正在保存复习进度…";
    if(!s.row)return s.direct?(s.limited?"已关联错题本 · 选项练习后安排自由切":"已关联错题本 · 今日首次独立作答计入复习"):"";
    if(s.limited&&s.row.verdict==="assisted")return "已记录选项练习 · "+escape(s.row.due)+" 自由切验证";
    const r=s.row;
    return (s.duplicate?"今日已记录 · ":"")+
      (r.verdict==="assisted"?"辅助 · 不计成绩":r.verdict==="ok"?"连续妙手 "+r.streak+" 次":"已记录")+
      " · 下次 "+escape(r.due);
  }
  function answer(pz,choice=null){
    const s=pz?._study;
    if(!s || s.row || s.inFlight || !msJob || !(msJob.study||s.direct) || msJob.closed || !msJob.items.includes(s.item) ||
       (!choice && !pz.assisted && !s.payload))return;
    s.payload??={entry_id:s.item.entry_id,token:s.token,action_idx:choice?.action_idx??null,assisted:!!(pz.assisted||s.limited)};
    s.error=null;
    s.inFlight=true;
    pending.add(s);
    window.addEventListener("beforeunload",protectAnswer);
    if(pz===pzData)renderMajsoulQueueBar();
    const work=request("answer",s.payload).then(data=>{
      if(!data.row || data.key!==s.item.key)throw Error("未能校验复习结果。");
      s.row=data.row;
      s.duplicate=!data.changed;
      revision++;
      rows[s.item.key]=data.row;
    }).catch(e=>{
      s.error=e.message || "进度未保存";
      if(pz!==pzData) showToast("有复习进度未保存，可返回上一题重试");
    }).finally(()=>{
      pending.delete(s);
      s.inFlight=false;
      if(unsavedItem(msJob)<0)window.removeEventListener?.("beforeunload",protectAnswer);
      if(pzData===pz)renderMajsoulQueueBar();
      if(document.getElementById("modeSeg")?.dataset.idx==="2")render();
    });
    s.work=work;
    return work;
  }
  function showStatus(bar,pz) {
    const failure=msJob.loadError;
    if(failure){
      const msg=document.createElement("span");
      msg.className="sd-status";
      msg.setAttribute("role","alert");
      msg.textContent="第 "+(failure.idx+1)+" 题未加载："+failure.message+" ";
      const button=(label,action)=>{
        const b=document.createElement("button");
        b.type="button";b.className="ms-q-btn";b.textContent=label;b.onclick=action;
        msg.appendChild(b);
      };
      button("重新加载",()=>loadMajsoulMistakeItem(failure.idx));
      button("跳过这题",()=>{
        msJob.loadError=null;
        if(failure.idx<msJobIdx)return renderMajsoulQueueBar();
        if(failure.idx+1<msJob.items.length)return loadMajsoulMistakeItem(failure.idx+1);
        return finish(msJob);
      });
      bar.appendChild(msg);
    }
    const text=status(pz);
    if(!text)return;
    const msg=document.createElement("span");
    msg.className="sd-status";
    msg.setAttribute("role","status");
    msg.innerHTML=text;
    msg.querySelector("[data-study-retry]")?.addEventListener("click",()=>answer(pz));
    msg.querySelector("[data-study-leave]")?.addEventListener("click",()=>{if(pz?._study?.direct){pz._study.error=null;exitMajsoulQueue();}else finish(msJob,true);});
    bar.appendChild(msg);
  }
  async function finish(job,discardFailed=false) {
    if(!job?.study || msJob!==job || job.closed)return;
    // Another answer might start while the previous request is in flight.
    let seen;
    for(;;){
      seen=job.items.map(item=>item.saved?._study).filter(Boolean);
      if(!seen.some(s=>s.inFlight))break;
      await Promise.all(seen.map(s=>s.work));
      if(msJob!==job || job.closed)return;
    }
    const completed=seen.filter(s=>s.row && !s.duplicate);
    const own=completed.filter(s=>s.row.verdict!=="assisted");
    const failed=seen.filter(s=>s.error).length;
    if(failed && !discardFailed) {
      const idx=job.items.findIndex(it=>it.saved?._study?.error);
      if(idx!==msJobIdx)await loadMajsoulMistakeItem(idx);
      showToast("有 "+failed+" 题未保存，请重试或放弃未保存项再退出");
      return;
    }
    summary=`独立 ${own.length} · 妙手 ${own.filter(s=>s.row.verdict==="ok").length} · 辅助 ${completed.length-own.length} · 未记 ${job.items.length-completed.length}`+
      (failed?`（${failed} 题保存失败）`:"");
    syncCurrentPuzzleHistory();
    if(exitMajsoulQueue(true,discardFailed?job:null)===false)return;
    if(pzData){
      const prev=pzHistory[pzHistIdx];
      if(prev?.data===pzData)restorePuzzleContext(prev);
      renderPuzzle();
      if(["computing","partial"].includes(pzData.analysis_status))pollPuzzleAnalysis(pzData.puzzle_id);
    }
    expanded=true;
    setPaipuLibFilter("majsoul");
    onMainModeChange("paipu");
    render();
  }
  function close(){expanded=false; summary=null;}
  function today(items){
    if(!items?.length||pending.size)return;
    const previous=deck;
    deck=items;
    try{return start();}finally{deck=previous;}
  }
  return {link,today,sync,current,refresh,render,close,start,load,answer,showStatus,finish,enter,leave,canLeave,takeover};
})();
