// Only paired matches reaching a real terminal state contribute. Keep these
// samples out of the hand-level analysis, action ratings and training score.
const MatchStudy = (() => {
  const policy=()=>typeof ModelUI==="undefined"?"miai":ModelUI.rollout();
  const modelName=id=>"Miai C";
  const defaultCount=()=>typeof Precision==="undefined"?200:Precision.target;
  const modes = ["public","original"];
  const keyOf = (mode, a, b) => [mode,a,b].join("-");
  const rowKey = (v, mode) => keyOf(mode,v.best.action_idx,v.other.action_idx);
  const add = (a,b) => a+b;
  let job = null;
  const running = pz => !!job && job.pz === pz;
  const escape = s => paipuHtml(String(s));
  const name = o => escape(decisionReview.moveName(o));
  const signed = (x, precision=1) => (x>0?"+":"")+x.toFixed(precision);
  const pct = (n,total) => (100*n/total).toFixed(1)+"%";

  function validate(results, options) {
    const ids = new Set(options.map(o=>o.action_idx));
    // The review and import paths both pass candidates in Miai C order.
    // Only comparisons against the first candidate are reachable in the UI.
    const best = options[0]?.action_idx;
    const invalid = () => {throw new Error("终局推演存档的候选或配对统计无效");};
    if (!results || typeof results!=="object" || Array.isArray(results) ||
        Object.keys(results).length>2*ids.size) invalid();
    let ruleset;
    for (const [key, pair] of Object.entries(results)) {
      const a=pair?.first, b=pair?.second;
      if (!a || !b || a.action_idx!==best || !ids.has(b.action_idx) ||
          a.action_idx===b.action_idx || !modes.includes(a.perspective) ||
          a.perspective!==b.perspective || a.ruleset!==b.ruleset ||
          !["mjsoul","tenhou"].includes(a.ruleset) || (ruleset && ruleset!==a.ruleset) ||
          a.other_idx!==b.action_idx || b.other_idx!==a.action_idx ||
          key!==keyOf(a.perspective,a.action_idx,b.action_idx) ||
          (a.rollout_model||"miai")!==(b.rollout_model||"miai") ||
          a.n_rollouts!==b.n_rollouts || a.n_attempted!==b.n_attempted) invalid();
      ruleset=a.ruleset;
      const n=a.n_rollouts;
      for (const r of [a,b]) {
        if (r.horizon!=="match" || !Number.isInteger(n) || n<0 || n>200 ||
            !Number.isInteger(r.n_attempted) || r.n_attempted<n || r.n_attempted>600 ||
            !Number.isInteger(r.continued) || r.continued<0 || r.continued>n ||
            !Number.isSafeInteger(r.score_total) || Math.abs(r.score_total)>1000000*n ||
            !Number.isSafeInteger(r.adjustment_total) || Math.abs(r.adjustment_total)>1100*n ||
            !Array.isArray(r.counts) || r.counts.length!==4 || r.counts.some(x=>!Number.isInteger(x)||x<0) ||
            r.counts.reduce(add,0)!==n || !Array.isArray(r.pairs) || r.pairs.length>16) invalid();
        // Scores move in hundreds. Rounding to the next thousand adds
        // 0..900 points per game, including games with negative net points.
        const rounding=1000*r.adjustment_total-(r.score_total-25000*n);
        if (r.score_total%100!==0 || rounding<0 || rounding>900*n) invalid();
      }
      const A=[0,0,0,0], B=A.slice(), used=new Set();
      let total=0;
      if (a.pairs.length!==b.pairs.length) invalid();
      for (let i=0;i<a.pairs.length;i++) {
        const c=a.pairs[i];
        if (!Array.isArray(c) || c.length!==5 || !c.every(Number.isSafeInteger)) invalid();
        const [x,y,k,d,s]=c;
        if (x<0 || x>3 || y<0 || y>3 || k<1 || k>n || s<0 || s>k*5000000 || s*k<d*d ||
            (k===1 && s!==d*d) || (s-d)%2!==0 ||
            used.has(x*4+y) || JSON.stringify(b.pairs[i])!==JSON.stringify([y,x,k,-d,s])) invalid();
        used.add(x*4+y);
        A[x]+=k; B[y]+=k; total+=d;
      }
      if (total!==a.adjustment_total-b.adjustment_total ||
          A.some((c,i)=>c!==a.counts[i] || B[i]!==b.counts[i])) invalid();
    }
  }

  function comparison({first:a,second:b}, table, celestial) {
    const n=a.n_rollouts;
    if (!n) return null;
    const mean = row => (row.counts.reduce((s,k,i)=>s+k*table[i],0) +
      (celestial ? 0 : row.adjustment_total))/n;
    const delta=mean(a)-mean(b);
    let onlyA=0, onlyB=0, sumSq=0;
    for (const [i,j,k,d,s] of a.pairs) {
      if (i===3 && j!==3) onlyA+=k;
      if (j===3 && i!==3) onlyB+=k;
      const r=table[i]-table[j];
      sumSq+=k*r*r+(celestial?0:2*r*d+s);
    }
    const se=n>1?Math.sqrt(Math.max(0,sumSq-n*delta*delta)/(n*(n-1))):null;
    return {first:mean(a),second:mean(b),delta,se,onlyA,onlyB};
  }

  function samplingNote(board,mode) {
    if (mode!=="public" || !Number.isInteger(board?.live_left) || board.live_left>12 ||
        !board.melds?.slice(1).some(ms=>ms.some(m=>m.type!=="ankan"))) return "";
    return "末巡副露者的听牌率可能被高估。";
  }

  function view(pz,pick,ctx,profile,profileName) {
    const v=decisionReview.selected(pz,pick);
    if (!v) return "";
    const mode=pz._terminalMode||"public", key=rowKey(v,mode);
    const saved=(id,scope=mode)=>pz.match_results?.[keyOf(scope,v.best.action_idx,id)]?.first.n_rollouts>0;
    const busy=running(pz), waiting=["computing","partial"].includes(pz.deep_status);
    const canRun=pz.puzzle_id || pz.replay?.seed!=null;
    const limit=defaultCount();
    const locked=busy?" disabled":"";
    const runButton=busy ? '<button class="rk-retry ms-stop" type="button" data-match="stop">停止推演</button>'
      : canRun ? '<button type="button" class="rk-retry ms-start" data-match="run" '+(waiting?"disabled":"")+'>推演到终局</button>' : "";
    const other=v.list.slice(1).map(o=>'<option value="'+o.action_idx+'" '+
      (o===v.other?"selected":"")+'>'+name(o)+(o.is_actual?" · 原局":"")+(saved(o.action_idx)?" · 已算":"")+'</option>').join("");
    let html='<div class="rk-line ms-select"><b>首选 '+name(v.best)+'</b><span>对比</span>'+
      '<select data-rk="compare" aria-label="终局对照打法"'+locked+'>'+other+'</select></div>'+
      '<div class="rk-line ms-settings"><select data-rk="scope" aria-label="终局视角"'+locked+'>'+
      modes.map((m,i)=>'<option value="'+m+'" '+(mode===m?"selected":"")+'>'+["实战视角","原局手牌"][i]+(saved(v.other.action_idx,m)?" ✓":"")+'</option>').join("")+
      '</select><span>固定 '+limit+' 组</span>'+runButton+'</div>';
    if (!canRun) html+='<small>该题缺少回放信息，只能查看已保存的结果。</small>';
    if (waiting) html+='<p>本局精算结束或取消后可开始。</p>';
    if (busy) html+='<p role="status">'+modelName(job.model)+' 正在比较 '+job.title+' · '+job.done+' / '+job.n+' 组 · <span data-match-time>'+Math.floor((Date.now()-job.since)/1000)+'</span> 秒</p><progress max="'+job.n+'" value="'+job.done+'"></progress>';
    if (pz._terminalError && !busy && pz._terminalErrorKey===key) html+='<p class="rk-warn">'+escape(pz._terminalError)+'</p>';
    const pair=busy && job.key===key ? job.partial : pz.match_results?.[key];
    if (pair) {
      html+='<small class="engine-result">本次结果 · '+modelName(pair.first.rollout_model)+'</small>';
      const {first:a,second:b}=pair, n=a.n_rollouts;
      if(typeof Precision!=="undefined")html+=Precision.status(a);
      const celestial=profile.level==="魂天", unit=celestial?"魂珠":"pt", precision=celestial?3:1;
      const table=RankPoints.table(profile.level,profile.room,ctx.east,profile.all);
      const cmp=comparison(pair,table,celestial);
      html+='<p>'+profileName+' · '+(a.ruleset==="mjsoul"?"雀魂规则":"天凤规则")+' · '+(busy && job.key===key?"已完成":"有效")+' '+n+' 组'+
        (a.n_attempted>n?' · 排除 '+(a.n_attempted-n)+' 组':'')+'</p>';
      const start=html.length;
      if (cmp) {
        const row=(o,r,value)=>'<tr><th>'+name(o)+'</th><td>'+pct(r.counts[0]+r.counts[1],n)+'</td>'+
          '<td class="rk-fall">'+pct(r.counts[3],n)+'</td><td>'+signed(value,precision)+'</td></tr>';
        html+='<table><thead><tr><th>打法</th><th>前二</th><th>终局四位</th><th>均值 '+unit+'</th></tr></thead><tbody>'+
          row(v.best,a,cmp.first)+row(v.other,b,cmp.second)+'</tbody></table>'+
          '<p class="rk-tip">仅首选四位 '+cmp.onlyA+' 组，仅对照四位 '+cmp.onlyB+' 组。<br>首选平均差 <b>'+signed(cmp.delta,precision)+' '+unit+'</b>'+
          (cmp.se!=null?' · 配对标准误 '+cmp.se.toFixed(precision):'')+'</p>'+
          '<small>终局一至四位次数 · 本局后继续的组数<br>'+
          [[v.best,a],[v.other,b]].map(([o,r])=>name(o)+'　'+r.counts.join(' / ')+' · '+r.continued+' 组').join('<br>')+'</small>';
        if(n<40 || cmp.onlyA+cmp.onlyB<10 || cmp.se===0 || Math.abs(cmp.delta)<2*cmp.se)
          html+='<p class="rk-warn">样本有限或差异不够稳定，暂不据此判断优劣。</p>';
      } else html+='<p>暂无成对完成的终局样本。</p>';
      if(cmp&&typeof Precision!=="undefined")html=html.slice(0,start)+Precision.stage(n,html.slice(start),"match");
    }
    return html+'<small>两种打法共用同批局面，四家按 '+modelName(busy?job.model:policy())+' 首选继续到整场结束，含连庄与延长。'+
      (mode==="original"?"固定这手的三家暗牌。":"从公开信息估计暗牌。")+samplingNote(pz.board,mode)+
      '前期局面耗时较长，可随时停止。段位点按「段位点」设置逐场换算，不含升降段或保底。抽样误差不含对手建模偏差，不改变操作分。</small>';
  }

  function cancel() {
    const old=job;
    job=null;
    if(!old) return;
    clearTimeout(old.timer);
    if(old.id) cancelDeepJob(old.id);
    old.pz._terminalError="已停止。上次完整结果保留。";
  }

  async function start(pz,pick) {
    if (job || pz!==pzData || !pzRevealed || ["computing","partial"].includes(pz.deep_status)) return;
    const v=decisionReview.selected(pz,pick);
    if (!v) return;
    const mode=pz._terminalMode||"public", n=defaultCount();
    const task=job={pz,model:policy(),since:Date.now(),key:rowKey(v,mode),n,done:0,title:name(v.best)+" / "+name(v.other)};
    pz._terminalError=null;
    pz._terminalErrorKey=task.key;
    stopPuzzlePoll();
    if (["computing","partial"].includes(pz.analysis_status)) pz.analysis_status="cancelled";
    if (typeof invalidatePrewarm==="function") invalidatePrewarm();
    renderPuzzle();
    function fail(message) {
      if (task!==job) return;
      cancel();
      pz._terminalError=message;
      if(pz===pzData) renderPuzzle();
    }
    let retries=0;
    async function poll() {
      if (job!==task) return;
      try {
        const r=await fetch("/api/puzzle_analysis/"+encodeURIComponent(task.id));
        if(!r.ok) throw Error();
        const response=await r.json();
        if (job!==task) return;
        const timer=document.querySelector("#pzPlacement [data-match-time]");
        if(timer) timer.textContent=Math.floor((Date.now()-task.since)/1000);
        if(response.status==="error"&&response.data?.error?.includes?.("有效配对"))return fail(response.data.error);
        if (!["partial","ready","computing"].includes(response.status)) return fail("本次推演中断，请重新尝试。");
        if(response.progress) task.done=response.progress[0];
        if(response.status==="ready" && !response.data) return fail("本次推演未返回结果。");
        if(response.data && ["partial","ready"].includes(response.status)) {
          const pair={first:response.data[v.best.action_idx],second:response.data[v.other.action_idx]};
          try { validate({[task.key]:pair},v.list); }
          catch { return fail("终局配对统计不完整，请重新推演。"); }
          task.partial=pair;
          if(response.status==="ready") {
            if (pair.first.n_rollouts===0) {
              const previous=pz.match_results?.[task.key]?.first.n_rollouts;
              pz._terminalError="本次 "+pair.first.n_attempted+" 组均未成对完成。"+
                (previous?"已保留上次 "+previous+" 组有效结果。":"请重新推演。");
            } else if(pair.first.n_rollouts!==n) {
              return fail("有效配对不足 "+n+" 组，已保留上次完整结果。");
            } else {
              pz.match_results??={};
              delete pz.match_results[task.key];
              pz.match_results[task.key]=pair;
            }
            job=null;
            renderPuzzle();
            return;
          }
          RankPanel.puzzle(pz,getPickedOptionObj());
        }
        retries=0;
      } catch(e) {
        if(job!==task) return;
        if(++retries>=6) return fail("无法读取终局统计，请检查本机服务后再试。");
      }
      if(job===task) task.timer=setTimeout(poll,700);
    }
    try {
      const res=await fetch("/api/puzzle_deep_analysis",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({puzzle_id:pz.puzzle_id||null,replay:pz.replay||null,ranked:[v.best,v.other],
          horizon:"match",perspective:mode,n_rollouts:n})});
      const data=await res.json();
      if(task!==job) { if(data.analysis_id) cancelDeepJob(data.analysis_id); return; }
      task.id=data.analysis_id;
      task.model=data.rollout_model||"miai";
      if(!res.ok || !task.id || data.horizon!=="match") return fail(typeof data.detail==="string"?data.detail:"无法开始终局推演，请确认本机服务与界面版本一致。");
      await poll();
    } catch { fail("终局推演请求失败，请检查本机服务。"); }
  }
  return {view,validate,comparison,start,cancel,running,samplingNote};
})();
if(typeof module!=="undefined" && module.exports) module.exports=MatchStudy;
