// Presentation only. No curriculum keys, model ranks or results are embedded in blind questions.
const JadeTraining = (()=>{
  const e=v=>paipuHtml(String(v??""));
  const face=t=>e(decisionReview.tileName(t));
  const tile=t=>tileHtmlForBoard(t,[],"sm","", "",true);
  const btn=(act,text,cls="",disabled=false)=>`<button type="button" data-ct="${act}" class="${cls}" ${disabled?"disabled":""}>${text}</button>`;
  const two=n=>String(n).padStart(2,"0");
  const phase=n=>n<=3?"A · 门清对立直":n<=6?"B · 立直取舍":n<=9?"C · 多副露压力":n<=12?"三项混练":"独立盲测";
  const ratio=r=>r.n?r.good+" / "+r.n:"—";
  function resultLine(g){
    const label=v=>v?.startsWith("Miai")?"Miai C":"历史";
    const first=label(g.original)+" "+ratio(g.first);
    return g.original===g.latest && ratio(g.first)===ratio(g.last)
      ? label(g.latest)+" · 妙手 "+ratio(g.last)
      : "首次 "+first+" · 最近 "+label(g.latest)+" "+ratio(g.last);
  }
  const done=d=>d.steps.every(g=>g.done);
  const total=d=>d.steps.reduce((n,g)=>n+g.count,0);
  const gap=n=>e(decisionReview.gapText(n));
  const backLabel=s=>["返回计划","返回薄弱项","返回记录"][s.view];
  function mainAction(s){
    const d=s.menu, day=d.days[s.day-1];
    if(s.view===1)return ["jview-0","返回两周计划"];
    if(s.view===2)return d.review?["jreview","复练 "+Math.min(4,d.review)+" 题"]:["jview-0","返回两周计划"];
    const next=day.steps.find(g=>g.ready&&!g.done);
    if(next)return ["jplan-"+next.step,(day.steps.some(g=>g.done)?"继续":"开始")+"第 "+day.day+" 天 · 第 "+(2-next.step%2)+" 组"];
    const available=d.days.find(a=>a.steps.some(g=>g.ready&&!g.done));
    if(available)return ["jday-"+available.day,"查看第 "+available.day+" 天"];
    return ["jview-2","查看训练记录"];
  }
  function afterPack(s){
    const {kind,step,topic}=s.params;
    if(kind==="focus")return ["jfocus-"+topic,"继续加练"];
    if(kind==="extra"){
      const t=s.menu.topics.find(row=>row.code===topic);
      return ["jextra-"+topic,t.left?"继续加练 "+Math.min(4,t.left)+" 题":"已练完 · 随机重练"];
    }
    if(kind==="plan"){
      const next=s.menu.days[s.day-1].steps.find(g=>g.ready&&!g.done);
      if(next)return ["jplan-"+next.step,"继续本日第 "+(2-next.step%2)+" 组"];
    }
    if(kind==="review")return s.view===2?["jcalendar","返回两周计划"]:["jfinish","查看复练进度"];
    if(kind==="read")return ["jplan-"+step,"重练本组"];
    return ["jfinish","查看进度"];
  }
  function actionTag(chosen,best){
    if(!chosen && !best)return "";
    const reach=o=>o?.mjai_type==="reach";
    if(chosen && best && reach(chosen)!==reach(best)){
      return `<span class="tile-opt-tag j-split"><b>★${reach(best)?"立":"切"}</b><b>我${reach(chosen)?"立":"切"}</b></span>`;
    }
    return `<span class="tile-opt-tag ${best?"best":""}">${best?"★":""}${chosen?"我":""}${reach(chosen||best)?"立":""}</span>`;
  }
  function calendar(s){
    const d=s.menu.days[s.day-1];
    if(s.menu.adaptive)return adaptiveCalendar(s,d);
    const buttons=s.menu.days.map(a=>{
      const num=a.day;
      const status=done(a)?"已完成":a.steps.some(g=>g.done)?"进行中":"未完成";
      const tip=`第 ${num} 天 · ${phase(num)} · ${a.title} · ${status}`;
      return `<button type="button" title="${e(tip)}" aria-label="${e(tip)}" aria-pressed="${num===s.day}"
        data-ct="jday-${num}" class="${done(a)?"j-complete":""}">
        <b>${two(num)}</b><span>${done(a)?"已完成":status==="进行中"?status:num<10?["立直防守","立直选择","多副露"][Math.floor((num-1)/3)]:num<13?"混练":"盲测"}</span></button>`;
    }).join("");
    return `<div class="j-cal" aria-label="选择训练日">${buttons}</div>
      <article class="j-day"><div class="j-between"><b>第 ${d.day} 天　·　${phase(d.day)}</b><small>${total(d)} 题 / 约 15–20 分钟</small></div>
        <h3>${e(d.title)}</h3><p>${e(d.guide)}</p>
        ${d.steps.map((g,k)=>`<div class="j-pack"><span><b>第 ${k+1} 组　${g.count} 题</b><small>${!g.ready?"需核对原谱":g.done?resultLine(g):"未交卷"}</small></span>
          ${g.done?btn("jread-"+g.step,"回看","",!g.ready):""}${btn("jplan-"+g.step,g.done?"重练":"开始",g.done?"":"ct-primary",!g.ready)}</div>`).join("")}
      </article><p class="ct-caption">${d.day<=9?"每天重打本课的报告原题，另外加入不同场次的新局面。":d.day<=12?"每天 8 道新题，先独立判断，再核对三类场景。":"保留报告末尾的 12 道题。盲测只统计每题在本计划的首次提交。"} 按训练日推进，不受日历限制。整组交卷后保存。</p>`;
  }
  function adaptiveCalendar(s,d){
    const exam=d.day>=13, current=d.steps.find(g=>!g.done)||d.steps[0];
    const days=s.menu.days.map(a=>{
      const status=done(a)?"已完成":a.steps.some(g=>g.done)?"进行中":"待练";
      const tip="第 "+a.day+" 天 · "+(a.day>=13?"独立盲测":a.steps.map(g=>g.label).join("、"))+" · "+status;
      return `<button type="button" title="${e(tip)}" aria-label="${e(tip)}" data-ct="jday-${a.day}"
        aria-pressed="${a.day===s.day}" class="${done(a)?"j-complete":""}">
        <b>${two(a.day)}</b><span>${done(a)?"已完成":e(a.short)}</span></button>`;
    }).join("");
    return `<div class="j-cal" aria-label="选择训练日">${days}</div>
      <article class="j-day th-aday"><div class="j-between"><b>第 ${d.day} 天 · ${done(d)?"已完成":exam?"独立盲测":"动态训练"}</b><small>${total(d)} 题 / 约 15–20 分钟</small></div>
        ${d.steps.map((g,i)=>`<div class="j-pack"><span><b>第 ${i+1} 组　${exam?"独立盲测":e(g.label)}</b>
          <small>${g.count} 题 · ${g.done?resultLine(g):g.locked?"已开组，原题保留":g.fallback?"原计划补位":exam?"交卷后揭晓":e(g.emphasis||"本人实战")+(g.revisit?" · 含 "+g.revisit+" 道复练":"")}${!g.ready?" · 需核对原谱":""}</small></span>
          ${g.done?btn("jread-"+g.step,"回看","",!g.ready):""}${btn("jplan-"+g.step,g.done?"重练":g.locked?"再打开":"开始",!g.done&&current===g?"ct-primary":"",!g.ready)}</div>`).join("")}
        <p class="th-prompt">${exam?"":done(d)?"复盘提示　":"下一组　"}${e(d.guide)}</p>
      </article>
      <p class="ct-caption">按训练日推进。整组交卷才保存答案。每次开组固定原题，未开组的安排会随逐巡复盘和训练成绩调整。</p>`;
  }
  function record(d){
    const line=(text,r)=>`<tr><th>${e(text)}</th><td>${ratio(r)}</td><td>${r.bad}</td><td>${r.marked}</td></tr>`;
    return `<table class="j-stats"><thead><tr><th>训练口径</th><th>妙手 / 作答</th><th>明显分歧</th><th>犹豫</th></tr></thead>
      <tbody>${line("计划与加练首答",d.first)}${line("重复作答",d.repeat)}${line("盲测首答",d.exam)}
      ${(d.adaptive?.breakdown||d.topics).map(t=>line(t.title+"首答",t.first)).join("")}</tbody></table>
      <p class="ct-caption">每手首次交卷算首答，其余计入重复。首答含加练和盲测。妙手含接近首选的动作，明显分歧与犹豫可重合。</p>
      <article class="j-unit"><b>隔日复练</b><p>上次未达妙手或自己标记犹豫的题会保留。再答到妙手且不再犹豫才移出。优先取更早的题，当天也能重练。</p>
      <div class="j-between"><small>待练 ${d.review} 题 · 已隔日 ${d.due} 题${d.unavailable?" · 缺谱 "+d.unavailable:""}</small>${btn("jreview","复练错题与犹豫题","ct-primary",!d.review)}</div></article>
      <details class="j-details"><summary>新打 50 场后怎样检验进步？</summary>
      <p>以下是报告给出的个人练习目标，需另用新牌谱统计。精选题成绩不能代替实战比例。</p>
      <p>A　实战未防全且首选防全的明显分歧 / 该类选择，5.66% → 低于 4.5%。</p>
      <p>B　每局首次立直机会明显分歧率，25.90% → 低于 22%。</p>
      <p>C　多副露压力下第 2 次起的分歧率，12.88% → 低于 11%。</p>
      <p>连续看两个不重叠的 50 场窗口，同时看漏立、过度拆牌和和牌率。</p></details>`;
  }
  function recent(q){
    return `<div class="j-trace" aria-label="最近六次出牌"><small>最近<br>六切</small>${q.recent.map(t=>`<span class="${t.reach?"j-reach":""}" title="${t.reach?"立直宣言":t.draw?"摸切":"手切"}">${["我","下","对","上"][t.seat]}${tile(t.pai)}</span>`).join("")}</div>`;
  }
  function reason(s){
    return `<div class="j-reason"><label><input type="checkbox" id="jMark" ${s.marks[s.index]?"checked":""} ${s.frozen?"disabled":""}> 这手有犹豫，留给复练</label>
      <input id="jWhy" aria-label="本题选择理由" maxlength="120" placeholder="选填 · 我为什么这样打？" value="${e(s.notes[s.index])}" ${s.frozen?"disabled":""}></div>`;
  }
  function ron(r,roles){
    const val=n=>n?n.toLocaleString("zh-CN"):"无役";
    const label=cut=>roles.filter(([_,o])=>o.pai===cut).map(([name])=>name).join("、")||"其他听牌候选";
    return `<details class="j-details" open><summary>默听与立直 · 逐张算荣和</summary>
      ${r.map(row=>`<b>切${face(row.cut)} · ${label(row.cut)}${row.furiten?" · 舍牌振听，仅列假设点数":""}</b>
      <table class="j-stats"><thead><tr><th>待牌</th><th>默听役</th><th>默听</th><th>立直</th></tr></thead>
      <tbody>${row.waits.map(w=>`<tr><td>${face(w.tile)} ×${w.left}</td><td>${e(w.yaku.join("、")||"—")}</td><td>${val(w.dama)}</td><td>${val(w.reach)}</td></tr>`).join("")}</tbody></table><p>${e(row.placement)}</p>`).join("")}
      <small>表内为普通荣和点，含已知宝牌及赤牌，不计本场、供托、里宝、一发和特殊役。顺位按当前点数结算，假设单家荣和、无人再缴棒，自己立直后和牌收回本棒。未见张不等于牌山余量。</small></details>`;
  }
  function routes(z){
    return `<details class="j-details" open><summary>第二选择 · 安全与牌形</summary>
      <table class="j-stats"><thead><tr><th>切牌</th><th>确定能防</th><th>向听</th><th>未见</th><th>分差</th></tr></thead>
      <tbody>${z.rows.map(r=>`<tr><td>${face(r.tile)}</td><td>${e(r.covers.join("、")||"—")}</td>
        <td>${r.sh||"听"}</td><td>${r.left}</td><td>${gap(r.gap)}</td></tr>`).join("")}</tbody></table>
      <p>${e(z.guide)}</p><small>只列部分候选。只看当前专题的目标家。横线表示没有现物依据。未见张要在相同向听数下比较。</small></details>`;
  }
  function lesson(r,picked){
    const x=r.jade, best=r.all_legal[0], orig=r.all_legal.find(o=>o.is_actual);
    const roles=[["本次",picked],["首选",best],["实战",orig]];
    const shape=o=>o.shanten?o.shanten+" 向听":(o.ukeire?"听牌":"听牌 · 已无未见待牌")+(o.discard_furiten?" · 舍牌振听":"");
    const line=(name,o,cl="")=>`<div class="j-act ${cl}">${o.pai?tile(o.pai):"<span></span>"}<div><small>${name}</small><strong>${e(decisionReview.moveName(o))}</strong></div>
     <div>${Number.isInteger(o.shanten)&&Number.isInteger(o.ukeire)?`<small>${shape(o)}${o.shanten||o.ukeire?" · 未见 "+o.ukeire+" 枚":""}</small>`:""}差 ${gap(o.q_diff)}</div></div>`;
    const paras=list=>list.map(p=>`<p>${e(p)}</p>`).join("");
    return `<article class="j-lesson"><small>玉南 ${x.source?e(x.source):"#"+String(x.index).padStart(3,"0")} · ${e(x.topic)}${x.code?" · 报告 "+e(x.code):""}</small>
      <h3>${e(x.heading)}</h3>
      ${line((Number.isFinite(r.original_gap)?"原卷作答":"本次")+(r.marked?" · 犹豫":""),picked,"ct-"+r.grade)}${line("Miai C 首选",best,"j-best")}${line("实战",orig)}
      ${Number.isFinite(r.original_gap)?`<p class="j-my">原卷记录 · ${({ok:"妙手",mid:"可改进",bad:"恶手"})[r.original_grade]||"已作答"} · 差 ${gap(r.original_gap)}。本页按 Miai C 重新讲解，原成绩不变。</p>`:""}
      ${r.reason?`<p class="j-my">当时的理由　${e(r.reason)}</p>`:""}
      ${x.previous?`<p class="j-my">上次 · ${e(x.previous.primary||"历史")} · ${e(x.previous.day)}　${e(x.previous.move)}，差 ${gap(x.previous.gap)}${x.previous.reason?"　"+e(x.previous.reason):""}</p>`:""}
      <p class="j-feedback">${e(x.feedback)}</p>
      <h4>回到原谱 · 第 ${x.turn} 巡</h4><p>${e(x.timeline)}</p>
      ${x.code?'<small>以下还原当时的实战选择。</small>':""}
      ${paras(x.lines)}
      ${x.extra.length?`<details class="j-details"><summary>再看本次选择的牌面依据</summary>${paras(x.extra)}</details>`:""}
      ${x.ron.length?ron(x.ron,roles):""}${x.routes?routes(x.routes):""}
      <aside><b>下次这么做</b><p>${e(x.tip)}</p></aside>
      <details class="j-details"><summary>看实战结算</summary><p>${e(x.result)}</p></details>
      <div class="j-origin">${btn("joriginal","重打此巡")}${btn("jwhole","从本局开始")}</div>
      <small>按当巡可见信息解读。训练差衡量 Miai C 偏好，不能换算成点数。下方可切换任意合法动作对比。</small></article>`;
  }
  return {calendar,record,recent,reason,lesson,mainAction,afterPack,backLabel,actionTag};
})();
if(typeof module!=="undefined" && module.exports)module.exports=JadeTraining;
