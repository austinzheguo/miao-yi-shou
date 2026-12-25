const TeacherUI=(()=>{
  const esc=s=>paipuHtml(String(s??""));
  const pct=p=>p==null?"—":p<.0001?"<0.01%":p>.9999?">99.99%":p<.01&&p>=.00995?"<1%":(p*100).toFixed(p<.01?2:1)+"%";
  const gap=x=>!Number.isFinite(x)?"—":x>0&&x<.005?"<0.01":x>=.395&&x<.4?"<0.40":x<1&&x>=.995?"<1.00":x.toFixed(2);
  const name=()=>"Miai C";
  const help="按 Miai C 第一候选判定首选。同牌手切与摸切合并，赤五、立直与鸣牌用牌分别判断。非首选权重低于 1% 为明显分歧，训练差低于 0.40 算妙手。权重体现偏好，不能换算成和牌率。";
  function compare(v,choice,archive=false){
    if(v?.live_miai)return PlayReview.retry(v,choice);
    const opts=v?.all_legal||[], lead=opts[0];
    if(!opts.length||!opts.every(o=>Number.isFinite(o.miai_prob)))return "";
    const chosen=opts.find(o=>o.action_idx===choice?.action_idx);
    const list=[...new Set([lead,chosen,opts.find(o=>o.is_actual),opts[1]].filter(Boolean))];
    const row=o=>{
      const tags=[o===lead&&"首选",o===chosen&&(archive?"原卷":"本次"),o.is_actual&&"实战"].filter(Boolean);
      return `<tr><td>${esc(o.label)}<small>${tags.join(" · ")}</small></td><td>${esc(pct(o.miai_prob))}</td><td>${esc(gap(o.training_loss??o.q_diff))}</td></tr>`;
    };
    const g=chosen?.training_loss??chosen?.q_diff;
    const status=!chosen?"候选分析":chosen===lead?"命中首选":g>=1?"明显分歧":g<.4?"近似首选":"可改进";
    return `<section class="tm-panel" aria-label="Miai C 决策分析">
      <header><strong>Miai C · ${archive?"原卷复盘":"选牌分析"}</strong><span class="${g>=1?"tm-split":""}">${status}</span></header>
      <table><thead><tr><th>动作</th><th>模型权重</th><th>训练差</th></tr></thead><tbody>${list.map(row).join("")}</tbody></table>
      <details><summary>${opts.length>list.length?"全部 "+opts.length+" 个候选和":""}评分说明</summary><p>${help}</p>
      ${opts.length>list.length?`<table><thead><tr><th>全部动作</th><th>权重</th><th>训练差</th></tr></thead><tbody>${opts.map(row).join("")}</tbody></table>`:""}</details>
    </section>`;
  }
  return {compare,pct,help,name};
})();
