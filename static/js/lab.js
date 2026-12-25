// One local workspace for post-training results and paired mistake simulations.
const StudyLab=(()=>{
  const dialog=document.getElementById("labDialog");
  const qs=s=>dialog.querySelector(s);
  const e=x=>paipuHtml(String(x??""));
  const pct=(n,total)=>total?(100*n/total).toFixed(1)+"%":"—";
  const sign=x=>(x>0?"+":"")+x.toFixed(1);
  const labels={call:"鸣牌",riichi:"立直",pressure:"受压攻守",discard:"何切",kan:"杠牌",win:"和牌",special:"其他"};
  const name=x=>(labels[x.topic]||"其他")+(x.avoid?" · 避四":"");
  const date=t=>new Date(t*1000).toLocaleString("zh-CN",{hour12:false,month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"});
  const button=(key,title,cls="",attr="")=>`<button type="button" class="${cls}" data-lab="${key}" ${attr}>${e(title)}</button>`;
  const jump=x=>`<a class="lab-link" target="_blank" rel="noopener" href="#miai/${e(x.ref)}/${Number(x.hand)}/${Number(x.event)}">${e(x.label)} · ${x.turn} 巡 ↗</a>`;
  let mode="",seq=0,timer,report,queue,period="20",page=0,candidates=[],selected=new Set(),qfilter="current",tab="all",choices={},sort="loss",posting=false;
  async function api(url,data){
    const r=await fetch("/api/lab/"+url,{cache:"no-store",method:data?"POST":"GET",
      headers:{"Content-Type":"application/json","X-Dojo-Sync":"1"},body:data?JSON.stringify(data):undefined});
    const out=await r.json().catch(()=>null);
    if(!r.ok||!out)throw Error(typeof out?.detail==="string"?out.detail:"本机服务暂不可用，请稍后重试。");
    return out;
  }
  function message(text,failed=false){
    const host=qs(".lab-note");
    if(!host)return;
    host.hidden=!text;
    host.classList.toggle("warn",failed);
    host.textContent=text;
  }
  function screen(next){
    mode=next;clearTimeout(timer);seq++;
    const title={transfer:"实战追踪",queue:"后台精算",pick:"选择恶手"}[mode];
    dialog.innerHTML=`<header><div><small>本机玩家　/　玉南　·　Miai C</small><h2 id="labTitle">${title}</h2></div>
      <div>${mode==="pick"?button("queue","查看队列"):button("reload","刷新")}${button("close","关闭")}</div></header>
      <div class="lab-note" role="status" hidden></div><div class="lab-body"><p role="status">正在读取本机记录…</p></div>`;
    if(!dialog.open) { if(next==="transfer") Workspace.present(dialog); else dialog.showModal(); }
  }
  function open(next){
    screen(next);choices={};qfilter="current";tab="all";
    refresh();
  }
  async function refresh(){
    const n=++seq;
    clearTimeout(timer);
    try{
      const data=await api(mode);
      if(n!==seq)return;
      if(mode==="transfer"){report=data;drawTransfer();}
      else {
        if(JSON.stringify(queue)!==JSON.stringify(data)||!qs(".lab-summary")){
          queue=data;drawQueue();
        }
        if(!data.paused&&data.jobs.some(j=>j.state==="waiting"))timer=setTimeout(refresh,1800);
      }
    }catch(err){if(n===seq)message(err.message,true);}
  }
  function transferCard([k,title]){
    const options=report.anchors.filter(x=>x.topic===k);
    if(!options.length)return `<article class="lab-follow empty"><h3>${e(title)}</h3><p>该专项首次交卷后开始跟踪。</p></article>`;
    const choice=choices[k]||0;
    const a=options[choice]||options[0],w=a.periods[period],x=w.before,y=w.after;
    const text=w.delta==null?"等待样本":sign(w.delta)+" 个百分点";
    const tag=w.ready?(w.delta<0?"恶手率下降":w.delta>0?"恶手率上升":"持平"):"观察中";
    const select=`<select aria-label="${e(title)}训练批次" data-anchor="${k}">${options.map((v,i)=>
      `<option value="${i}" ${i===choice?"selected":""}>${v.when?e(date(v.when)):e(v.day)} · ${v.n} 题</option>`).join("")}</select>`;
    const meter=(r,label)=>`<div class="lab-meter"><span>${label} <small>${r.ready} / ${period} 场</small></span><b>${pct(r.bad,r.n)}</b>
      <i><i style="width:${r.n?100*r.bad/r.n:0}%"></i></i><small>${r.bad} 恶手 / ${r.n} 次机会</small></div>`;
    const missing=x.games+y.games-x.ready-y.ready;
    const tips=missing?`窗口内 ${missing} 场待补谱或评分，暂不判断。`:
      !w.ready?(y.games<Number(period)?`再打 ${Number(period)-y.games} 场玉南后核对，先看出现过的失误。`:
        x.games<Number(period)?"训练前对局不足，仅作参考。":"同类决策不足 20 次，仅作参考。"):
        w.review?"练习表现好，实战仍需巩固。复练时换新牌例，先独立作答。":
        w.delta<0?"这一批实战的恶手率更低，继续观察后续对局。":"优先回看实战中偏离首选的选择。";
    return `<article class="lab-follow"><div class="lab-line"><h3>${e(title)}</h3>${select}</div>
      <small>本批训练 · 妙手 ${a.good} / ${a.n}　${a.when?"按交卷时间":"旧记录，跳过当天"}</small>
      <div class="lab-meters">${meter(x,"练前")}${meter(y,"练后")}</div>
      <div class="lab-line"><b class="${!w.ready?"":w.delta>0?"warn":"mint"}">${tag}</b><b>${text}</b></div>
      <p>${tips}</p>${y.examples.length?'<div class="lab-examples">练后恶手　'+y.examples.map(jump).join(" ")+'</div>':""}</article>`;
  }
  function drawTransfer(){
    const topics=Object.entries(report.topics).sort(([a],[b])=>Number(report.anchors.some(x=>x.topic===b))-Number(report.anchors.some(x=>x.topic===a)));
    qs(".lab-body").innerHTML=`<div class="lab-line"><h3>练习后，实战恶手率降了吗？</h3>
      <div>${["20","50"].map(t=>button(t,"前后各 "+t+" 场","",'aria-pressed="'+(t===period)+'"')).join("")}</div></div>
      <p>按本人玉南开局时间，比较训练前最近与训练后最早的对局。分母为同类决策次数，变化为练后减练前。默认显示最近一批，可切换到早期训练。</p>
      <details><summary>样本和排课规则</summary><p>两侧各满所选场次和 20 次同类决策后才标出变化方向。缺谱保留空位，时点待核的决策排除。比较仅描述变化，不能证明由训练引起。旧记录按当天同类题合并，妙手沿用原成绩。新记录按交卷时刻分批。</p>
      <p>两周计划使用最近 200 场中各专项最近一个满足样本要求的 20 场对照。训练至少 3 题、妙手率至少 75%，但练后恶手率仍达 10% 且没有下降时，未开启题组的选题权重提高 15%。已锁定题组不变。</p></details>
      <section class="lab-grid">${topics.map(transferCard).join("")}</section>`;
  }
  function pick(rows){
    candidates=rows.map(r=>({entry:r.g.id,digest:r.g.stamp,ref:r.g.ref,hand:r.hand,event:r.event,
      turn:r.turn,at:r.g.at,label:r.g.data.hands[r.hand-1].label,topic:r.topic,avoid:r.avoid,
      actual:r.options[r.actual][0],best:r.options[r.best][0],loss:r.options[r.actual][2]}));
    selected=new Set(candidates.length===1?[candidates[0]]:[]);
    page=0;sort="loss";screen("pick");
    qs(".lab-body").innerHTML=`<div class="lab-line"><span>当前筛选 · <strong>${candidates.length}</strong> 手恶手</span>
      <div><select aria-label="候选顺序" id="labSort"><option value="loss">训练差从大到小</option><option value="recent">最新在前</option></select>${button("thirty","选前 30 手")}${button("clear","清空")}</div></div>
      <p>每手比较 Miai C 首选与实战，统一使用实战可见信息。训练差表示策略分歧，与失点不同。按主题选题请先在逐巡复盘筛选。</p>
      <div id="labSelect"></div>
      <div class="lab-sticky"><div class="lab-line"><label>范围 <select id="labScope"><option value="hand">打完本局</option><option value="match">推到终局</option></select></label>
      <strong>每手 200 组</strong>
      ${button("add","加入队列","lab-primary")}</div>
      <small id="labTip"></small></div>`;
    drawPick();
  }
  function drawPick(){
    const pages=Math.ceil(candidates.length/12);
    candidates.sort((a,b)=>sort==="loss"?b.loss-a.loss:b.at.localeCompare(a.at)||b.hand-a.hand||b.event-a.event);
    qs("#labSelect").innerHTML=candidates.slice(page*12,page*12+12).map((x,i)=>
      `<label class="lab-pick"><input type="checkbox" data-pick="${page*12+i}" ${selected.has(x)?"checked":""}>
      <span>${e(x.label)} · ${x.turn} 巡<small>${e(x.at)}</small></span><span>${e(name(x))}<small>训练差 ${Number(x.loss).toFixed(2)}</small></span>
      <span>实战　${e(x.actual)}<small>首选　${e(x.best)}</small></span></label>`).join("")+
      (pages>1?`<div class="lab-pager">${button("prev","上一页","",page?"":"disabled")} ${page+1} / ${pages} ${button("next","下一页","",page+1<pages?"":"disabled")}</div>`:"");
    updatePick();
  }
  function updatePick(){
    const btn=qs('[data-lab="add"]');
    btn.disabled=posting||!selected.size;
    btn.textContent=posting?"正在核对…":"加入队列 · "+selected.size+"/30";
    qs("#labTip").textContent=(qs("#labScope").value==="match"?"终局计算较慢。":"")+
      "只计完整配对，重复任务自动复用。";
    for(const x of dialog.querySelectorAll("[data-pick]"))x.disabled=posting||(!x.checked&&selected.size>=30);
  }
  const clearResult=j=>j.result?.evidence?.checks?.[0]?.clear===true;
  function verdict(j){
    const t=j.result?.evidence, c=t?.checks?.[0];
    if(!c||!t.n)return "暂无有效配对";
    const units=t.metric==="fourth"?" 个百分点":" 点";
    const compare=j.info.trial?"试切":"实战";
    return (t.metric==="fourth"?"四位率差（"+compare+"减首选） ":"收支差（首选减"+compare+"） ")+sign(c.mean)+units+
      " · 标准误 "+(c.se==null?"—":c.se)+(clearResult(j)&&ready(j)?" · 差异明显":j.state==="waiting"?" · 计算中":" · 未达到差异标准");
  }
  const ready=j=>j.state==="ready";
  function resultRow(j){
    const x=j.info,t=j.result?.evidence, limit=x.limit, match=x.horizon==="match";
    const state=ready(j)?"已完成":j.state==="failed"?"需重试":queue.paused?"已暂停":j.active?(queue.reason?"等待空闲":"精算中"):"等待中";
    const fmt=r=>!t.n?"—":match?"四位率 "+pct(r.counts[3],t.n):
      "收支 "+sign(r.mean_delta)+" 点　和牌 "+pct(r.wins,t.n)+"　放铳 "+pct(r.deal_ins,t.n);
    const attr='data-key="'+e(j.id)+'"';
    const result=t?`<p>首选　${fmt(j.result.moves[0])}<br>${x.trial?"试切":"实战"}　${fmt(j.result.moves[1])}</p>`:"";
    const detail=!t?"<small>每算完一批自动保存</small>":t.n>=Precision.target
      ?`<details><summary>${e(verdict(j))}</summary>${result}</details>`
      :Precision.stage(t.n,result,"batch");
    return `<article class="lab-job" data-job="${e(j.id)}"><div class="lab-line"><span><b>${e(name(x))}</b>　${jump(x)}</span>
      <small>${date(x.at)} · ${match?"终局":"小局"} · ${ready(j)&&t?.n<Precision.target?"历史 "+t.n:limit} 组</small></div>
      <div class="lab-line"><span>首选 <strong>${e(x.best)}</strong>　${x.trial?"试切":"实战"} ${e(x.actual)}</span>
      <span class="${ready(j)?"mint":j.state==="failed"?"warn":""}">${state} · ${t?.n||0} / ${limit} 组有效${t&&t.attempted>t.n?" · 排除 "+(t.attempted-t.n)+" 组":""}</span></div>
      ${!ready(j)?`<progress value="${t?.n||0}" max="${limit}"></progress>`:""}
      ${ready(j)&&!match&&t?.n>=Precision.target&&t.checks?.[0]?.mean<0?'<span class="warn">首选净点较低 · 待辨析</span> ':""}
      ${typeof ReviewLens!=="undefined"?button("why","试切","",attr):""}
      ${j.message?`<p class="warn">${e(j.message)}</p>`:""}
      <div class="lab-line">${detail}
      <div>${j.state==="failed"?button("retry","重试","",attr):""}${button("remove",ready(j)?"移除缓存":"移除","",attr)}</div></div></article>`;
  }
  const historical=j=>ready(j)&&j.result?.evidence?.n<Precision.target;
  function visibleJobs(){
    return queue.jobs.filter(j=>(qfilter==="history"?historical(j):!historical(j)&&(qfilter==="current"||j.state===qfilter))&&
      (tab==="all"||name(j.info)===tab))
       .sort((a,b)=>Number(b.active)-Number(a.active)||Number(ready(a))-Number(ready(b)));
  }
  function drawQueue(){
    const body=qs(".lab-body"),prev=body.scrollTop,active=document.activeElement;
    const detail=new Set(Array.from(dialog.querySelectorAll("[data-job] details[open]"),x=>x.closest("[data-job]").dataset.job));
    const all=queue.jobs,current=all.filter(j=>!historical(j)),old=all.length-current.length,done=current.filter(ready),waiting=all.filter(j=>j.state==="waiting");
    const topics=[...new Set(all.map(j=>name(j.info)))];
    if(!topics.includes(tab))tab="all";
    const jobs=visibleJobs(), completed=jobs.filter(j=>ready(j)&&!historical(j));
    const opts=(obj,val)=>Object.entries(obj).map(([k,label])=>`<option value="${e(k)}" ${k===val?"selected":""}>${e(label)}</option>`).join("");
    const status=queue.paused?"队列已暂停":waiting.length?(queue.reason||"空闲时逐题运行"):"当前没有待算题目";
    body.innerHTML=`<div class="lab-summary"><div class="lab-line"><h3>${e(status)}</h3><div>${button(queue.paused?"resume":"pause",queue.paused?"继续精算":"暂停队列")}</div></div>
      <p>已完成 <strong>${done.length}</strong>　待算 <strong>${waiting.length}</strong>　失败 <strong>${current.length-waiting.length-done.length}</strong>　历史 <strong>${old}</strong></p>
      <small>每手固定 200 组有效配对。在「历史结果」查看旧样本，点「为什么」重新精算。</small><br>
      <small>优先训练、对战和复盘。关闭此面板仍可继续，退出喵之一手后在下次启动时从已保存的批次恢复。</small></div>
      <div class="lab-line lab-filters"><div><select id="labFilter" aria-label="队列状态">${opts({current:"当前任务",waiting:"待算",ready:"已完成",failed:"需重试",history:"历史结果 ("+old+")"},qfilter)}</select>
       <select id="labTopic" aria-label="报告主题">${opts({all:"全部主题",...Object.fromEntries(topics.map(t=>[t,t]))},tab)}</select></div>
       ${button("export",qfilter==="history"?"导出历史样本":"导出专题报告","",jobs.some(ready)?"":"disabled")}</div>
      ${completed.length?`<p>所选已完成 ${completed.length} 项，${completed.filter(clearResult).length} 项达到差异标准。展开每题可比较两条路线。正值有利于首选，负值有利于实战或试切。推演不改变原评分。</p>`:""}
      ${jobs.length?jobs.map(resultRow).join(""):`<section class="lab-empty"><h3>${all.length?"没有匹配的题目":"从实战恶手开始"}</h3>
      <p>在「逐巡复盘」筛选主题、场次和恶手，再点「批量精算」。一次最多选 30 手。</p>${button("browse","去逐巡选题","lab-primary")}</section>`}`;
    for(const x of dialog.querySelectorAll("[data-job] details"))if(detail.has(x.closest("[data-job]").dataset.job))x.open=true;
    if(active?.dataset?.lab){
      const next=[...dialog.querySelectorAll("[data-lab]")].find(x=>x.dataset.lab===active.dataset.lab&&x.dataset.key===active.dataset.key);
      next?.focus({preventScroll:true});
    }
    body.scrollTop=prev;
  }
  function download(){
    const lines=["# 本机玩家 · 玉南恶手精算"+(qfilter==="history"?" · 历史结果":" · 每手 200 组"),"", "Miai C 以实战可见信息比较两种动作。小局比较净收支，终局比较四位率。正值有利于首选。标准误仅描述本次抽样波动，推演不改变原评分。"];
    const groups=new Map();
    for(const j of visibleJobs().filter(ready)){
      const k=name(j.info);
      if(!groups.has(k))groups.set(k,[]);
      groups.get(k).push(j);
    }
    for(const [topic,list] of groups){
      const distinct=list.filter(clearResult).length;
      lines.push("","## "+topic+" · "+list.length+" 项","",
        "达到差异标准 "+distinct+" 项，其余 "+(list.length-distinct)+" 项未达到标准。未达到标准的比较需结合原局判断。","");
      for(const j of list){
        const x=j.info,t=j.result.evidence;
        lines.push(`- [${date(x.at)} · ${x.label}第 ${x.turn} 巡](${location.origin}/#miai/${x.ref}/${x.hand}/${x.event})　首选 ${x.best}，${x.trial?"试切":"实战"} ${x.actual}`,
          `  - ${x.horizon==="match"?"终局":"小局"} · 有效配对 ${t.n} / ${t.attempted} 组 · ${verdict(j)}`);
        const summary=(r)=>x.horizon==="match"?
          "四位 "+r.counts[3]+"/"+t.n+"（"+pct(r.counts[3],t.n)+"）":
          "平均净收支 "+sign(r.mean_delta)+" 点，和牌率 "+pct(r.wins,t.n)+"，放铳率 "+pct(r.deal_ins,t.n);
        lines.push("  - 首选　"+summary(j.result.moves[0]),"  - "+(x.trial?"试切":"实战")+"　"+summary(j.result.moves[1]),"");
      }
    }
    const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([lines.join("\n")],{type:"text/markdown;charset=utf-8"}));
    a.download="喵之一手-玉南精算-"+new Date().toLocaleDateString("sv-SE")+".md";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }
  dialog.addEventListener("close",()=>{if(dialog.open)return;seq++;clearTimeout(timer);candidates=[];selected.clear();dialog.innerHTML="";});
  dialog.addEventListener("change",e=>{
    const x=e.target;
    if(x.dataset.anchor){choices[x.dataset.anchor]=Number(x.value);drawTransfer();}
    if(x.dataset.pick!=null){
      const r=candidates[Number(x.dataset.pick)];
      if(x.checked)selected.add(r);else selected.delete(r);
      updatePick();
    }
    if(x.id==="labFilter"||x.id==="labTopic"){
      if(x.id==="labFilter")qfilter=x.value;else tab=x.value;drawQueue();
    }
    if(x.id==="labSort"){sort=x.value;page=0;drawPick();}
    if(x.id==="labScope")updatePick();
  });
  dialog.addEventListener("click",async e=>{
    const b=e.target.closest("[data-lab]");if(!b||b.disabled)return;
    const action=b.dataset.lab;
    if(action==="why"){
      const job=queue.jobs.find(j=>j.id===b.dataset.key);
      if(job)ReviewLens.fromSource(job.info);
      return;
    }
    if(action==="close")return dialog.close();
    if(action==="reload"){message("");return refresh();}
    if(action==="queue")return open("queue");
    if(action==="browse"){
      dialog.close();
      if(!document.getElementById("miaiDialog").open)MiaiReview.open();
      return;
    }
    if(action==="export")return download();
    if(action==="20"||action==="50"){period=action;return drawTransfer();}
    if(action==="prev"||action==="next"){page+=action==="prev"?-1:1;drawPick();qs(".lab-body").scrollTop=0;return;}
    if(action==="thirty"||action==="clear"){
      selected=new Set(action==="thirty"?candidates.slice(0,30):[]);page=0;drawPick();return;
    }
    if(posting)return;
    if(action==="remove"&&!confirm("移除这道题的后台任务及精算缓存？原谱和训练记录会保留。"))return;
    const n=++seq;posting=true;b.disabled=true;clearTimeout(timer);
    try{
      if(action==="add"){
        const items=[...selected].map(({entry,digest,hand,event})=>({entry,digest,hand,event}));
        updatePick();
        const result=await api("add",{items,horizon:qs("#labScope").value,limit:Precision.target});
        if(n!==seq)return;
        open("queue");message("已加入 "+result.added+" 手，复用 "+result.existing+" 手。");
      }else{
        await api("control",{action,key:b.dataset.key||""});
        if(n===seq){message("");await refresh();}
      }
    }catch(err){if(n===seq)message(err.message,true);}
    finally{posting=false;b.disabled=false;if(dialog.open&&mode==="pick")updatePick();}
  });
  document.addEventListener("click",e=>{
    const b=e.target.closest("[data-lab-open]");
    if(b)open(b.dataset.labOpen);
  });
  let last=0;
  function activity(e){
    if(dialog.open||e.target.closest?.("#paipuSideBody,#miaiDialog")||Date.now()-last<2500)return;
    last=Date.now();api("activity",{}).catch(()=>{});
  }
  for(const name of ["pointerdown","keydown"])document.addEventListener(name,activity,{capture:true,passive:true});
  // Only a verified cache for this exact native replay and action pair
  // belongs in its explanation. No request is made on a blind exercise.
  function cached(r,host){
    if(!host)return;
    api("queue").then(data=>{
      if(!host.isConnected)return;
      const found=data.jobs.filter(j=>j.info.entry===r.g.id && j.info.digest===r.g.stamp &&
        j.info.hand===r.hand && j.info.event===r.event &&
        !j.info.trial && j.info.actual===r.options[r.actual][0] && j.info.best===r.options[r.best][0]);
      const rows=[];
      for(const h of ["hand","match"]){
        const best=found.filter(j=>ready(j)&&j.info.horizon===h).sort((a,b)=>b.result.evidence.n-a.result.evidence.n)[0];
        if(best)rows.push((h==="hand"?"小局":"终局")+" · 有效 "+best.result.evidence.n+" 组 · "+verdict(best));
      }
      if(found.some(j=>j.state==="waiting"))rows.push(data.paused?"后台任务已暂停":"已在后台队列中");
      if(rows.length)host.textContent=rows.join("\n");
    }).catch(()=>{});
  }
  return {open,pick,cached};
})();
