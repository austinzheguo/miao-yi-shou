// The result dialog and wrong-move queue share a session. Opening a
// question never submits a game action or advances the dealer.
const PlayReview=(()=>{
  const help="首选动作的训练差为 0。其他动作权重低于 1% 判恶手，训练差小于 0.40 算妙手。操作分 = 100 ÷ (1 + 平均训练差)。立直与宣言切牌合计一次，必选动作不计分。";
  const pct=p=>p<.0001?"<0.01%":p>.9999?">99.99%":(100*p).toFixed(p<.01?2:1)+"%";
  const gap=g=>g>0&&g<.005?"<0.01":g.toFixed(2);
  const score=g=>(100/(1+g)).toFixed(1);
  const grade=(g,first)=>first?"首选":g>=1?"恶手":g<.4?"妙手":"可改进";
  function hints(h){
    if(h?.forced)return "只有一个合法动作，本巡不计分。";
    if(!h?.available||!h.top?.length)return "轮到你时显示最多 5 个候选动作及模型权重。";
    return '<div class="lv-help">'+(h.declaring?"已宣言立直，下列权重来自宣言前的全部候选。":"权重表示模型偏好，不代表和牌率。")+'</div>'+
      h.top.map((c,i)=>{
        const g=c.training_loss,p=c.miai_prob;
        if(!Number.isFinite(g)||!Number.isFinite(p))return "";
        const first=!h.declaring?i===0:g===0;
        return `<div class="lv-hint" title="${help}"><div><b>${paipuHtml(c.label)}</b>
          <span class="lv-grade ${g>=1?"bad":g<.4?"ok":"mid"}">${grade(g,first)}</span>
          <strong>${pct(p)}</strong></div><div class="lv-track"><i style="width:${(100*p).toFixed(2)}%"></i></div>
          <small>训练差 ${gap(g)}　单手分 ${score(g)}</small></div>`;
      }).join("");
  }
  function round(rt){
    const rows=rt?.mistakes||[];
    const title=`<div class="lv-head"><b>Miai C · 本局复盘</b><span>${rt.decisions[0]} 手有效决策 · ${rows.length} 手恶手</span></div>`;
    if(!rows.length)return '<section class="lv-review">'+title+'<div class="lv-help">'+
      (rt.decisions[0]?"本局没有恶手。":"本局没有需要评分的选择。")+'</div></section>';
    const worst=rt.human_worst_mistake?.step;
    return '<section class="lv-review">'+title+'<div class="lv-list">'+
      rows.map((r,i)=>`<div class="lv-row">
        <div><div class="lv-turn">第 ${r.turn} 巡${rows.length>1&&r.step===worst?' <em>最大分歧</em>':''} · 单手分 ${score(r.q_loss)}</div>
        <div class="lv-moves"><span>实战 ${paipuHtml(r.actual)}</span><span>首选 ${paipuHtml(r.best)}</span></div></div>
        <button type="button" class="lv-retry" onclick="PlayReview.open('round',${i})" aria-label="第 ${r.turn} 巡错题何切">错题何切</button>
      </div>`).join("")+'</div><small class="lv-help">回到出错前重选。练习不改分，结束后可返回本局结算。</small></section>';
  }
  let opening=false;
  async function open(scope,index=0){
    if(opening||!gState)return;
    const state=gState;
    opening=true;
    try{
      const res=await fetch("/api/play_mistakes?scope="+scope,{method:"POST",headers:playHeaders()});
      const job=await res.json();
      if(!res.ok)throw Error(job.detail||"暂时无法打开错题。");
      if(gState!==state || !job.items?.[index])return;
      job.returnToPlay=state.state_token;
      await startMajsoulMistakeJob(job,index);
    }catch(e){showToast(e.message||"错题读取失败，请重试。");}
    finally{opening=false;}
  }
  function back(){
    const token=msJob?.returnToPlay;
    const library=msJob?.returnToLibrary;
    const review=msJob?.returnToReview;
    if(!token&&!library)return;
    stopPuzzlePoll();
    stopDeepRolloutPoll(true);
    if(pzData?.puzzle_id&&["computing","partial"].includes(pzData.analysis_status)){
      fetch("/api/puzzle_cancel_analysis?preview_id="+encodeURIComponent(pzData.puzzle_id),
        {method:"POST"}).catch(()=>{});
      pzData.analysis_status="cancelled";
    }
    exitMajsoulQueue(true);
    if(library){
      if(typeof replaySection==="function"){
        const entry=paipuLibEntries.find(e=>e.id===library);
        if(entry)setPaipuLibFilter(replaySection(entry));
      }
      paipuLibExpandedId=library;
      onMainModeChange("paipu");
      if(review)MiaiReview.open(false,review.pinned,review.filter,review);
      return;
    }
    switchTab("play");
    if(token!==gState?.state_token)showToast("已返回当前对局，原结算页已更新。");
  }
  function retry(v,chosen){
    const rows=[...new Set([v.all_legal[0],v.all_legal.find(o=>o.is_actual),
                              v.all_legal.find(o=>o.action_idx===chosen?.action_idx)].filter(Boolean))];
    return '<section class="tm-panel"><header><strong>Miai C · 实战回看</strong><span>按原局评分</span></header>'+
      '<table><thead><tr><th>动作</th><th>权重</th><th>训练差</th></tr></thead><tbody>'+
      rows.map(o=>'<tr><td>'+paipuHtml(o.label)+'<small>'+[o===v.all_legal[0]&&"首选",o.is_actual&&"实战",o.action_idx===chosen?.action_idx&&"本次"].filter(Boolean).join(" · ")+
        '</small></td><td>'+TeacherUI.pct(o.miai_prob)+'</td><td>'+gap(o.training_loss)+'</td></tr>').join("")+
      '</tbody></table><p>本次重练不改变原局评分。</p></section>';
  }
  return {help,open,round,hints,back,retry};
})();
