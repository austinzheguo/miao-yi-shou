// One navigation surface for the adaptive plan, original lessons and the rolling
// local record. All new sets use one grading policy.
const TrainingHub=(()=>{
  "use strict";
  const skills=["riichi","guard","open","threat","call","place"];
  const names={guard:"门清对立直",riichi:"立直取舍",threat:"多副露压力",open:"开门后押退",call:"第一声鸣牌",place:"南三南四顺位"};
  const code={guard:"A",riichi:"B",threat:"C"};
  const lessonDay={guard:1,riichi:4,threat:7};
  const daily=["guard","guard","open","riichi","riichi","riichi","threat","threat","open","call",null,"place"];
  const hints={
    guard:"先找对每家立直者都安全的牌，再比较两条路线分别损失多少进张。",
    riichi:"先确定切哪张、听什么，再判断默听有没有役，立直能否换来足够打点。",
    threat:"先找已亮出的役牌和宝牌。对手再切一张，就重新检查自己的退路。",
    open:"自己副露后还有几向听？把继续进攻的收益和下一巡能否安全退出一起考虑。",
    call:"鸣完靠什么役和牌？先说出鸣后打哪张，再判断速度是否值得放弃门清。",
    place:"先算离三位差几分，再比较自摸、直击与流局听牌能否改变顺位。"
  };
  const escape=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const button=(a,t,primary=false,off=false)=>`<button type="button" data-ct="${escape(a)}" class="${primary?"ct-primary":""}" ${off?"disabled":""}>${escape(t)}</button>`;
  const fmt=n=>n.toLocaleString("zh-CN");
  const rate=r=>r?.n?(100*r.bad/r.n).toFixed(1)+"%":"—";
  const fraction=r=>r?.n?fmt(r.bad)+" / "+fmt(r.n):"暂无样本";
  const date=t=>new Date((t+8*3600)*1000).toISOString().slice(0,16).replace("T"," ");
  const ratio=r=>r?.n?r.good+" / "+r.n:"—";
  function session(selected=""){
    return {selected:skills.includes(selected)?selected:"",size:200,metric:"first",reports:new Map(),scope:null};
  }

  async function report(ctx,signal){
    async function query(window,scope_id){
      const res=await fetch("/api/growth/report",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({window,scope_id}),signal,cache:"no-store"});
      if(!res.ok)throw Error("读取成长报告失败");
      return res.json();
    }
    const size=ctx.size;
    // Discover this account's scope from the server. Never group players by nickname.
    if(!ctx.scope){
      const index=await query(30);
      const local=index.scope?.replace(/-catalog$/,"-local");
      const rolling=index.scopes?.find(x=>x.id===index.scope&&x.kind==="rolling"&&x.room==="玉南");
      if(!index.course || (!rolling&&!index.scopes?.some(x=>x.id===local&&x.kind==="local"&&x.room==="玉南")))
        throw Error("没有可核对的玉南原谱");
      ctx.scope=rolling?.id||local;
    }
    const d=await query(size,ctx.scope);
    if(!d.course||d.scope!==ctx.scope||d.window!==size||!d.total?.ready||
       !skills.every(k=>d.total.scenes?.[k]?.first))throw Error("当前实战样本不可用");
    return d;
  }

  function rank(d,metric){
    const rows=skills.map(k=>{
      const x=d?.total.scenes[k];
      const r=!x?null:metric==="first"?x.first:{n:x.hands,bad:x.bad_hands,bad_games:x.bad_games};
      return {k,r,eligible:!!r && r.n>=20 && r.bad_games>=2};
    });
    return rows.sort((a,b)=>Number(b.eligible)-Number(a.eligible) ||
      (b.r?.bad/b.r?.n||0)-(a.r?.bad/a.r?.n||0) || (b.r?.bad_games||0)-(a.r?.bad_games||0));
  }
  function data(s){
    const {reports,size,metric,selected}=s.context;
    const report=reports.get(size);
    const rows=rank(report,s.view===0?"first":metric);
    const top=rows.find(x=>x.eligible);
    const focus=rows.find(x=>x.k===selected)||top||rows.find(x=>unit(s,x.k)?.available||extra(s,x.k)?.pool)||rows[0];
    const cases=(metric==="first"?report?.first_examples:report?.examples)?.[focus.k]||[];
    return {report,rows,top,focus,cases:cases.filter(c=>c.stamp&&c.entry_id&&Number.isInteger(c.event))};
  }
  function extra(s,k){return s.menu?.topics.find(t=>t.code===code[k]);}
  function unit(s,k){return s.units.find(u=>u.id===k);}
  // The original course serves at most three positions, even in a larger backlog.
  const redoLabel=u=>"错题重练 · "+Math.min(3,u.bad)+" 题";
  const pendingLabel=u=>u.bad?" · 待重练 "+u.bad+" 题":"";
  function exercise(s,k){
    const t=extra(s,k), u=unit(s,k),i=s.units.indexOf(u);
    if(u?.available&&u.progress?.status==="due")return ["blind","先做隔日盲测"];
    if(u?.available&&u.bad)return ["redo-"+i,redoLabel(u)];
    if(t?.pool&&t.left)return ["jextra-"+t.code,"实战加练 · "+Math.min(4,t.left)+" 题"];
    if(u?.available && u.done<u.available)return ["unit-"+i,"原题精练 · "+Math.min(3,u.available)+" 题"];
    if(u?.available && u.progress)return ["fresh-"+i,"同类新题 · 2 题"];
    if(t?.pool)return ["jextra-"+t.code,"再练一组"];
    if(u?.available)return ["unit-"+i,"重练本课"];
    return null;
  }
  function navigation(s){
    const d=s.menu;
    const times=(d?.review||0)+s.units.reduce((n,u)=>n+u.bad,0);
    return `<nav class="th-nav" aria-label="训练内容">${["两周计划","薄弱项","记录与复练"].map((name,i)=>
      `<button type="button" data-ct="jview-${i}" aria-pressed="${s.view===i}">${name}${i===2&&times?`<span>${times}</span>`:""}</button>`).join("")}
      <button type="button" data-lab-open="transfer" aria-haspopup="dialog">实战追踪</button>
      ${s.menu?.adaptive?.primary?'<button type="button" data-ct="jfocus-mix">实战混练</button>':""}</nav>`;
  }
  function due(s){
    const pending=s.course?.pending||0,d=s.menu?.due||0;
    if(!pending&&!d)return "";
    return `<div class="th-due"><span>${[d?d+" 道待巩固题已隔日":"",pending?pending+" 课可盲测":""].filter(Boolean).join(" · ")}</span>
      ${d?button("jreview","隔日复练"):""}${pending?button("blind","开始隔日盲测",true):""}</div>`;
  }
  function reviews(s){
    const q=s.menu?.daily;
    if(!q)return "";
    if(q.error)return '<p class="th-alert">'+escape(q.error)+'</p>';
    const local=typeof PracticeBook!=="undefined"&&PracticeBook.daily?.();
    const groups=[["archive","近 200 场玉南"],["dojo","全局对战"]];
    const all=groups.reduce((sum,[id])=>sum+q[id].due,0)+(local?.due||0);
    const line=groups.map(([id,name])=>{
      const x=q[id],n=x.items.length;
      return `<div><b>${name}</b><small>到期 ${x.due} · 未练 ${x.new} · 今日已练 ${x.done}</small>
        ${n?button("today-"+id,(x.due?"先复习":"自由切")+" · "+n+" 题"):"<small>暂无待练</small>"}</div>`;
    }).join("");
    const stamp=q.latest?new Date((q.latest+28800)*1000).toISOString().slice(0,16).replace("T"," "):"待同步";
    const due=s.menu.due||0;
    return `<section class="rv-daily">
      <div class="rv-caption"><strong>今日复习</strong><span>最新玉南 ${stamp}</span></div>
      <div class="rv-groups">${line}<div><b>普通何切</b>${local&&!local.error?`<small>本浏览器 · 到期 ${local.due} / ${local.total}</small>${local.due?button("today-local","复练下一题"):"<small>"+(local.next?"下次 "+escape(local.next):"暂无待练")+"</small>"}`:"<small>本地错题本不可用</small>"}</div>
      <div><b>计划与专项</b><small>已隔日 ${due} · 盲测 ${s.course?.pending||0} 课</small>${due?button("jreview","隔日复练"):s.course?.pending?button("blind","隔日盲测"):button("jview-1","练薄弱项")}</div></div>
      <details><summary>${all?"到期优先 · 每局最多一题":"暂无到期的普通何切或对局错题"} · 复习规则</summary>
      <p>玉南取近 200 场本人的原谱，较早到期题也会保留。全局取已归档的本人对战。计划待巩固的同一巡优先留在计划里。升级前可核对的同版计划题只记为练过，保留原成绩，不补算连对。四选一、看暗牌或标记犹豫后次日自由切，不增加独立答对次数。自由切每日首次计入，连续通过后间隔 1、3、7、14、30 天。提前练不改进度。</p>
      <p>计划接管 ${q.archive.linked} 道原谱题。${s.menu.steps_only?"另有 "+s.menu.steps_only+" 道计划或加练题最终动作通过，但推理仍有分歧。":""}玉南及全局中，有 ${q.archive.consolidate+q.dojo.consolidate} 题待巩固，${q.archive.verify+q.dojo.verify} 题已连续答对至少两次，可用同类新题验证。</p>
      <p>普通何切保留在当前浏览器。原题通过后再做同类新题，到「实战追踪」查看练后数据。历史成绩与当前评分分别保留。</p></details>
    </section>`;
  }
  function meter(d){
    return `<section class="th-progress"><div class="th-between"><b>已完成 ${d.days_done} / 14 天</b><span>${d.completed} / 108 题次</span></div>
      <progress aria-label="计划进度" max="108" value="${d.completed}"></progress>
      <small>${d.adaptive?"28 组本人实战 · 最后两天 12 题独立盲测":"80 道计划题，含 12 道盲测题。另有 120 道加练题。"}</small></section>`;
  }
  function unavailable(s){
    return `<div class="th-card"><h3>两周计划暂不可用</h3><p>${escape(s.planError||"请先在牌谱库核对训练原谱。")}</p>${button("threload","重新核对")} ${button("jview-1","按薄弱项练习",true)}</div>`;
  }
  function note(s,a){
    if(a.report)return "";
    return s.context.failed?`<div class="th-alert" role="status">暂时无法核对实战数据。仍可选课练习。 ${button("threfresh","重试")}</div>`:
      '<div class="th-loading" role="status">正在核对本机玉南逐巡记录…</div>';
  }
  function adaptive(s){
    const d=s.menu, m=d.adaptive, day=d.days[s.day-1];
    const exam=s.day>=13;
    const panels=day.steps.map((g,i)=>{
      const info=m.scores[g.skill];
      if(!info)return "";
      const line=(bad,n)=>n?fmt(bad)+" / "+fmt(n)+"（"+rate({bad,n})+"）":"样本不足";
      return `<section class="th-signal"><div class="th-between"><b>${i+1}　${escape(g.label)}</b><small>${g.done?"已完成":g.locked?"已固定":"待练"}</small></div>
        <small>首次分歧　${line(info.bad,info.first)}<br>后续分歧　${line(info.later_bad,info.later)}</small>
        ${info.cue?`<div class="lx-cue"><b>错因重点 · ${escape(info.cue.title)}</b><small>可选实战题 ${info.cue.cases} 手${info.cue.miss?" · 近期未通过 "+info.cue.miss+" 题 · 权重 +"+info.cue.boost+"%":" · 依据实战分歧"}</small></div>`:""}
        <div>${info.practiced?`近期练过 ${info.practiced} 题 · ${info.unresolved?"待巩固 "+info.unresolved+" 题":"已全部通过"}${info.marked?" · 犹豫 "+info.marked+" 题":""}`:"暂无作答，先根据实战安排"}</div></section>`;
    }).join("");
    const sample=m.ready===200?"近 200 场玉南":`近 ${m.window} 场玉南 · 已分析 ${m.ready} 场`;
    const why=exam?`<section class="th-side"><b>独立盲测</b><p>先独立做完两组。这里只显示进度，交卷后再看专题和每巡讲解。</p></section>`:
      `<section class="th-side th-priority"><div class="th-between"><h3>排课依据</h3><small>${sample}</small></div>
      ${panels||"<p>保留原组安排，成绩继续计入后续排课。</p>"}
      <details><summary>如何调整训练量？</summary>
      <p>每个小局首次、后续同类判断分别统计明显分歧次数与机会数。优先练分歧率高的项目，样本少时降低影响。</p>
      <p>每项取最近 24 道训练题，同题只看最新成绩。明显分歧、中间档和标记犹豫都会增加练习量。当天尽量练两项，先前的错题可隔两个训练日再出现。</p>
      <p>错因按可见差异分类。优先练最近 24 题中反复出现、仍有同类原谱的错因，每道未通过题为该项增加 4% 权重，上限 15%。无作答时按剩余错题数量选择。只调整新练习，盲测不按错因挑题。</p>
      <p>已完成或已开组的题目固定。这里显示最新数据，薄弱项页的筛选不会改变排课范围。</p></details>
      ${button("thweak","查看六项并加练 ›")}</section>`;
    return `<div class="th-plan"><div class="th-schedule">
      ${m.fallback?'<p class="ct-alert">部分场景原谱不足，'+m.fallback+' 组暂用原计划补位。同步并完成复盘后再打开训练即可重排。</p>':""}
      ${JadeTraining.calendar(s)}</div><aside>${meter(d)}${why}</aside></div>`;
  }
  function plan(s,a){
    const d=s.menu;
    if(!d)return unavailable(s);
    if(d.adaptive)return adaptive(s);
    const {top,report}=a, day=s.day;
    const k=daily[day-1]||top?.k;
    const action=exercise(s,k);
    const second=day>=13?
      `<section class="th-side"><b>独立盲测</b><p>先完成今天两组，再查看答案和专项建议。每题只统计第一次提交。</p></section>`:
      `<section class="th-side"><div class="th-label">跟着今天练 · 自选</div>
        ${k?`<h3>${names[k]}</h3><p>${hints[k]}</p>${action?button(...action):""}`:"<p>今天可以从六项实战判断中任选一项加练。</p>"}</section>
        <section class="th-side th-priority"><div class="th-label">实战优先项 · 每局首次</div>
        ${note(s,a)}${top?`<div class="th-between"><h3>${names[top.k]}</h3><b>${rate(top.r)}</b></div>
        <p>最近 ${report.total.ready} 场已分析的玉南中，${fmt(top.r.n)} 局有机会，${fmt(top.r.bad)} 局首次判断出现明显分歧。</p>`:report?"<p>还没有满足推荐条件的专项。</p>":""}
        ${button("thweak","查看六项并加练 ›")}</section>`;
    return `<div class="th-plan"><div class="th-schedule">
        ${d.ready<d.total?'<p class="ct-alert">部分原谱或评分缺失。可先练已就绪的组。</p>':""}
        ${JadeTraining.calendar(s)}</div>
        <aside>${meter(d)}${second}</aside></div>`;
  }
  function progress(p){
    if(!p)return "";
    return `<div class="aug-report"><small>妙手 / 作答${p.status==="scheduled"?" · 次日起可盲测":p.status==="due"?" · 盲测已到期":""}</small><dl>
      ${[["first","原题首答"],["repeat","原题重练"],["fresh","同类新题"],["check","隔日盲测"]].map(([k,v])=>
        `<div><dt>${v}</dt><dd>${ratio(p[k])}</dd></div>`).join("")}</dl></div>`;
  }
  function unitActions(s,u){
    const i=s.units.indexOf(u);
    const label=u.done>=u.available?"重练原题":u.done?"继续原题":"开始原题";
    return `<div class="th-actions">${u.bad?button("redo-"+i,redoLabel(u),false,!u.available):""}
      ${button("unit-"+i,u.available?label:"暂缺原题",!extra(s,u.id)?.pool,!u.available)}
      ${u.progress?button("fresh-"+i,"同类新题",false,!u.available):""}</div>`;
  }
  function detail(s,a){
    const {focus:{k,r},cases}=a;
    const scheduled=s.menu?.adaptive?s.menu.days.filter(d=>d.steps.some(g=>g.skill===k)):null;
    const target=scheduled?.find(d=>d.steps.some(g=>!g.done&&g.skill===k))||scheduled?.[0];
    const u=unit(s,k),t=extra(s,k);
    const cue=s.menu?.adaptive?.scores?.[k]?.cue;
    const desc=typeof GrowthReport!=="undefined"?GrowthReport.topics[k]?.[1]:"";
    const scene=a.report?.total.scenes[k];
    const later=scene?scene.bad_hands-scene.first.bad:0;
    const lateText=later>0?`出现明显分歧的 ${fmt(scene.bad_hands)} 局中，有 ${fmt(later)} 局到第 2 次或更晚的同类判断才出问题。复盘时记得往后看几巡。`:"";
    return `<section class="th-card th-detail" aria-label="专项练习">
      <div class="th-between"><h3>${names[k]}</h3>${r?.n?`<span class="th-figure">${fraction(r)}　·　${rate(r)}</span>`:""}</div>
      <small>${escape(desc)}</small>
      <div class="th-instruction">${escape(t?.guide||hints[k])}${lateText?`<small>${lateText}</small>`:""}</div>
      ${cue?`<div class="lx-cue"><b>错因重点 · ${escape(cue.title)}</b><small>${cue.miss?"近期 "+cue.miss+" 题仍需巩固。":"近期实战可选 "+cue.cases+" 题。"}本项加练会优先取同类实战，并穿插对照题。</small></div>`:""}
      ${s.menu?.adaptive?.primary?`<div class="th-block th-between"><div><b>近期实战</b><small>避开计划原题 · 交卷后更新薄弱项与复练</small></div>${button("jfocus-"+k,"练这一项",true)}</div>`:""}
      ${t?`<div class="th-block"><div class="th-between"><div><b>原库加练</b><small>未练 ${t.left} / ${t.pool} 题${t.first?.n?" · 计划与加练首答妙手 "+ratio(t.first):""}</small></div>
        ${button("jextra-"+t.code,t.left?"加练 "+Math.min(4,t.left)+" 题":"再练一组",true,!t.pool)}</div></div>`:""}
      ${u?`<div class="th-block"><b>原题精练 · ${escape(u.title)}</b>
        <small>已练 ${u.done} / ${u.total}　最近首选或近优 ${u.good}${pendingLabel(u)}${u.available<u.total?"　可用 "+u.available+" 题":""}</small>
        ${unitActions(s,u)}
        <details><summary>查看课题讲解与选题依据</summary>
          <p>${escape(u.guide)}</p><small>原报告 · 截至 2026-12-17，文中“本机”指最初的 11 场。</small><p>${escape(u.evidence)}</p></details></div>`:""}
      ${cases.length?`<div class="th-block"><b>重打近期实战</b><small>还原当巡，独立重打不计课程进度。</small>
        <div class="th-examples">${cases.map((c,i)=>button("thexample-"+i,date(c.start).slice(5,10)+" · "+c.label+" · "+c.turn+"巡")).join("")}</div></div>`:""}
      ${u?.progress?`<details class="th-history"><summary>本项成绩${u.progress.status==="scheduled"?" · 次日起可盲测":u.progress.status==="due"?" · 盲测已到期":""}</summary>${progress(u.progress)}</details>`:""}
      ${scheduled?(target?button("thday-"+target.day,"查看第 "+target.day+" 天的计划 ›"):""):
        lessonDay[k]&&s.menu?button("thday-"+lessonDay[k],"查看第 "+lessonDay[k]+"–"+(lessonDay[k]+2)+" 天的计划 ›"):""}</section>`;
  }
  function selector(prefix,list,chosen){
    return `<div class="th-segment">${list.map(([key,text])=>`<button type="button" data-ct="${prefix}-${key}" aria-pressed="${chosen===key}">${text}</button>`).join("")}</div>`;
  }
  function weak(s,a){
    const {metric,size}=s.context;
    const {top,rows,focus,report}=a,p=report?.total;
    const label=metric==="first"?"每个小局只看第一次同类机会。":"每局任一同类选择有明显分歧就计入。机会越多越容易计入，不同场景需分别看。";
    return `<div class="th-filters">
      ${selector("thsize",[[50,"近 50 场"],[200,"近 200 场"]],size)}
      ${selector("thmetric",[["first","每局首次"],["hand","整局表现"]],metric)}
      ${button("threfresh","刷新")}</div>
      <div class="th-weak"><div class="th-ranking">
        <div class="th-between"><b>实战明显分歧率</b><small>分歧局 / 有机会的小局</small></div>
        ${note(s,a)}
        <div class="th-options">${rows.map(({k,r})=>{
          const active=focus.k===k;
          return `<button type="button" class="th-skill" data-ct="thfocus-${k}" aria-pressed="${active}">
            <span>${names[k]}${top?.k===k?"<em>优先</em>":""}</span><small>${r?fraction(r):""}</small><strong>${rate(r)}</strong>
            <i aria-hidden="true" style="width:${r?.n?100*r.bad/r.n:0}%"></i></button>`;
        }).join("")}</div>
        ${p?`<p class="th-caption">${report.scopes?.find(x=>x.id===report.scope)?.kind==="rolling"?"同步玉南":"本机玉南"} · 已分析 ${p.ready} / ${p.n} 场<br>最新开局 ${date(p.newest)}</p>`:""}
        <p class="th-caption">${label}至少 20 局有机会、分歧涉及至少 2 场才参与优先排序。场景可能重叠。</p>
        <p class="th-caption">加练和原题不推进训练日。原题或同类新题交卷后，次日起可盲测。</p>
        </div>${detail(s,a)}</div>`;
  }
  function breakdown(s){
    const rows=Object.entries(s.menu?.reasoning||{});
    if(!rows.length)return "";
    return `<section class="rv-daily"><div class="rv-caption"><strong>分步推理记录</strong><span>本版计划与加练</span></div>
      <div class="think-stats">${rows.map(([k,x])=>`<div><span>${escape(k)}</span><b>${x.ok} / ${x.n}</b></div>`).join("")}</div>
      <small>按交卷时实际核对的步骤累计。分子为与牌面事实或同路线妙手标准吻合的次数，主观思路不计分。</small></section>`;
  }
  function records(s){
    const d=s.menu;
    return `<div class="th-records"><section class="th-card"><h3>两周计划与实战加练</h3>
      ${d?JadeTraining.record(d):unavailable(s)}</section>
      <section class="th-card"><h3>六项原题与隔日盲测</h3>
        <p class="th-caption">原题按最近一次成绩安排重练。同类新题与隔日盲测单独记录。再练同一项会把该项盲测顺延至次日。</p>
        ${s.units.map((u,i)=>`<div class="th-row"><div><b>${escape(names[u.id]||u.title)}</b><small>已练 ${u.done} / ${u.total} · 妙手 ${u.good}${pendingLabel(u)}
          ${u.progress?.status==="scheduled"?" · 次日可测":u.progress?.status==="due"?" · 已到期":""}</small></div>
          <div class="th-actions">${u.bad?button("redo-"+i,redoLabel(u),false,!u.available):""}${button("thfocus-"+u.id,"详情")}</div></div>`).join("")}
        <p class="th-caption">隔日盲测从到期课程中随机抽取两道陌生题，交卷后才揭晓主题。两周计划的末两天另设独立盲测。</p></section></div>`;
  }
  function render(s){
    const a=data(s);
    const errors=s.courseError?`<div class="th-alert">${escape(s.courseError)} ${button("threload","重新核对")}</div>`:"";
    return `<div class="j-menu th-hub">${navigation(s)}${errors}
      ${s.menu?.adaptive?`<div class="tm-strip"><b>Miai C</b><span>玉南已分析 ${s.menu.adaptive.primary||0} / ${s.menu.adaptive.window} 场</span><span>${s.view===2&&s.menu.by_teacher?`计划及加练 · 本版 ${s.menu.by_teacher.miai} 次 · 历史 ${s.menu.by_teacher.history} 次`:"原有进度已保留"} </span></div>`:""}${s.menu?.daily&&s.view!==1?reviews(s):due(s)}
      ${s.view===1?weak(s,a):s.view===2?breakdown(s)+records(s):plan(s,a)}</div>`;
  }
  return {session,report,rank,render,data,exercise,skills};
})();
if(typeof module==="object"&&module.exports)module.exports=TrainingHub;
