// A terminal comparison belongs to one submitted card and one concrete pair.
// Never reuse the ordinary question's timers, analysis ID or training score.
const CoachRollout = (() => {
  const target=typeof Precision==="undefined"?200:Precision.target;
  const policy=()=>typeof ModelUI==="undefined"?"miai":ModelUI.rollout();
  const label=id=>"Miai C";
  const complete=new Map();
  let session=null, active=null;

  function cancel(id) {
    // Omission of analysis_id would cancel all of the server's jobs.
    if(typeof id!=="string" || !id.startsWith("deep_"))return;
    fetch("/api/puzzle_cancel_analysis?analysis_id="+encodeURIComponent(id),
          {method:"POST",keepalive:true}).catch(()=>{});
  }

  function end(panel,message,failed=false) {
    const job=panel.job;
    if(job)clearTimeout(job.timer);
    panel.job=null;
    panel.run.disabled=false;
    panel.stop.hidden=panel.progress.hidden=true;
    panel.status.textContent=message + (failed && complete.has(panel.key)?" 仍显示上次完整结果。":"");
    panel.status.classList.toggle("cr-warn",failed);
    panel.result.innerHTML=complete.get(panel.key)||"";
  }

  function stop() {
    const panel=active;
    active=null;
    if(!panel)return;
    cancel(panel.job?.id);
    clearTimeout(panel.job?.timer);
    panel.run.onclick=panel.stop.onclick=null;
  }

  function stats(panel,data,n) {
    const {best,other,board}=panel.view;
    const a=data?.[best.action_idx], b=data?.[other.action_idx];
    const pair={first:a,second:b};
    const key="public-"+best.action_idx+"-"+other.action_idx;
    MatchStudy.validate({[key]:pair},[best,other]);
    if(a.n_rollouts>n)throw Error();
    if(!a.n_rollouts)return null;
    // The indicator of finishing fourth, times 100. Ignore score adjustments
    // so the paired standard error and delta are in percentage points.
    const c=MatchStudy.comparison(pair,[0,0,0,100],true);
    const count=a.n_rollouts, excluded=a.n_attempted-count;
    const name=o=>paipuHtml(decisionReview.moveName(o));
    const row=(label,o,r,pct)=>'<tr><th scope="row">'+label+' · '+name(o)+
      '</th><td>'+r.counts[3]+' / '+count+'</td><td>'+pct.toFixed(1)+'%</td></tr>';
    const uncertain=count<40 || c.onlyA+c.onlyB<10 || !c.se || Math.abs(c.delta)<2*c.se;
    const detail='<table><caption>'+label(a.rollout_model)+' · 有效配对 '+count+' 组'+(excluded?' · 排除 '+excluded+' 组':'')+
      '</caption><thead><tr><th>打法</th><th>四位 / 有效</th><th>终局四位率</th></tr></thead><tbody>'+
      row("首选",best,a,c.first)+row("对照",other,b,c.second)+'</tbody></table>'+
      '<p>仅首选四位 '+c.onlyA+' 组，仅对照四位 '+c.onlyB+' 组。</p>'+
      '<p>首选减对照 <b>'+(c.delta>0?"+":"")+c.delta.toFixed(1)+' 个百分点</b>'+
      (c.se===null?'':'，配对标准误 '+c.se.toFixed(1)+' 个百分点')+'。</p>'+
      (uncertain?'<p class="cr-warn">有效组数或四位差异有限，请勿据此断定优劣。</p>':'')+
      '<small>'+(a.ruleset==="mjsoul"?"雀魂":"天凤")+'规则 · 抽样误差未计入手牌与对手建模偏差。'+
      MatchStudy.samplingNote(board,"public")+'</small>';
    return typeof Precision==="undefined"?detail:Precision.status(a)+Precision.stage(count,detail,"coach");
  }

  async function run(panel) {
    if(active!==panel || panel.job)return;
    const n=target;
    const job=panel.job={n,started:Date.now(),done:0};
    const current=()=>active===panel && panel.job===job;
    const fail=message=>{
      if(!current())return;
      cancel(job.id);
      end(panel,message,true);
    };
    panel.run.disabled=true;
    panel.stop.hidden=panel.progress.hidden=false;
    panel.progress.max=n;
    panel.progress.value=0;
    panel.status.classList.remove("cr-warn");
    panel.status.textContent="正在准备配对局面…";
    panel.result.innerHTML="";
    const {token,position,view:{other}}=panel;
    let attempts=0;
    async function poll() {
      if(!current())return;
      let data;
      try {
        const res=await fetch("/api/puzzle_analysis/"+encodeURIComponent(job.id),
                              {signal:AbortSignal.timeout(12000)});
        if(!res.ok)throw Error();
        data=await res.json();
      } catch {
        if(!current())return;
        if(++attempts>=4)return fail("读取失败，请检查本机服务后重试。");
        job.timer=setTimeout(poll,900);
        return;
      }
      if(!current())return;
      attempts=0;
      if(data?.status==="error"&&data.data?.error?.includes?.("有效配对"))return fail(data.data.error);
      if(!["computing","partial","ready"].includes(data?.status))
        return fail("本次推演已中断，请重新尝试。");
      if(Number.isInteger(data.progress?.[0]))job.done=Math.max(0,Math.min(n,data.progress[0]));
      panel.progress.value=job.done;
      panel.status.textContent=label(job.model)+" 推演中 · "+job.done+" / "+n+" 组 · "+Math.floor((Date.now()-job.started)/1000)+" 秒";
      if(data.status==="ready" || (data.status==="partial" && data.data)) {
        let html;
        try { html=stats(panel,data.data,n); }
        catch {return fail("终局配对统计不完整，请重新推演。");}
        if(data.status==="ready") {
          if(!html)return end(panel,"本次没有成对完成的样本，请重试。",true);
          if(data.data[other.action_idx].n_rollouts!==n)return fail("终局配对统计不完整，请重新推演。");
          complete.set(panel.key,html);
          return end(panel,"");
        }
        panel.result.innerHTML=html||"";
      }
      job.timer=setTimeout(poll,800);
    }

    try {
      const response=await fetch("/api/coach/rollout",{method:"POST",
        headers:{"Content-Type":"application/json"},signal:AbortSignal.timeout(45000),
        body:JSON.stringify({token,position,second:other.action_idx,n})});
      const ticket=await response.json();
      // A card switch can happen before the start request returns its ID.
      if(!current()){cancel(ticket?.analysis_id);return;}
      job.id=ticket?.analysis_id;
      job.model=ticket?.rollout_model||"miai";
      if(!response.ok || typeof job.id!=="string" || !job.id.startsWith("deep_") ||
         ticket.horizon!=="match" || ticket.perspective!=="public" || ticket.n_rollouts!==n)
        return fail(typeof ticket?.detail==="string"?ticket.detail:"无法开始推演，请检查喵之一手版本后重试。");
      await poll();
    } catch {fail("推演请求失败，请检查本机服务后重试。");}
  }

  function mount(host,token,position,view) {
    stop();
    if(!host)return;
    host.innerHTML="";
    if(!token || !Number.isInteger(position) || position<0 ||
       !Number.isSafeInteger(view?.best?.action_idx) || !Number.isSafeInteger(view?.other?.action_idx) ||
       view.best.action_idx===view.other.action_idx)return;
    if(token!==session){complete.clear();session=token;}
    host.innerHTML='<section class="cr-panel" aria-label="训练终局推演">'+
      '<div class="cr-heading"><b>终局推演</b><span>实战视角</span></div>'+
      '<p data-cr="pair"></p><div class="cr-controls">'+
      '<span>固定 '+target+' 组</span>'+
      '<button type="button" data-cr="run">推演到终局</button>'+
      '<button type="button" data-cr="stop" hidden>停止</button></div>'+
      '<progress aria-label="终局进度" hidden></progress><p role="status"></p><div data-cr="result"></div>'+
      '<small>按可见信息估计暗牌，两种打法共用同批局面。四家按 '+label(policy())+' 首选打到终局，含连庄与延长。前期局面较慢，推演不改分。</small></section>';
    const find=k=>host.querySelector('[data-cr="'+k+'"]');
    const panel=active={token,position,view,key:[position,view.best.action_idx,view.other.action_idx].join("/"),
      run:find("run"),stop:find("stop"),result:find("result"),
      progress:host.querySelector("progress"),status:host.querySelector('[role="status"]')};
    find("pair").textContent="首选 "+decisionReview.moveName(view.best)+"　对照 "+decisionReview.moveName(view.other);
    panel.run.onclick=()=>run(panel);
    panel.stop.onclick=()=>{
      if(active!==panel || !panel.job)return;
      cancel(panel.job.id);
      end(panel,"已停止。"+(complete.has(panel.key)?"已保留上次完整结果。":""));
    };
    end(panel,"");
  }

  return {mount,stop};
})();
