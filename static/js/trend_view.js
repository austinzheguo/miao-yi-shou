// Read-only view. Keep chart values numeric and never put archive text in HTML.
const TrendView = (() => {
  "use strict";
  const S=TrendStats, $=id=>document.getElementById(id), dialog=$("trendDialog");
  const name=["核心指标","攻守与流局","立直质量","副露效率","打点与损失","顺位表现"];
  const denLabel={n:"小局",open:"副露局",ri:"次立直",win:"次和牌",lost:"次放铳",
    draw:"次流局",closed:"门清未立直局",games:"场",rw:"次立直和牌",rl:"次立直放铳"};
  const sep=n=>Number.isFinite(n)?n.toLocaleString("zh-CN"):"—";
  const date=t=>new Date((t+28800)*1000).toISOString().slice(0,16).replace("T"," ");
  const short=t=>date(t).slice(5,10).replace("-","/");
  const rounded=(v,m)=>{
    const scale=m.unit==="点"?1:100;
    const n=Math.abs(v)*(m.unit==="%"?100:1)*scale;
    return Math.sign(v)*Math.round(n+Number.EPSILON*Math.max(1,n))/scale;
  };
  const fmt=(v,m,signed=false)=>{
    if(!Number.isFinite(v))return "—";
    const n=rounded(v,m)||0;
    const unit=signed&&m.unit==="%"?" 个百分点":m.unit;
    return (signed&&n>0?"+":"")+(m.unit==="点"?sep(n):n.toFixed(2))+unit;
  };
  const flow=(diff,m)=>!Number.isFinite(diff)||!m.dir||!rounded(diff,m)?"":diff*m.dir>0?"up":"down";
  const describe=(m,c)=>m.unit==="%"?sep(c[m.num])+" / "+sep(c[m.den])+" "+denLabel[m.den]:
    sep(c[m.den])+" "+denLabel[m.den];
  const widths=[10,20,30,50,100], ranges=[30,50,100,200];
  const opts=(items,cur)=>items.map(([v,t])=>`<option value="${v}" ${cur===v?"selected":""}>${t}</option>`).join("");
  const measure=id=>S.metrics.find(x=>x.id===id);
  let data,worker,loading=false,span=200,win=30,ref="self",id="lost",raw=false,even=true;
  let rows=[],metric,points=[],index=0,pin=false,chart,observer;
  try{const v=localStorage.getItem("miao.trend.reference");if(["all","elite","none","self"].includes(v))ref=v;}catch{}
  let preferred=ref;
  function level(pro){
    if(!pro)ref="self";
    else ref=preferred;
    if(dialog.open&&data&&!loading&&$("tdPlot"))render();
  }
  const refLabel=()=>ref==="all"?"王座南 · 魂天":"王座南 · 魂天 Lv10+";
  const link=n=>"https://amae-koromo.sapk.ch/player/"+data.owner+"/12?limit="+n;
  const closeBtn='<button type="button" data-td="close" class="td-close" aria-label="关闭图表诊断">×</button>';
  function note(msg,retry=false){
    dialog.innerHTML=`<div class="td-note"><h2 id="trendTitle">图表诊断</h2>${closeBtn}
      <p role="status">${msg}</p>${retry?'<button data-td="reload">重新读取</button>':""}</div>`;
  }
  function fail(message){
    loading=false;worker?.terminate();worker=null;
    if(dialog.open)note(message,true);
  }
  function open(){
    if(!dialog.open){
      if(typeof Workspace==="undefined")dialog.showModal();
      else Workspace.present(dialog);
    }
    if(loading)return;
    observer?.disconnect();loading=true;
    note("正在核对本机玩家的玉南牌谱与开局时间…");
    try {
      worker??=new Worker("/static/js/trend_loader.js?v=5.15.0");
      worker.onerror=()=>fail("无法加载统计程序，请刷新喵之一手后重试。");
      worker.onmessage=({data:d})=>{
        if(d.progress){const [n,total]=d.progress;note("正在本机统计新增原谱　"+n+" / "+total+" 场");return;}
        if(d.error){fail(d.error);return;}
        loading=false;
        if(!dialog.open)return;
        if(!d.rows.some(r=>r.c)){fail("没有可统计的本机玩家玉南原谱。请在电脑端「牌谱复盘 → 雀魂」同步该账号的四人玉南牌谱。");return;}
        data=d;render();
      };
      worker.postMessage("load");
    }catch(_){fail("本机统计程序启动失败。");}
  }
  dialog.addEventListener("close",()=>{
    if(dialog.open)return;
    observer?.disconnect();
    if(loading){worker?.terminate();worker=null;loading=false;}
  });
  const totalValue=(c,n,m)=>{
    const official=data.checks[n]?.[m.id];
    return Number.isFinite(official)?official:S.value(c,m);
  };
  function render(focus=""){
    const oldNav=$("tdNav")?.scrollTop||0;
    const pinned=pin&&focus?points[index]?.row:null;
    rows=data.rows.slice(-span);
    metric=measure(id);
    const m=metric, base=data.refs[ref], target=base?.values[id];
    // The range changes only which timestamps are shown. Earlier observations
    // still warm up the moving window, so a point keeps its value when zooming.
    points=S.moving(data.rows,m,win).slice(-span);
    const savedIndex=rows.indexOf(pinned);
    pin=savedIndex>=0;
    index=pin?savedIndex:points.length-1;
    const c=S.total(rows),n=rows.length,from=date(rows[0].t).slice(0,10),to=date(rows.at(-1).t).slice(0,10);
    const now=S.aggregate(data.rows,m,win),before=S.aggregate(data.rows,m,win,win);
    const cur=now.avg,prior=before.avg,full=totalValue(c,n,m);
    const change=cur!=null&&prior!=null?cur-prior:null,gap=cur!=null&&base?cur-target:null;
    const proof=data.checks[n],complete=c.games===n,missing=n-c.games;
    const sub=(d,word)=>d===null?"样本不足":`<span class="${flow(d,m)}">${word} ${fmt(d,m,true)}</span>`;
    const right=now.c.games<win?`仅有 ${now.c.games} / ${win} 场原谱`:now.den?describe(m,now.c):"没有符合条件的机会";
    const one=(title,value,small,cls)=>`<div class="td-number ${cls}"><span>${title}</span><strong>${fmt(value,m)}</strong><small>${small}</small></div>`;
    const group=i=>S.metrics.filter(x=>x.group===i);
    const select=(key,label,options)=>`<label>${label}<select id="${key}">${options}</select></label>`;
    const nav=name.map((label,i)=>`<section><h3>${label}</h3>${group(i).map(x=>
      `<button type="button" data-metric="${x.id}" aria-pressed="${x.id===id}"><span>${x.label}</span><b>${fmt(totalValue(c,n,x),x)}</b></button>`).join("")}</section>`).join("");
    const related=({lost:["ol","rl","closed"],ri:["first","good","rw"],open:["ow","ol","od"],
      ol:["open","ow","closed"],good:["multi","rt","rw"],tenpai:["draw","lost","fourth"]})[id]||
      [["lost","win","fourth"],["win","lost","net","closed"],["rt","good","rw","rl"],
       ["open","ol","ow","od"],["gain","loss","net","cost"],["rank","top","fourth","fly"]][m.group].filter(k=>k!==id).slice(0,3);
    const links=related.map(k=>{
      const x=measure(k), v=S.aggregate(data.rows,x,win).avg;
      return `<button data-td="related" data-key="${k}">${x.label} <b>${fmt(v,x)}</b> ›</button>`;
    }).join("");
    const low=now.den<30 && now.den>0 && m.den!=="games";
    const flags=[
      !data.catalog?"未载入同步目录，时间范围仅覆盖本机已核实的对局。":"",
      missing?`范围内有 ${missing} 场缺少可用原谱。汇总仅统计已核实的 ${c.games} 场，移动线遇缺口留空。`:"",
      cur==null?"本窗口数据不足或分母为零，暂不判定近期变化。":low?`近期只有 ${now.den} ${denLabel[m.den]}，单次结果就会明显影响均值。`:"",
      now.c.games===win&&cur!=null&&prior==null?"前一个同长度窗口样本不足。":""
    ].filter(Boolean).join(" ");
    const comparison=cur!=null&&prior!=null?!rounded(change,m)?"近期和前期持平。":
      `近 ${win} 场比此前 ${win} 场${change>0?"上升":"下降"} ${fmt(Math.abs(change),m,true).replace(/^\+/,"")}。`:"";
    const peer=!base||cur==null?"":!rounded(gap,m)?"与所选参考线接近。":
      `比所选参考线${gap>0?"高":"低"} ${fmt(Math.abs(gap),m,true).replace(/^\+/,"")}。`;
    dialog.innerHTML=`
    <header class="td-head">
      <div class="td-heading"><img src="/static/brand/miao-64.png?art=paw5" alt=""><div><h2 id="trendTitle">图表诊断</h2><p>本机玩家 · 四人玉南</p></div></div>
      <div class="td-controls">
        ${select("tdMetric","指标",name.map((label,i)=>`<optgroup label="${label}">${opts(group(i).map(x=>[x.id,x.label]),id)}</optgroup>`).join(""))}
        ${select("tdSpan","显示",opts(ranges.map(x=>[x,"近 "+x+" 场"]),span))}
        ${select("tdWin","移动平均",opts(widths.map(x=>[x,x+" 场"]),win))}
        ${select("tdRef","对照",opts([["self","本人前期"],["none","不显示参考线"],["all","王座南 · 魂天"],["elite","王座南 · 魂天 Lv10+"]],ref))}
      </div>
      <button class="td-refresh" type="button" data-td="reload" aria-label="重新读取最新牌谱" title="重新读取最新牌谱">↻</button>${closeBtn}
    </header>
    <div class="td-layout"><nav id="tdNav" aria-label="按主题选择指标"><div class="td-nav-key"><span>指标</span><span>所选范围</span></div>${nav}</nav>
    <main id="tdMain">
      <div class="td-cap"><h3>${m.label}</h3><span>${from} 至 ${to}　·　${c.games} 场 / ${sep(c.n)} 局</span></div>
      <p class="td-definition">${m.definition}</p>
      <div class="td-numbers ${base?"":"td-personal"}">
        ${one("近 "+win+" 场",cur,right,"td-current")}
        ${one("此前 "+win+" 场",prior,sub(change,"近期变化"),"")}
        ${base?one(refLabel(),target,sub(gap,"近期差距"),"td-target"):""}
        ${one("所选 "+n+" 场"+(complete?"":" · 有缺谱"),full,c.games?describe(m,c):"无有效数据","")}
      </div>
      <div class="td-figure">
        <div class="td-legend"><span><i></i>${win} 场移动平均</span>${base?'<span><i></i>魂天参考 '+fmt(target,m)+'</span>':ref==="self"?'<span><i></i>本人此前 '+win+' 场 '+(prior==null?'样本不足':fmt(prior,m))+'</span>':""}
          <label><input type="checkbox" id="tdRaw" ${raw?"checked":""}>显示单场值</label>
          <label title="每场等距排列，日期按实际开局时间标注"><input type="checkbox" id="tdEven" ${even?"checked":""}>跳过空白日期</label></div>
        <div id="tdPlot" tabindex="0" role="slider" aria-label="按开局时间查看对局，可用左右方向键逐场移动" aria-valuemin="1" aria-valuemax="${n}"></div>
        <div id="tdRead"></div>
      </div>
      <section class="td-advice"><h4>怎么看</h4><div>${comparison}${peer}${m.tip}
        ${flags?`<p class="td-caution">${flags}</p>`:""}</div></section>
      <div class="td-links"><span>相关指标 · 近 ${win} 场</span>${links}</div>
      <details id="tdSources"><summary>${proof?"牌谱屋同期数据已核对":"本机原谱统计"} · 口径和数据来源</summary>
        <p>横轴默认按开局顺序逐场等距排列，跳过没有对局的日期。日期取自实际开局时间（UTC+8）。取消勾选「跳过空白日期」可按实际时间间隔查看。点击图表锁定对局，再次点击解除。选择显示范围只缩放时间轴，近 ${win} 场及此前 ${win} 场始终按最近记录计算。移动线合并当场及之前共 ${win} 场的分子和分母。少于 ${win} 场、缺少原谱或分母为零时不画线。空心圆点表示有对应分母的单场值。</p>
        <p>${proof?`所选场次与 ${data.checkedOn} 获取的<a href="${link(n)}" target="_blank" rel="noopener noreferrer">雀魂牌谱屋 · 本机玩家玉南近 ${n} 场</a>一致。除推算的门清未立直放铳率外，所选范围汇总采用牌谱屋数值。`:`<a href="${link(span)}" target="_blank" rel="noopener noreferrer">雀魂牌谱屋 · 本机玩家</a>公开记录可能有延迟，本次按本机原谱计算。`}逐场值和移动平均按牌谱屋口径从本人原谱重算。点数汇总有取整差异。</p>
        ${base?`<p><a href="https://amae-koromo.sapk.ch/statistics/data-by-rank/16" target="_blank" rel="noopener noreferrer">牌谱屋 · 王座南年度活跃玩家</a>，${data.refs.date} 获取，${sep(base.players)} 人、${sep(base.games)} 人次、${sep(base.hands)} 小局。按指标分母加权，参考线是固定年度均值。不同房间的对手与局况不同，差距仅用于复盘选题。</p>`:ref==="self"?`<p>虚线取最近 ${win} 场之前的 ${win} 场本人均值，随窗口调整。缺少完整样本时不绘制。</p>`:""}
      </details>
    </main></div>`;
    $("tdNav").scrollTop=oldNav;
    observer?.disconnect();
    observer=new ResizeObserver(draw);
    observer.observe($("tdPlot"));
    draw();
    if(focus==="nav"){
      const selected=$("tdNav").querySelector('[aria-pressed="true"]');
      if(selected.offsetWidth){selected.focus({preventScroll:true}); selected.scrollIntoView({block:"nearest"});}
      else $("tdMetric").focus({preventScroll:true});
    }else if(focus)$(focus)?.focus({preventScroll:true});
  }

  const fix=v=>+v.toFixed(2);
  function draw(){
    const host=$("tdPlot");
    if(!host||!dialog.open)return;
    const w=host.clientWidth,h=host.clientHeight;
    if(w<120||h<80)return;
    const m=metric,goal=ref==="self"?S.moving(data.rows,m,win).at(-win-1)?.avg:data.refs[ref]?.values[id],pct=m.unit==="%";
    const left=m.unit==="点"?62:50,right=w-14,top=17,bottom=h-28;
    const a=rows[0].t,b=rows.at(-1).t;
    const position=i=>fix(rows.length===1?(left+right)/2:left+(right-left)*i/(rows.length-1));
    const x=(t,i)=>even?position(i):fix(a===b?(right+left)/2:left+(right-left)*(t-a)/(b-a));
    const values=[goal,...points.flatMap(p=>raw?[p.raw,p.avg]:[p.avg])].filter(Number.isFinite);
    const low=values.length?Math.min(...values):m.unit==="位"?1:0,high=values.length?Math.max(...values):m.unit==="位"?4:pct?1:100;
    const minGap=pct ? 0.04 : m.unit==="点" ? 150 : m.unit==="位" ? 0.3 : 1;
    const span=Math.max(high-low,minGap);
    let lo=low-(span-high+low)/2-span*.09,hi=high+(span-high+low)/2+span*.09;
    if(id!=="net")lo=Math.max(lo,m.unit==="位"?1:0);
    if(pct)hi=Math.min(1,hi);
    if(m.unit==="位")hi=Math.min(4,hi);
    const y=v=>fix(bottom-(bottom-top)*(v-lo)/(hi-lo));
    const steps=(hi-lo)/(h>250?5:4);
    const exp=10**Math.floor(Math.log10(steps));
    const tick=exp*[1,1.25,1.5,2,2.5,3,4,5,6,7.5,8,10].find(z=>exp*z>=steps);
    function axis(v){
      const num=Number((v*(pct?100:1)).toFixed(pct?1:2));
      return String(num)+(pct?"%":"");
    }
    const grid=[];
    for(let j=Math.ceil(lo/tick);j<=Math.floor(hi/tick);j++){
      const at=y(j*tick);
      grid.push(`<path class="td-grid" d="M${left} ${at}H${right}"/><text x="${left-8}" y="${at+4}" text-anchor="end">${axis(j*tick)}</text>`);
    }
    const ticks=rows.length===1||(!even&&a===b)?1:Math.max(2,Math.min(8,rows.length,Math.floor((right-left)/86)));
    for(let j=0;j<ticks;j++){
      const seq=ticks===1?0:Math.round(j*(rows.length-1)/(ticks-1));
      const t=even||ticks===1?rows[seq].t:a+(b-a)*j/(ticks-1),at=x(t,seq);
      const label=b-a<86400?date(t).slice(-5):short(t);
      grid.push(`<path class="td-guide" d="M${at} ${top}V${bottom}"/><text x="${at}" y="${bottom+20}" text-anchor="${ticks===1?"middle":j===0?"start":j===ticks-1?"end":"middle"}">${label}</text>`);
      if(a===b)break;
    }
    const rawDots=[],lines=[];let section=[];
    function flush(){
      if(!section.length)return;
      const pts=section.map(p=>p.join(",")).join(" ");
      if(section.length>1){
        lines.push(`<polygon fill="url(#tdFade)" points="${section[0][0]},${bottom} ${pts} ${section.at(-1)[0]},${bottom}"/><polyline class="td-trace" points="${pts}"/>`);
      }else lines.push(`<circle class="td-last" cx="${section[0][0]}" cy="${section[0][1]}" r="3.5"/>`);
      section=[];
    }
    for(const [i,p] of points.entries()){
      const at=x(p.row.t,i);
      // Only an undefined rolling value breaks the line, never time away from play.
      if(raw&&p.raw!==null)rawDots.push(`<circle class="td-scatter" cx="${at}" cy="${y(p.raw)}" r="${w<520?2:2.6}"/>`);
      if(p.avg==null){flush();continue;}
      section.push([at,y(p.avg)]);
    }
    flush();
    const last=points.at(-1);
    const lastDot=last.avg==null?"":`<circle class="td-last" cx="${x(b,points.length-1)}" cy="${y(last.avg)}" r="4"/>`;
    const begin=Math.max(0,rows.length-win),startX=x(rows[begin].t,begin);
    host.innerHTML=`<svg viewBox="0 0 ${w} ${h}" width="100%" height="100%" aria-hidden="true">
      <defs><linearGradient id="tdFade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4ae6c0" stop-opacity=".18"/><stop offset="1" stop-color="#4ae6c0" stop-opacity=".005"/></linearGradient></defs>
      <rect x="${startX}" y="${top}" width="${right-startX}" height="${bottom-top}" fill="#83e9d0" fill-opacity=".048"/>
      ${grid.join("")}${rawDots.join("")}
      ${Number.isFinite(goal)?`<path class="td-goal" d="M${left} ${y(goal)}H${right}"/>`:""}
      ${lines.join("")}${lastDot}<g id="tdCross"></g></svg>
      ${!lines.length?'<div class="td-no-line">没有满足窗口条件的均值，可缩短移动窗口</div>':""}
      <div id="tdTip" hidden></div>`;
    chart={x,y,top,bottom,w};
    read(index,pin);
  }
  function read(i,show=true){
    if(!chart||!$("tdCross"))return;
    index=Math.max(0,Math.min(i,points.length-1));
    const p=points[index],r=p.row,m=metric;
    const {x,y,top,bottom,w}=chart,at=x(r.t,index);
    const dot=(v,cls)=>v==null?"":`<circle class="${cls}" cx="${at}" cy="${y(v)}" r="4.5"/>`;
    $("tdCross").innerHTML=show?`<path d="M${at} ${top}V${bottom}" class="td-cursor"/>${dot(p.avg,"td-last")}${raw?dot(p.raw,"td-active"):""}`:"";
    const single=fmt(p.raw,m),rolling=fmt(p.avg,m),tip=$("tdTip"),stamp=date(r.t);
    const desc=r.c?describe(m,r.c):"无原谱";
    const detail=p.avg==null?(p.used<win?`有 ${p.used} / ${win} 场`:"无有效分母"):describe(m,{[m.num]:p.num,[m.den]:p.den});
    $("tdPlot").setAttribute("aria-valuenow",index+1);
    $("tdPlot").setAttribute("aria-valuetext",stamp+" 单场 "+single+" 移动平均 "+rolling);
    tip.hidden=!show;
    if(show){
      tip.innerHTML=`<strong>${stamp}</strong><div>单场 ${single} · ${desc}</div><div>${win} 场 ${rolling} · ${detail}</div>`;
      tip.style.left=Math.max(1,Math.min(w-tip.offsetWidth-1,at>w*.54?at-tip.offsetWidth-12:at+12))+"px";
    }
    const focus=document.activeElement?.dataset?.td;
    $("tdRead").innerHTML=`<div class="td-pick"><button type="button" aria-label="上一场" data-td="prev" ${!index?"disabled":""}>‹</button>
      <div><b>${stamp}</b><small>${r.c?(r.c.rank??"—")+" 位 · "+sep(r.score)+" 点":"未取得原谱"}</small></div>
      <button type="button" aria-label="下一场" data-td="next" ${index===points.length-1?"disabled":""}>›</button></div>
      <span>单场 <b>${single}</b> <small>${desc}</small></span>
      <span>移动平均 <b>${rolling}</b> <small>${detail}</small></span>
      <button type="button" data-td="replay" ${r.id?"":"disabled"}>查看本场 ↗</button>`;
    if(focus==="next"||focus==="prev")$("tdRead").querySelector('[data-td="'+focus+'"]')?.focus({preventScroll:true});
  }
  function nearest(e){
    const left=$("tdPlot").getBoundingClientRect().left;
    const at=e.clientX-left;
    let best=0,dist=Infinity;
    points.forEach((p,i)=>{const delta=Math.abs(chart.x(p.row.t,i)-at);if(delta<=dist){dist=delta;best=i;}});
    return best;
  }
  async function replay(){
    const key=points[index]?.row.id;
    if(!key)return;
    dialog.close();
    _applyDockModeUi("paipu");
    if(!paipuLibEntries.some(e=>e.id===key))await refreshPaipuLibrary();
    if(!paipuLibEntries.some(e=>e.id===key)){showToast("未找到记录，请重新读取牌谱库");return;}
    if(typeof ReviewDesk!=="undefined")ReviewDesk.close();
    setPaipuCleanMode(false);
    setPaipuLibFilter("majsoul");
    if(paipuLibExpandedId!==key)togglePaipuExpand(key);
    const row=Array.from($("paipuLibList").children).find(e=>e.dataset.entryId===key);
    row?.scrollIntoView({block:"start"});
    row?.querySelector('[data-action="expand"]')?.focus({preventScroll:true});
  }
  dialog.addEventListener("click",e=>{
    const btn=e.target.closest("button");
    if(btn?.dataset.metric){id=btn.dataset.metric;render("nav");return;}
    switch(btn?.dataset.td){
      case "related":id=btn.dataset.key;render("nav");$("tdMain").scrollTop=0;break;
      case "close":dialog.close();break;
      case "reload":open();break;
      case "prev":pin=true;read(index-1);break;
      case "next":pin=true;read(index+1);break;
      case "replay":replay();break;
    }
    if(e.target.closest("#tdPlot")){const i=nearest(e);pin=!(pin&&i===index);read(i,pin);}
  });
  dialog.addEventListener("change",e=>{
    const key=e.target.id,v=e.target.value;
    if(key==="tdEven"){even=e.target.checked;draw();return;}
    if(key==="tdRaw"){raw=e.target.checked;draw();return;}
    if(key==="tdMetric")id=v;
    else if(key==="tdSpan")span=Number(v);
    else if(key==="tdWin")win=Number(v);
    else if(key==="tdRef"){preferred=ref=v;try{localStorage.setItem("miao.trend.reference",v);}catch{}}
    else return;
    render(key);
  });
  dialog.addEventListener("pointermove",e=>{
    if(!pin&&e.pointerType!=="touch"&&e.target.closest("#tdPlot"))read(nearest(e));
  });
  dialog.addEventListener("pointerout",e=>{
    if(!pin&&e.target.closest("#tdPlot")&&!e.relatedTarget?.closest?.("#tdPlot"))read(points.length-1,false);
  });
  dialog.addEventListener("keydown",e=>{
    e.stopPropagation();
    if(e.target.id!=="tdPlot")return;
    const i={ArrowLeft:index-1,ArrowRight:index+1,Home:0,End:points.length-1}[e.key];
    if(i!==undefined){e.preventDefault();pin=true;read(i);}
    else if(e.key==="Enter"||e.key===" "){e.preventDefault();pin=!pin;read(index,pin);}
  });
  return {open,level};
})();
