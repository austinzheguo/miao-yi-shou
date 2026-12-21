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
  return {target,status};
})();
