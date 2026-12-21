// Work with a single public opening at a time. The trace is a separate,
// deliberate reveal. No actual hand result enters a threshold or a quiz.
const SouthTraining = (()=>{
  const P=typeof Placement==="undefined"?require("./placement.js"):Placement;
  const names=["我","下家","对家","上家"], winds="东南西北";
  const esc=x=>paipuHtml(x);
  const fmt=x=>x.toLocaleString("zh-CN");
  const signed=x=>x===0?"±0":(x>0?"+":"−")+fmt(Math.abs(x));
  const absolute=(ctx,i)=>(ctx.pov+i)%4;
  const goalName=(rank,chase)=>(chase?["","争一","追二","追三"][rank-1]:["","守一","保二","守三"][rank]);
  function context(rd,seat){
    return P.situation({round_label:rd.label,oya:(rd.oya+4-seat)%4,honba:rd.honba,
      kyotaku:rd.kyotaku,scores:rd.scores.map((_,i)=>rd.scores[(seat+i)%4])},
      {pov_seat:seat,game_mode:"4p-red-half"});
  }
  // A fall can happen even when the selected rival is not the winner.
  // Test all four resulting scores, not just the nominal gap to that seat.
  function cases(ctx,chase,deposit=false){
    const rival=ctx.byRank[ctx.rank+(chase?-2:0)];
    const routes=[rival,...ctx.byRank.filter(i=>i!==0 && i!==rival)].map(i=>
      chase?[0,i,"直击"+names[i]]:[i,0,"放铳给"+names[i]]);
    const winner=chase?0:rival;
    routes.splice(1,0,[winner,winner,names[winner]+"自摸"]);
    const succeeds=result=>chase?result.rank<ctx.rank:result.rank>ctx.rank;
    return routes.map(([w,p,label])=>{
      const payments=P.sheet(ctx,w,p);
      const settle=pay=>P.settle(ctx,w,p,pay,!chase && deposit);
      // A child tsumo can first overtake us, then push the dealer below
      // us as its price rises. Never extrapolate from the first crossing.
      const bands=[];
      payments.forEach((pay,i)=>{
        if(!succeeds(settle(pay)))return;
        if(bands.at(-1)?.[1]===i-1)bands.at(-1)[1]=i;
        else bands.push([i,i]);
      });
      const index=bands[0]?.[0]??-1;
      return {winner:w,payer:p,label,payments,settle,succeeds,index,bands};
    });
  }
  const cost=(r,i)=>i<0?"各档均不满足":r.payments[i].label;
  function choices(r){
    // Rotate the size of the lower distractors to avoid always placing the
    // answer in the middle. The last choice is always the out-of-range case.
    const n=r.payments.length, k=r.index<0?n:r.index;
    const low=Math.max(0,Math.min(k-(k*7+n)%4,n-4));
    return [low,low+1,low+2,low+3,-1];
  }
  let dialog,body,foot,notice,state,loading;
  const btn=(key,label,css="",extra="")=>`<button type="button" data-st="${key}" class="${css}" ${extra}>${label}</button>`;
  const toggle=(key,label,on)=>btn(key,label,"",`aria-pressed="${on}"`);
  const option=(key,label,on)=>`<option value="${key}" ${on?"selected":""}>${label}</option>`;
  function mount(){
    if(dialog)return;
    dialog=document.createElement("dialog");
    dialog.id="southDialog";
    dialog.setAttribute("aria-labelledby","stTitle");
    dialog.innerHTML=`<header><div><small>四麻半庄 · <span id="stName"></span></small>
      <h2 id="stTitle">南场追分</h2></div>
      <nav aria-label="复盘视图"></nav>${btn("close","×","st-close",'aria-label="关闭南场追分"')}</header>
      <div id="stBody"></div><div id="stNotice" role="status" hidden></div><footer></footer>`;
    document.body.appendChild(dialog);
    body=dialog.querySelector("#stBody");
    notice=dialog.querySelector("#stNotice");
    foot=dialog.querySelector("footer");
    dialog.addEventListener("click",click);
    dialog.addEventListener("change",change);
    dialog.addEventListener("cancel",e=>{e.preventDefault();close();});
  }
  function close(){
    loading?.abort();
    state=loading=null;
    dialog.close();
    body.innerHTML=foot.innerHTML="";
  }
  function message(text="",error=false){
    notice.hidden=!text;
    notice.classList.toggle("st-error",error);
    notice.textContent=text;
  }
  function wait(on){
    for(const node of dialog.querySelectorAll("button:not(.st-close), select, input"))node.disabled=on;
    dialog.setAttribute("aria-busy",String(on));
  }
  async function send(path,params,label,done){
    loading?.abort();
    const req=loading=new AbortController();
    const timer=setTimeout(()=>req.abort(),90000);
    message(label);
    wait(true);
    try{
      const response=await fetch("/api/south/"+path,{method:"POST",
        body:JSON.stringify(params),headers:{"Content-Type":"application/json"},signal:req.signal});
      const data=await response.json();
      if(!response.ok)throw Error(typeof data.detail==="string"?data.detail:"请求未通过校验，请重新选局。");
      if(loading!==req || !state)return;
      message();
      wait(false);
      await done(data);
    }catch(e){
      if(loading!==req || !state)return;
      wait(false);
      if(!state.menu)foot.innerHTML=btn("reload","重新读取","st-primary");
      message(e.name==="AbortError"?"请求超时，请稍后重试。":
        e instanceof TypeError?"无法完成请求，请检查本机服务。":e.message,true);
    }finally{
      clearTimeout(timer);
      if(loading===req)loading=null;
    }
  }
  function open(entry_id,seat,hand=null){
    mount();
    state={source:{entry_id,seat},view:"practice"};
    body.innerHTML=foot.innerHTML=dialog.querySelector("nav").innerHTML="";
    dialog.querySelector("#stName").textContent="本机牌谱";
    if(!dialog.open)dialog.showModal();
    return send("menu",state.source,"正在读取开局点数…",data=>{
      state.menu=data;
      state.source.stamp=data.stamp;
      dialog.querySelector("#stName").textContent=data.name+" 视角";
      install(data.opening);
      if(hand!=null && data.opening?.hand!==hand){
        if(data.hands.some(h=>h.hand===hand))return choose(hand);
        message("该局不在南二及以后的记录中。请选择其他小局。",true);
      }
    });
  }
  function install(rd){
    const ctx=rd?context(rd,state.source.seat):null;
    if(rd && !ctx)throw Error("开局点数或庄家记录不完整。");
    const chase=ctx && (ctx.rank===4 || (ctx.rank>1 &&
      ctx.scores[ctx.byRank[ctx.rank-2]]-ctx.scores[0] <= ctx.scores[0]-ctx.scores[ctx.byRank[ctx.rank]]));
    Object.assign(state,{view:"practice",hand:rd,ctx,chase,deposit:false,route:0,answer:null});
    render(true);
  }
  function choose(hand){
    if(hand===state.hand?.hand){
      state.view="practice";render(true);return;
    }
    return send("opening",{...state.source,hand},"正在读取开局点数…",install);
  }
  function render(reset=false){
    const s=state;
    message();
    const practice=s.view==="practice";
    const top=reset?0:body.scrollTop;
    dialog.querySelector("nav").innerHTML=toggle("practice","点差练习",practice)+
      toggle("trace",s.trace?"全场轨迹":"揭晓全场轨迹",!practice);
    if(practice)exercise(s);
    else timeline(s.trace);
    body.scrollTop=top;
  }
  function scoreCards(ctx,rival){
    return ctx.byRank.map((i,k)=>{
      const d=ctx.scores[i]-ctx.scores[0];
      return `<div class="${i===0?"st-me":i===rival?"st-rival":""}">
        <span>${k+1} 位 · ${names[i]}${i===ctx.dealer?" · 庄":""}</span>
        <strong>${fmt(ctx.scores[i])}</strong><small>${i===0?"起始"+winds[ctx.pov]+"位":d?signed(d):
          "同点"+(absolute(ctx,i)<ctx.pov?"在我前":"在我后")}</small></div>`;
    }).join("");
  }
  function exercise(s){
    const {menu,hand,ctx,chase,deposit,route,answer}=s;
    if(!ctx){
      body.innerHTML=`<p>这份牌谱没有南二及以后的记录。可揭晓全场轨迹，回到已有的小局重打。</p>`;
      foot.innerHTML=btn("trace","揭晓全场轨迹","st-primary");return;
    }
    const rival=ctx.byRank[ctx.rank+(chase?-2:0)];
    const gap=Math.abs(ctx.scores[0]-ctx.scores[rival]);
    const rows=cases(ctx,chase,deposit), r=rows[route];
    const ready=answer!==null;
    const goal=chase?(ctx.rank===2?"升至首位":"升至第 "+(ctx.rank-1)+" 位或更高"):
      (ctx.rank===1?"失去首位":"跌出前 "+ctx.rank+" 位");
    const targets=[false,true].filter(v=>v?ctx.rank>1:ctx.rank<4).map(v=>
      toggle(v?"up":"hold",goalName(ctx.rank,v),chase===v)).join("");
    const tie=ctx.pov<absolute(ctx,rival)?"同点我在前":"同点对方在前";
    const costNote= r.winner===r.payer?(r.winner===ctx.dealer?"庄家自摸，显示每家支付":"子家自摸，按子家 / 庄家支付"):"按荣和点数";
    body.innerHTML=`<div class="st-line"><label>开局
      <select id="stHand">${menu.hands.map(h=>option(h.hand,esc(h.label),hand.hand===h.hand)).join("")}</select></label>
      <span>${ctx.honba} 本场 · 供托 ${ctx.pot} 根</span><div class="st-tabs">${targets}</div></div>
      <div class="st-scores">${scoreCards(ctx,rival)}</div>
      <div class="st-gap"><b>${goalName(ctx.rank,chase)} · ${names[rival]}${gap?(chase?"领先你 ":"落后你 ")+fmt(gap)+" 点":"与你同点"}</b>
      <span>${tie}，按起始东南西北排序</span></div>
      <section><div class="st-line"><label>局面 <select id="stRoute">
      ${rows.map((row,i)=>option(i,row.label,i===route)).join("")}</select></label>
      ${chase?"":ctx.scores[0]<1000?"<small>不足 1,000 点，无法立直</small>":
        `<label><input type="checkbox" id="stStick" ${deposit?"checked":""}>假设我已立直成立${deposit?" · 交棒后 "+P.afterStick(ctx)+" 位":""}</label>`}</div>
      <h3>${r.label}，最低多少点会让我${goal}？</h3>
      <small>${costNote}，算至单倍役满。选项不含本场，结算计入本场与供托。</small>
      ${ready?feedback(ctx,r,s,rival):`<div class="st-answers">${choices(r).map(i=>btn("pick:"+i,cost(r,i))).join("")}</div>
        <div class="st-note">只算本局单家和牌后的即时顺位，暂不考虑手牌能否做到。${btn("reveal","直接看条件","st-link")}</div>`}</section>
      ${ready?comparison(ctx,rows,chase,route,deposit):""}
      <p class="st-note">用同局牌姿练三组点差，Miai C 会重评你与${names[rival]}点数变化后的选择。变式保留当巡之前的实战动作，不套用算分假设。</p>`;
    foot.innerHTML=`<span>${esc(hand.label)} · 实战练习</span><div>${btn("replay:"+hand.hand,"本局盲重打")}${btn("miai","Miai C 点差变式","st-primary")}</div>`;
  }
  function feedback(ctx,r,s,rival){
    const {answer,chase,deposit,trial}=s;
    const at=r.index, enough=at>=0, picked=answer!=="show";
    const headline=(!picked?"":answer===at?"答对了 · ":"你选了 "+cost(r,answer)+" · ")+(enough?"最低 "+cost(r,at):cost(r,at));
    const under=at>0?r.settle(r.payments[at-1]):null;
    const pay=r.payments[trial], outcome=r.settle(pay);
    const relative=outcome.scores[0]-outcome.scores[rival];
    const edge=relative?(relative<0?"落后":"领先")+names[rival]+" "+fmt(Math.abs(relative))+" 点":"与"+names[rival]+"同点";
    const pot=1000*(ctx.pot+Number(!chase && deposit));
    const bounded=r.bands.length>1 || enough && r.bands[0][1]<r.payments.length-1;
    const ranges=r.bands.map(([a,b])=>a===b?cost(r,a):cost(r,a)+" 至 "+cost(r,b)).join("、");
    return `<div class="st-reveal" role="status"><b class="${!picked||answer===at?"st-plus":"st-warn"}">${headline}</b>
      <span>${under?"低一档 "+cost(r,at-1)+" 时，你排第 "+under.rank+" 位。":enough?"最低一档已满足条件。":"已算至单倍役满。"}
        ${deposit && !chase && P.afterStick(ctx)>ctx.rank?"交棒后已跌出目标顺位。":""}</span></div>
      ${bounded?`<p class="st-bands">掉位区间为 ${ranges}。子家自摸时庄家付得更多，打点再高一档，你可能反而超过庄家。</p>`:""}
      <div class="st-line"><label>试算 <select id="stTrial">
      ${r.payments.map((p,i)=>option(i,p.label,trial===i)).join("")}</select></label>
      <b>我 ${fmt(outcome.scores[0])} 点（${signed(outcome.scores[0]-ctx.scores[0])}）· 第 ${outcome.rank} 位 · ${outcome.next}</b></div>
      <p class="st-note">${names[r.winner]}收取 ${fmt(pay.points)} 点 + 本场 ${fmt(ctx.honba*300)} 点 + 供托 ${fmt(pot)} 点。
      ${deposit && !chase?"已从你的点数先扣除 1,000 点立直棒。":""}结算后你${edge}，${chase?(r.succeeds(outcome)?"成功升位":"未能升位"):(r.succeeds(outcome)?"未能守位":"守住顺位")}。${outcome.final?"":"对局还会继续。"}</p>
      <div class="st-final">${P.order(outcome.scores,ctx.pov).map((i,k)=>`<span class="${i===0?"st-plus":""}">${k+1} · ${names[i]} ${fmt(outcome.scores[i])}</span>`).join("")}</div>`;
  }
  function takeaway(ctx,rows,chase,deposit){
    const hit=rows[0];
    if(chase){
      const ron=rows.filter(r=>r.winner!==r.payer);
      const worst=Math.max(...ron.map(r=>r.index));
      if(ron.some(r=>r.index<0))return "单倍役满以内，不能保证从任一家荣和都升位。比较直击与自摸，再考虑后续局数。";
      if(worst===hit.index)return "做到 "+cost(hit,worst)+" 点，荣和任一家都能升位。考虑提速时，再检查副露后的役与打点。";
      return "直击"+names[hit.payer]+"只需 "+cost(hit,hit.index)+" 点。要从任一家荣和都能升位，至少需要 "+
        cost(hit,worst)+" 点。比较提速与保留打点时，先想清楚能和谁。";
    }
    if(ctx.scores[0]<1000)return "这局开局点数不足以立直。对照不同放铳对象，别把给一家能承受的打点套用到所有人。";
    const other=cases(ctx,false,!deposit)[0];
    const [free,paid]=deposit?[other,hit]:[hit,other];
    const line=r=>r.index<0?"单倍役满内不会掉位":" "+cost(r,r.index)+" 点就会掉位";
    const dropped=P.afterStick(ctx)>ctx.rank;
    if(!dropped && free.index===paid.index)
      return "被"+names[hit.winner]+"直击时，无论是否立直，"+line(free)+"。点数档位没变，但若对手收下你的立直棒，点差会多损失 2,000 点。";
    const after=dropped?"交棒时已掉位":"立直成立后"+line(paid);
    return "被"+names[hit.winner]+"直击时，不立直"+line(free)+"，"+after+
      "。你交出 1,000 点，对手再收走这根棒，点差会多损失 2,000 点。";
  }
  function comparison(ctx,rows,chase,route,deposit){
    const ten=P.drawRanks(ctx,true,deposit), folded=P.drawRanks(ctx,false,deposit);
    return `<div class="st-line st-overview"><b>${chase?"升位":"掉位"}最低条件 · 点击试算</b>${btn("retry","重答本题","st-link")}</div>
      <div class="st-overview-grid">${rows.map((r,i)=>toggle("case:"+i,r.label+"<b>"+cost(r,r.index)+"</b>",i===route)).join("")}</div>
      <p class="st-takeaway">${takeaway(ctx,rows,chase,deposit)}</p>
      <p class="st-note">普通荒牌流局，按 3,000 点听牌罚符计算。你听牌时可能排第 ${ten.join("、")} 位${folded.length?"，不听时第 "+folded.join("、")+" 位":""}。仅列结算后顺位，不含终局供托归属。</p>`;
  }
  const edgeText=p=>p.edge===0?(p.rank===4?"同点居四":"同点在前"):
    p.rank===4?"距三 "+fmt(-p.edge):"领先四位 "+fmt(p.edge);
  function chart(rows){
    const y=p=>12+(p.rank-1)*21, x=i=>100*i/rows.length;
    const guides=[1,2,3,4].map(k=>`<div style="top:${12+(k-1)*21}px"><span>${k} 位</span></div>`).join("");
    const segments=rows.map((r,i)=>{
      if(!r.after)return "";
      return `<line x1="${x(i)}%" y1="${y(r.before)}" x2="${x(i+1)}%" y2="${y(r.after)}"/>
        <circle cx="${x(i)}%" cy="${y(r.before)}" r="3"/><circle cx="${x(i+1)}%" cy="${y(r.after)}" r="3"/>`;
    }).join("");
    const from=rows.findIndex(r=>r.practice);
    const south=from>=0?`<i style="left:${x(from)}%"></i><em style="left:${Math.min(x(from),80)}%">${esc(rows[from].label)}起</em>`:"";
    return `<div class="st-chart" aria-hidden="true">${south}${guides}<svg width="100%" height="90">${segments}</svg></div>`;
  }
  function timeline({rows,marks,partial}){
    const last=rows.at(-1).after;
    const tags={fall:"首次掉四",behind:"首次落后三位",wide:"首次落后 ≥ 8,000",recover:"首次脱四",
      late_fall:"南二起首次掉四",late_recover:"南二起首次脱四",swing:"南二起避四点差降幅最大"};
    if(marks.behind===marks.fall)delete tags.behind;
    if(marks.late_fall===marks.fall)delete tags.late_fall;
    if(marks.late_recover===marks.recover)delete tags.late_recover;
    const links=rows.map(r=>{
      const labels=Object.keys(tags).filter(k=>marks[k]===r.hand).map(k=>tags[k]);
      return labels.length?btn("jump:"+r.hand,esc(r.label)+" · "+labels.join(" / ")):"";
    }).join("");
    const second=rows.find(r=>r.label.startsWith("南2局")),third=rows.find(r=>r.label.startsWith("南3局"));
    function checkpoint(rd,name){
      const p=rd?.before;
      if(!p)return `<div><span>${name}</span><b>无记录</b></div>`;
      return btn("hand:"+rd.hand,`<span>${esc(rd.label)}开局 ›</span><b>${p.rank} 位 · ${fmt(p.points)}</b><small>${edgeText(p)}</small>`);
    }
    const end=last?`<b>${last.rank} 位 · ${fmt(last.points)}</b><small>${edgeText(last)}</small>`:"<b>未结算</b>";
    body.innerHTML=`<div class="st-checkpoints">${checkpoint(second,"南2局开局")}${checkpoint(third,"南3局开局")}
      <div><span>末局结算</span>${end}</div></div>
      ${chart(rows)}
      <div class="st-jumps">${links||"可见记录中未发生掉四或脱四。"}</div>
      <p class="st-note">${partial?"牌谱有缺局或未结算。只标记可核对的相邻变化。":""}同点按起始座次。避四点差按领先第四位或落后第三位计算，8,000 点仅供定位。顺位变化可能来自他家得失，选局重打再判断打法。</p>
      <div class="st-table"><div class="st-tr st-thead"><span>局名 / 结果</span><span>顺位 / 结算点数</span><span>净增减 / 避四点差</span><span>回看</span></div>
      ${rows.map(r=>{
        const p=r.after, delta=p?p.points-r.before.points:null;
        return `<div class="st-tr" id="stRow${r.hand}">
          <span><b>${esc(r.label)}</b><small>${esc(r.result)}</small></span>
          <span>${r.before.rank} → ${p?p.rank:"—"} 位<small>${p?fmt(p.points):"缺少结算"}</small></span>
          <span><b class="${delta>0?"st-plus":delta<0?"st-warn":""}">${p?signed(delta):"—"}</b>
          <small>${p?edgeText(p):"—"}</small></span>
          <span>${r.practice?btn("hand:"+r.hand,"算分"):""}${btn("replay:"+r.hand,"重打")}</span></div>`;
      }).join("")}</div>`;
    foot.innerHTML=`<span>净增减含已支付的立直棒。</span>${btn("practice","返回点差练习","st-primary")}`;
  }
  function reveal(answer){
    const s=state,r=cases(s.ctx,s.chase,s.deposit)[s.route];
    s.answer=answer;
    s.trial=r.index<0?r.payments.length-1:r.index;
    render();
    body.querySelector("#stTrial")?.focus({preventScroll:true});
  }
  function change(e){
    if(!state || loading)return;
    const t=e.target,s=state;
    switch(t.id){
      case "stHand":return choose(Number(t.value));
      case "stTrial":s.trial=Number(t.value);break;
      case "stRoute":s.route=Number(t.value);s.answer=null;break;
      case "stStick":s.deposit=t.checked;s.answer=null;break;
      default:return;
    }
    render();body.querySelector("#"+t.id)?.focus({preventScroll:true});
  }
  function click(e){
    const key=e.target.closest("button[data-st]")?.dataset.st;
    if(!key || !state)return;
    const [act,value]=key.split(":"),n=Number(value),s=state;
    if(act==="close")return close();
    if(loading)return;
    if(act==="reload")return open(s.source.entry_id,s.source.seat);
    if(act==="trace"){
      const show=d=>{s.view="trace";s.trace=d;render(true);};
      return s.trace?show(s.trace):send("trace",s.source,"正在核对顺位轨迹…",show);
    }
    if(act==="practice"){s.view=act;return render(true);}
    if(act==="jump"){
      body.querySelector(".st-current")?.classList.remove("st-current");
      const row=body.querySelector("#stRow"+n);
      row?.classList.add("st-current");
      return row?.scrollIntoView({block:"center"});
    }
    if(act==="hand")return choose(n);
    if(act==="replay")return SequenceReview.openHand(s.source.entry_id,s.source.seat,n);
    if(act==="up" || act==="hold"){
      s.chase=act==="up";s.route=0;s.answer=null;s.deposit=false;
      return render();
    }
    if(act==="case"){s.route=n;return reveal("show");}
    if(act==="pick" || act==="reveal")return reveal(act==="pick"?n:"show");
    if(act==="retry"){s.answer=null;return render();}
    if(act==="miai"){
      const rival=absolute(s.ctx,s.ctx.byRank[s.ctx.rank+(s.chase?-2:0)]);
      return send("start",{...s.source,rival,hand:s.hand.hand},"Miai C 正在核对牌姿，重评三组点差…",round=>CoachTraining.southVariation(round));
    }
  }
  return {open,context,cases,choices,goalName,takeaway};
})();
if(typeof module!=="undefined" && module.exports)module.exports=SouthTraining;
