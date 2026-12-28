// Only completed pairs count toward the target. Keep historical sample sizes literal.
const Precision=(()=>{
  const target=200;
  function status(row){
    const t=row?.smart;
    if(!t||![t.attempted,t.limit,t.n].every(Number.isSafeInteger)||t.n<0||t.n>t.attempted)return "";
    const full=t.n===target, partial=t.reason==="sampling";
    const reason=full?"已算满":partial?"阶段结果":"历史结果";
    const excluded=t.attempted>t.n?" · 排除 "+(t.attempted-t.n)+" 组":"";
    const clear=t.checks?.length&&t.checks.every(c=>c.clear===true);
    const note=partial?"未算满前仅供参考。":clear?"差异达到程序的区分标准，仍有抽样误差。":
      "样本不足以区分所有打法，请结合牌形和点差判断。";
    return '<p class="precision-note"><b>'+reason+'</b>　有效 '+t.n+' / '+t.limit+' 组'+excluded+'<br>'+note+'</p>';
  }
  // A presentation threshold only. Statistical evidence is evaluated independently.
  function stage(n,markup,key="sample"){
    if(!Number.isSafeInteger(n)||n<0)return '<small class="ps-wait">正在核对有效组数…</small>';
    if(n>=target)return markup;
    if(n<50)return '<small class="ps-wait">有效 '+n+' / '+target+' 组 · 满 50 组后可查看阶段结果</small>';
    return '<details class="ps-stage" data-sample="stage-'+key+'"><summary>查看阶段结果 · '+n+' / '+target+' 组</summary><small>未算满，暂不判断优劣。</small>'+markup+'</details>';
  }
  // Older archives can contain a partial snapshot. Live jobs publish only at completion.
  function hand(n,markup){
    if(!Number.isSafeInteger(n)||n<1)return '<small class="ps-wait">正在结算首批配对…</small>';
    if(n>=target)return markup;
    return '<div class="ps-hand" data-completed="'+n+'"><small>存档样本 · '+n+' / '+target+' 组</small>'+markup+'</div>';
  }
  function delay(active,progress,attempt){
    return active && !(progress?.[0]>=2) && attempt<3 ? 90 : 450;
  }
  function quick(pz,list,pick){
    if(!pick||!list?.length||pz._legacyScores)return "";
    const running=["computing","partial"].includes(pz.analysis_status)||["computing","partial"].includes(pz.deep_status);
    if(running){
      const [n,total]=pz.deep_progress||pz.analysis_progress||[0,target];
      return "<header><strong>小局推演</strong><span>"+Number(n)+" / "+Number(total)+" 组 · 完成后显示估计</span></header>";
    }
    const first=pz.analysis?.[list[0].action_idx], n=first?.n_rollouts;
    const ready=Number.isSafeInteger(n)&&n>0&&Number.isFinite(first.mean_delta);
    if(!ready || !["original","public"].includes(first.perspective))return "";
    const scope=first.perspective==="original"?"原局":"公开";
    const full=n===target, mode=full?"小局结果":"存档估计";
    const state=full?n+" / "+target+" 组":n+" 组 · 沿用原样本";
    const sign=x=>Number.isFinite(x)?(x>0?"+":"")+Math.round(x):"—";
    const rate=x=>Number.isFinite(x)?(n===1?(x>0?"1 / 1":"0 / 1"):x.toFixed(n<20?0:1)+"%"):"—";
    const rows=list.map((o,i)=>{
      const mine=o.action_idx===pick.action_idx;
      const name=typeof decisionReview!=="undefined"&&decisionReview.moveName?decisionReview.moveName(o):o.label;
      const badge=(i===0?"首选":"")+(mine?(i===0?" ✓":"你选"):"");
      const label='<th scope="row">'+paipuHtml(name)+(badge?'<small>'+badge+'</small>':"")+'</th>';
      const a=pz.analysis?.[o.action_idx];
      let cells;
      if(a?.n_rollouts===n&&a.perspective===first.perspective){
        cells=[sign(a.mean_delta),rate(a.win_rate),rate(a.deal_in_rate),Number.isFinite(a.mean_win_points)&&a.mean_win_points>0?Math.round(a.mean_win_points):"—"]
          .map(v=>'<td>'+v+'</td>').join("");
      }else cells='<td colspan="4">未推演 · 可点精算</td>';
      return '<tr'+(mine?' class="pq-mine"':'')+'>'+label+cells+'</tr>';
    }).join("");
    const note="收支为每局平均净得失，铳为本局放铳局数占比，非这张牌的即时危险率。打点只计和牌。"+
      (n<target?"样本不足，不据此排优劣。":"抽样有误差，细小差距不分优劣。");
    const cols=["打法","收支","和","铳","打点"];
    return '<header><strong>'+mode+' · '+scope+'视角</strong><span>'+state+'</span></header>'+
      '<table'+(ready?' data-pairs="'+n+'"':'')+'><thead><tr>'+cols.map(c=>'<th scope="col">'+c+'</th>').join("")+
      '</tr></thead><tbody>'+rows+'</tbody></table><footer>'+note+'</footer>';
  }
  return {target,status,stage,hand,delay,quick};
})();
