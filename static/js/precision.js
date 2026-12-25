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
  // Only the interactive hand gets an open preview. Match, lab, archived and
  // cross-perspective comparisons retain their previous evidence thresholds.
  function hand(n,markup){
    if(!Number.isSafeInteger(n)||n<1)return '<small class="ps-wait">正在结算首批配对…</small>';
    if(n>=target)return markup;
    return '<div class="ps-hand" data-completed="'+n+'"><small>小局初估 · '+n+' / '+target+' 组</small>'+markup+'</div>';
  }
  function delay(active,progress,attempt){
    return active && !(progress?.[0]>=2) && attempt<3 ? 90 : 450;
  }
  function unseen(b){
    if(!Array.isArray(b?.human_hand)||!Array.isArray(b?.melds)||!Array.isArray(b?.discards)||!Array.isArray(b?.dora_markers))return 0;
    const river=b.discards.flat().filter(d=>d&&!d.called).length;
    const melds=b.melds.flat().reduce((sum,m)=>sum+(m.tiles?.length||0),0);
    return 136-b.human_hand.length-river-melds-b.dora_markers.length;
  }
  function shape(o,remaining){
    if(!Number.isInteger(o.ukeire)||!Number.isInteger(o.shanten)||o.ukeire<0)return "";
    const step=o.shanten===0?"听牌":o.shanten+" 向听";
    const rate=remaining>=o.ukeire&&remaining>0?" · "+(100*o.ukeire/remaining).toFixed(1)+"%":"";
    return step+" · "+o.ukeire+" 枚"+rate;
  }
  function quick(pz,list,pick){
    if(!pick||!list?.length||pz._legacyScores)return "";
    const running=["computing","partial"].includes(pz.analysis_status)||["computing","partial"].includes(pz.deep_status);
    const first=pz.analysis?.[list[0].action_idx], n=first?.n_rollouts;
    const ready=Number.isSafeInteger(n)&&n>0&&Number.isFinite(first.mean_delta);
    if(!ready&&!running)return "";
    const perspective=ready?first.perspective:pz.perspective;
    if(ready && !["original","public"].includes(perspective))return "";
    const scope=perspective==="original"?"原局":"公开";
    const full=ready&&n===target, mode=full?"小局结果":ready?(n===1?"首组实测":"小局初估"):"即时牌效";
    const state=ready?(running||full?n+" / "+target+" 组":n+" 组 · 部分结果"):"首批推演中…";
    const sign=x=>Number.isFinite(x)?(x>0?"+":"")+Math.round(x):"—";
    const rate=x=>Number.isFinite(x)?(n===1?(x>0?"1 / 1":"0 / 1"):x.toFixed(n<20?0:1)+"%"):"—";
    const left=pz.board?.live_left>=4?unseen(pz.board):0;
    let hasShape=false;
    const rows=list.map((o,i)=>{
      const mine=o.action_idx===pick.action_idx;
      const name=typeof decisionReview!=="undefined"&&decisionReview.moveName?decisionReview.moveName(o):o.label;
      const badge=(i===0?"首选":"")+(mine?(i===0?" ✓":"你选"):"");
      const label='<th scope="row">'+paipuHtml(name)+(badge?'<small>'+badge+'</small>':"")+'</th>';
      const a=pz.analysis?.[o.action_idx];
      let cells;
      if(!ready){
        const body=shape(o,left);
        hasShape=hasShape||!!body;
        const prob=Number.isFinite(o.miai_prob)?(o.miai_prob>0&&o.miai_prob<.001?"&lt;0.1%":o.miai_prob>=.0095&&o.miai_prob<.01?"&lt;1%":(o.miai_prob*100).toFixed(1)+"%"):"—";
        cells='<td>'+prob+'</td><td>'+body+'</td>';
      }else if(a?.n_rollouts===n&&a.perspective===first.perspective){
        cells=[sign(a.mean_delta),rate(a.win_rate),rate(a.deal_in_rate),Number.isFinite(a.mean_win_points)&&a.mean_win_points>0?Math.round(a.mean_win_points):"—"]
          .map(v=>'<td>'+v+'</td>').join("");
      }else cells='<td colspan="4">未推演 · 可点精算</td>';
      return '<tr'+(mine?' class="pq-mine"':'')+'>'+label+cells+'</tr>';
    }).join("");
    const note=ready?(full?"和、铳按结算局数统计，打点只计和牌。":
      (n===1?"仅一组，和、铳显示次数。":n<20?"样本很少，0% 仅表示暂未出现。":"数值会随抽样变化。")+"评分按模型权重。"):
      (hasShape?(left?"下摸按未见牌均匀估计，不等于和牌率。":"仅列出未见进张，不推定还有摸牌机会。"):"权重表示选牌偏好。首批结算后显示收支。");
    const cols=ready?["打法","收支","和","铳","打点"]:["打法","权重",hasShape?(left?"进张 · 下摸命中":"进张"):"牌效"];
    return '<header><strong>'+mode+' · '+scope+'视角</strong><span>'+state+'</span></header>'+
      '<table'+(ready?' data-pairs="'+n+'"':'')+'><thead><tr>'+cols.map(c=>'<th scope="col">'+c+'</th>').join("")+
      '</tr></thead><tbody>'+rows+'</tbody></table><footer>'+note+'</footer>';
  }
  return {target,status,stage,hand,delay,quick};
})();
