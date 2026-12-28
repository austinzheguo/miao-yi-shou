// One read-only workbench for submitted drills and archived Miai C turns.
const ReviewLens=(()=>{
 const who=["自己","下家","对家","上家"];
 const tags={substitute:"同向听换现物",window:"刚通过的牌",multiple:"多家安全覆盖",quality:"一向听的兑现",defend:"退守的进攻代价",exposed:"副露与役牌",riichi:"立直与听口",call:"鸣牌与成役",place:"顺位与点差",efficiency:"向听与进张",value:"宝牌与牌形",wait:"振听与选待",push:"继续押牌的代价",shape:"牌形取舍",other:"特殊动作"};
 const tips={
  substitute:"摸切前，先拿掉一张对手打过的旧牌。逐种报出有效牌，若完全相同，再比较安全与下一巡退路。",
  window:"先确认上一打，再确认中间谁摸过或鸣过。对方下次摸牌后，把临时安全重新算一遍。",
  multiple:"把两家分开看。能同时通过两家的候选，究竟要牺牲多少张有效牌？",
  quality:"展开进听路线，分别数能听两面和只能听少数牌的进张。把余巡和打点一起纳入判断。",
  defend:"退一步能增加多少安全保障？如果丢掉的是一整向听，先看看有没有更便宜的退路。",
  exposed:"先确认亮出来的役和宝牌。再看对手哪一门很少切，结合切牌顺序验证假设，别把副露当成必听。",
  riichi:"把同一张牌的立直与默听并排看，再换待牌比较。先分清分歧出在宣言还是选牌。",
  call:"选一组具体的吃碰用牌，再报出鸣后的一打和成立的役。若不能说出役，先想清楚下一步。",
  place:"先算与相邻顺位的点差。守住当前名次和追上一位，分别需要什么结果？",
  efficiency:"把新增和消失的进张逐种对照，试着指出手里真正缺的是面子、搭子还是雀头。",
  value:"试着分别移除宝牌和普通牌。多留一番，换走的是进张、向听，还是一张安全牌？",
  wait:"先按自己的牌河排查振听，再看待牌余量。即使自己切过的那种牌已见四张，也要检查整组等待。",
  push:"先找退出路线，再看这一步能换来几枚进听机会。若下巡仍要押一张，打点够吗？",
  shape:"把手牌按面子和对子各重排一次。两条路线里，哪一条更容易留下两面或备用雀头？"
 };
 const esc=x=>paipuHtml(String(x??"")), cn=t=>decisionReview.tileName(t);
 const art=t=>tileHtmlForBoard(t,[],"xs","","",true),base=t=>t?.replace(/r$/,"");
 const cut=o=>o&&["reach","dahai"].includes(o.mjai_type)&&o.pai;
 const name=o=>esc(cut(o)?decisionReview.moveName(o):o.label);
 const fmt=n=>n.toLocaleString("zh-CN"), sign=n=>(n>0?"+":"")+fmt(n), seat=s=>who[s];
 const sh=n=>n===0?"牌形听牌":n+" 向听";
 const pct=n=>!Number.isFinite(n)?"未记录":n<.0001?"<0.01%":n>.9999?">99.99%":(100*n).toFixed(2)+"%";
 const tool=(k,t,v="",mark=false)=>`<button type="button" data-lx="${k}" data-v="${esc(v)}" class="${mark?"lx-on":""}">${t}</button>`;
 let dialog,body,s;
 const qs=q=>dialog.querySelector(q);
 async function api(path,data,signal){
  const response=await fetch("/api/"+path,{method:data?"POST":"GET",headers:{"X-Dojo-Sync":"1","Content-Type":"application/json"},body:data?JSON.stringify(data):undefined,signal,cache:"no-store"});
  const x=await response.json().catch(()=>null);
  if(!response.ok||!x)throw Error(typeof x?.detail==="string"?x.detail:"无法核对这一巡，请刷新后重试。");
  return x;
 }
 function button(p,picked){
  if(!p?.all_legal?.length||p._legacyScores||p.comparison_partial||!picked)return "";
  const cue=tags[p.lens?.tags?.[picked.action_idx]];
  return `<button type="button" class="lx-launch"><b>试切</b><span>${esc(cue||"查看牌河与候选差异")}　›</span></button>`;
 }
 function bind(host,p,picked){
  const b=host.querySelector(".lx-launch");
  if(!b||!picked)return;
  b.onclick=()=>{
   const j=p.jade;
   const src=j?{entry:j.entry_id,digest:j.stamp,hand:j.hand,event:j.event}:p.lens?.source;
   const session=begin(src);
   mount(session,p,picked);
   if(src)readSource(session,true);
  };
 }
 function begin(src){
  if(!dialog){
   dialog=document.createElement("dialog");dialog.id="lensDialog";
   dialog.setAttribute("aria-labelledby","lxHeading");
   dialog.innerHTML=`<header><div><b id="lxHeading">试切对照</b><span> Miai C　/　当巡可见信息</span></div><button type="button" data-lx="close" aria-label="关闭试切">×</button></header><div class="lx-body"></div>`;
   document.body.appendChild(dialog);body=qs(".lx-body");
   dialog.addEventListener("click",click);
   dialog.addEventListener("keydown",e=>e.stopPropagation());
   dialog.addEventListener("close",()=>{if(!dialog.open){s?.ctrl.abort();s=null;body.replaceChildren();}});
  }
  s?.ctrl.abort();
  const source=src?{entry:src.entry,digest:src.digest,hand:src.hand,event:src.event}:null;
  s={source,ctrl:new AbortController(),jobs:[],paths:new Map(),watch:false};
  qs("#lxHeading").textContent="试切对照";
  if(!dialog.open)dialog.showModal();
  body.scrollTop=0;
  return s;
 }
 function fromSource(src,blind=false){const state=begin(src);state.blind=blind;body.innerHTML='<p class="lx-note">正在核对原谱、座位与当巡手牌…</p>';return readSource(state,false);}
 async function readSource(state,already){
  try{
   const data=await api("lens/turn",state.source,state.ctrl.signal);
   if(s!==state)return;
   if(!already)mount(s,data,data.all_legal[data.chosen]);
   const actual=s.actual;
   if(!actual || actual.label!==data.all_legal[data.chosen].label||s.best.label!==data.all_legal[0].label){
    qs(".lx-evidence").textContent="原谱动作不一致，已跳过精算与原谱讲解。";return;
   }
   s.verified=true;s.eligible=data.grade==="bad";s.example=data.example;
   render(false);await loadEvidence(state);
  }catch(e){
   if(s!==state)return;
   if(already)qs(".lx-evidence").textContent="本题仍可试切。"+e.message;
   else body.innerHTML='<p class="lx-note">'+esc(e.message)+'</p>'+tool("retry","重新载入");
  }
 }
 function mount(state,p,picked){
  const options=p.all_legal,b=p.board;
  const best=options[0],actual=options.find(o=>o.is_actual);
  const chosen=options.find(a=>a.action_idx===picked?.action_idx)||actual||best;
  const first=chosen!==best?chosen:actual&&actual!==best?actual:options[1]||best;
  Object.assign(state,{p,b,options,best,actual,chosen,o:first,first,mark:cut(first)||null,high:[1,2,3].filter(i=>b.riichi_declared[i]||b.melds[i].filter(m=>m.type!=="ankan").length>=2)});
  if(s.blind){s.o=null;s.mark=null;}
  render();
 }
 function known(o){
  if(!cut(o))return {safe:[],now:[]};
  const t=base(o.pai);
  const safe=[1,2,3].filter(i=>o.genbutsu_vs?.includes(i)||s.b.discards[i].some(d=>base(d.pai)===t));
  const now=base(s.p.lens?.recent)===t?[1,2,3].filter(i=>!safe.includes(i)):[];
  return {safe,now};
 }
 function board(){
  const {b,p,o,mark,high}=s,t=base(mark);
  const line=(r)=>{
   const river=b.discards[r],groups=b.melds[r];
   return `<div class="lx-river ${high.includes(r)?"lx-risk":""}"><div class="lx-seat"><b>${seat(r)} · ${esc(b.seat_winds[r])} ${b.riichi_declared[r]?"立直":""}</b><small>${esc(b.seat_ranks?.[r]??"—")} 位　${fmt(b.scores[r])}</small></div>
    <div class="lx-flow">${river.map((d,k)=>`<button type="button" aria-label="${seat(r)}第${k+1}张${cn(d.pai)}" data-lx="mark" data-v="${esc(d.pai)}" title="第 ${k+1} 张 · ${cn(d.pai)} · ${d.tsumogiri?"摸切":"手切"}${d.called?" · 被鸣":""}" class="${base(d.pai)===t?"lx-lit ":""}${d.riichi?"lx-reach ":""}${d.called?"lx-called ":""}${r===3&&p.lens?.recent&&k===river.length-1?"lx-last":""}">${art(d.pai)}</button>`).join("")||"—"}</div>
    <div class="lx-groups">${groups.map(g=>`<span title="${g.type==="ankan"?"暗杠":"副露"}">${g.tiles.map(v=>`<i class="${base(v)===t?"lx-lit":""}">${art(v)}</i>`).join("")}</span>`).join("")}</div></div>`;
  };
  const hand=b.human_hand.map((v,k)=>{
   const a=s.options.find(a=>a.pai===v&&a.mjai_type==="dahai")||s.options.find(a=>a.pai===v&&cut(a));
   return `<button type="button" data-lx="choose" data-v="${a?.action_idx}" aria-label="试切${cn(v)}" class="${cut(o)===v?"lx-picked ":""}${b.has_drawn_gap&&k===b.human_hand.length-1?"lx-draw":""}" ${!a?"disabled":""}>${art(v)}</button>`;
  }).join("");
  return `<section class="lx-table"><div class="lx-meta"><b>${esc(b.round_label)} · ${b.honba} 本场　${p.turn?"第 "+Number(p.turn)+" 巡":""}</b><span>余 ${b.live_left} 枚　供托 ${b.kyotaku}　宝牌 ${b.dora_tiles.map(cn).join("、")||"—"}</span></div>
  ${[1,2,3,0].map(line).join("")}
  <div class="lx-key">${p.lens?.recent?"金框为刚通过的 "+cn(p.lens.recent)+"　":""}红线立直　白点被鸣　${t?"青色标出"+cn(t)+"（含赤五同种）":"点牌河查看同牌"}</div>
  <div class="lx-hand">${hand}</div></section>`;
 }

 function value(o){return cut(o)?s.b.dora_tiles.filter(d=>base(d)===base(o.pai)).length+Number(o.pai.endsWith("r")):0;}
 function sameSet(a,b){return a.every(x=>b.some(y=>x.pai===y.pai&&x.rem===y.rem))&&b.length===a.length;}
 function coverage(o){
  const {safe,now}=known(o);
  return s.high.filter(i=>safe.includes(i)||now.includes(i));
 }
 function points(){
  const b=s.b;
  if(![1,2,3,4].every(rank=>b.seat_ranks?.includes(rank)))return "原记录缺少完整顺位。";
  const k=b.seat_ranks[0],value=rank=>Math.abs(b.scores[0]-b.scores[b.seat_ranks.indexOf(rank)]);
  return "你在第 "+k+" 位"+(k>1?"，距上一位 "+fmt(value(k-1))+" 点":"")+(k<4?"，领先下一位 "+fmt(value(k+1))+" 点":"")+"。";
 }
 function checkWaits(o){
  const b=s.b,k=base(o.pai),live=coverage(o),risk=s.high.filter(i=>!live.includes(i));
  const tiles=b.human_hand.concat(b.dora_markers,b.melds.flat().flatMap(m=>m.tiles),b.discards.flat().filter(d=>!d.called).map(d=>d.pai)).map(base);
  const seen=v=>tiles.filter(t=>t===v).length;
  const face=cn(k),n=seen(k),parts=["含自手共见 "+n+" 枚。"];
  if(!risk.length&&s.high.length)return parts[0]+"对标出的压力家，本巡都有通过依据，仍要留意其他家。";
  if(k.length===2){
   const num=+k[0],t=i=>String(i)+k[1];
   const pairs=[[num-2,num-1],[num-1,num+1],[num+1,num+2]].filter(x=>x[0]>0&&x[1]<10);
   const viable=pairs.filter(q=>q.every(j=>seen(t(j))<4));
   if(viable.length!==pairs.length){
    const wall=[...new Set(pairs.flat().filter(j=>seen(t(j))===4).map(j=>cn(t(j))))];
    parts.push(wall.join("、")+"四枚已见。"+(viable.length?"顺子还可能由"+viable.map(z=>z.map(j=>cn(t(j))).join("")).join("或")+"组成。":"普通顺子等待已排除。"));
   }
   for(const r of risk){
    const raw=b.discards[r].map(d=>base(d.pai));
    const sides=[num-3,num+3].filter(j=>j>=1&&j<=9);
    const suji=sides.filter(j=>raw.includes(t(j)));
    if(suji.length)parts.push(seat(r)+"已打"+suji.map(j=>cn(t(j))).join("、")+"，可排除对应两面荣和。");
   }
  }else parts.push("字牌不能构成顺子。");
  if(n>=3)parts.push("外面不足两枚，可排除双碰。");
  if(n<4&&risk.length)parts.push("仍需留意单骑。");
  return parts.join("");
 }
 function preview(o){
  const a=s.p.analysis?.[o.action_idx];
  if(s.source||!a||!a.n_rollouts||!Number.isFinite(a.mean_delta)||s.p._legacyScores)return "";
  const text=`<small class="lx-preview">原题推演 ${Number(a.n_rollouts)} 组　和 ${Number(a.wins)}　铳 ${Number(a.deal_ins)}　净点 ${sign(a.mean_delta)}</small>`;
  return typeof Precision==="undefined"?text:Precision.stage(a.n_rollouts,text,"preview");
 }
 function why(){
  const {o:a,best:b,high,p}=s;
  const x=[],add=(title,txt)=>x.push(`<div><b>${title}</b><span>${esc(txt)}</span></div>`);
  if(a===b){add("命中首选","当前选中首选。再点另一张手牌或下拉动作，比较你为它放弃了什么。");return x.join("");}
  const kinds=[a.mjai_type,b.mjai_type];
  if(kinds.includes("reach")&&a.mjai_type!==b.mjai_type){
   add("立直取舍",points()+"立直须支付 1,000 点供托，之后切牌受限。默听能改良或退守，先确认有没有役。"+(a.pai===b.pai?"两边切的是同一张，进张差异无法解释这次分歧。":"下拉框可分别试同一张立直和默听，隔离宣言与选牌的影响。"));
  }
  if(cut(a)&&cut(b)){
   const A=coverage(a),B=coverage(b),gain=B.filter(k=>!A.includes(k)),lose=A.filter(k=>!B.includes(k));
   if(high.length){
    const winds={东:"E",南:"S",西:"W",北:"N"};
    const boards=high.map(i=>{
     const melds=s.b.melds[i];
     const dragons=melds.filter(m=>m.type!=="chi").map(m=>base(m.tiles[0])).filter(t=>["P","F","C",winds[s.b.seat_winds[i]],winds[s.b.round_label[0]]].includes(t));
     const dora=melds.flatMap(m=>m.tiles).reduce((sum,pai)=>sum+value({pai,mjai_type:"dahai"}),0);
     return dragons.length||dora?seat(i)+(dragons.length?"已亮役牌"+dragons.map(cn).join("、"):"")+(dora?"，副露宝牌价值 "+dora+" 番":""):"";
    }).filter(Boolean);
    if(boards.length)add("副露证据",boards.join("。")+"。可见打点只是线索，不能据此确定是否听牌。");
    const cue=high.map(k=>seat(k)+(s.b.riichi_declared[k]?"立直":s.b.melds[k].filter(m=>m.type!=="ankan").length+" 副露")).join("、");
    add("谁有压力",cue+"。"+(gain.length?"首选增加对"+gain.map(seat).join("、")+"的当巡安全保障。":"")+(lose.length?"换到首选会失去对"+lose.map(seat).join("、")+"的确定保障。":"")+(!gain.length&&!lose.length?"两张对这些人的确定安全覆盖相同，仍需检查其他家的河和牌形。":""));
   }
   for(const v of [a,b]){
    if(v===b&&a.pai===b.pai)continue;
    const txt=checkWaits(v);
    if(txt)add(cn(v.pai)+"的依据",txt);
   }
   if([a,b].some(q=>known(q).now.length))add("时点","刚通过的牌在对手未摸牌、未鸣牌改变手牌前可以跟切。下一巡应重新判断。赤五和普通五对荣和视作同牌。");
   if(Number.isInteger(a.shanten)&&Number.isInteger(b.shanten)){
    const u=a.effective_tiles||[],v=b.effective_tiles||[],n=b.ukeire-a.ukeire,only=(z,y)=>z.filter(t=>!y.some(r=>t.pai===r.pai)).map(t=>cn(t.pai)+"×"+t.rem);
    let line;
    if(a.shanten!==b.shanten)line="从"+sh(a.shanten)+"变成"+sh(b.shanten)+"。两组进张通往不同阶段，不能直接比张数。"+(a.shanten<b.shanten?"首选付出了速度代价，核对多守住了谁和自己原来的听牌质量。":"检查所选牌是否拆掉了当前需要的搭子或雀头。");
    else{
     const plus=only(v,u),minus=only(u,v);
     line="同为"+sh(a.shanten)+"，"+(n?"首选"+(n>0?"多":"少")+Math.abs(n)+" 枚。":"总枚数相同。");
     if(plus.length)line+="新增"+plus.join("、")+"。";
     if(minus.length)line+="失去"+minus.join("、")+"。";
     if(a.effective_tiles&&b.effective_tiles&&sameSet(u,v))line+="有效牌逐张相同。"+(gain.length?"此刻换切能降低眼前风险，但留下的牌以后仍要处理。":"比较未来改良、安牌和打点。");
    }
    add("推进代价",line);
    if(a!==b && typeof decisionReview!=="undefined" && decisionReview.connections){
     const v=decisionReview.compare(s.p,a,a.action_idx);
     if(v)for(const fact of decisionReview.connections(v))add("留牌对照",fact);
    }
    if(a.discard_furiten||b.discard_furiten)add("舍牌振听",(a.discard_furiten&&b.discard_furiten?"两条路线":a.discard_furiten?"试切路线":"首选路线")+"有等待牌已被自己切过，振听期间整组待牌都不能荣和。");
   }
   if(value(a)!==value(b))add("宝牌损益","首选比试切"+(value(a)>value(b)?"少":"多")+"打出 "+Math.abs(value(a)-value(b))+" 枚宝牌价值。宝牌本身不能替代和牌役。");
   const opened=s.b.melds[0].some(m=>m.type!=="ankan");
   if(opened)add("已经开门","核对自己的副露 "+s.b.melds[0].map(m=>m.tiles.map(cn).join("")).join("、")+"，进听后是否还有役？下方进张只计算牌形。");
   if(high.length||p.stage==="avoid_four")add("顺位",points()+"余 "+s.b.live_left+" 枚是全桌共享。小局净点和半庄落四风险需要分开验证。");
  }else{
   const family=o=>["pon","chi","daiminkan"].includes(o.mjai_type)?"call":o.mjai_type;
   if([a,b].some(o=>family(o)==="call")){
    const call=[a,b].find(o=>family(o)==="call");
    const pivot=s.options.find(o=>family(o)===family(a));
    add("鸣牌取舍",(call.pai?"这次面对"+cn(call.pai)+"。":"")+(family(a)===family(b)?"两边都鸣，差别在消耗哪组搭子。":"先决定是否开口，再单独比较用牌。")+(pivot!==a?"你选择的这一类动作中，模型更倾向 "+(pivot?.label||"其他方式")+"。":""));
    add("鸣后检查","手里已有 "+s.b.melds[0].filter(m=>m.type!=="ankan").length+" 组明副露。先说出鸣后的下一打、和牌役和防守牌，再和跳过比较。这里没有假设你已经鸣牌。");
   }else add("动作差异","两条路线涉及和牌、杠或特殊动作。先检查合法动作与点差。只有切牌动作可以直接比较切后有效牌。");
   add("顺位",points()+"牌山余 "+s.b.live_left+" 枚。");
  }
  if(Number.isFinite(b.miai_prob)&&Number.isFinite(s.options[1]?.miai_prob)&&b.miai_prob-s.options[1].miai_prob<.15)add("保留备选","前两项策略权重相差不足 15 个百分点。建议同看第二候选 "+s.options[1].label+"，避免死记唯一解。");
  const key=p.lens?.tags?.[a.action_idx];
  if(tips[key])add("下次怎么想",tips[key]);
  return x.join("");
 }
 function option(o,label){
  const {safe,now}=known(o),ts=o.effective_tiles||[];
  const facts=safe.map(i=>{
   const j=s.b.discards[i].findIndex(d=>base(d.pai)===base(o.pai));
   return who[i]+(j>=0?"第 "+(j+1)+" 张":"立直成立后")+"已过";
  });
  const pending=[1,2,3].filter(i=>!safe.includes(i)&&!now.includes(i));
  const list=ts.map(q=>`<span>${art(q.pai)}×${q.rem}</span>`).join("");
  return `<article><div class="lx-top">${cut(o)?tool("mark",art(o.pai),o.pai,base(o.pai)===base(s.mark)):""}<div><small>${label}</small><b>${name(o)}</b></div><em>${esc(pct(o.miai_prob))}</em></div>
  ${cut(o)?`<p>${Number.isInteger(o.shanten)?sh(o.shanten)+"　"+ts.length+" 种 "+o.ukeire+" 枚":"未记录切后牌形"}　${value(o)?"打出宝牌 ×"+value(o):""}</p>
   <div class="lx-waits">${list}</div><small>${facts.length?facts.join("、")+"。":""}${now.length?now.map(seat).join("、")+"刚通过。":""}${pending.length?pending.map(seat).join("、")+"未确认。":""}</small>`:'<p>此动作不直接切牌。</p>'}${preview(o)}</article>`;
 }
 function detail(){
  const {o,best,actual,chosen,p,example}=s;
  const code=p.lens?.tags?.[o.action_idx], cue=tags[code];
  return `<div class="lx-pair">${option(o,o===actual?"实战原选":o===chosen?"我的选择":"当前试切")}${option(best,"Miai C 首选")}</div>
   <div class="lx-note">权重代表策略偏好。进张按未见牌计算，未确认不等于危险。点候选牌可定位牌河。</div>
   <section class="lx-section"><h3>${cue?esc(cue):"两条路线"} <small>从当前选择换到首选</small></h3><div class="lx-reasons">${why()}</div>
   ${cut(o)&&cut(best)&&o.pai!==best.pai&&[o,best].some(q=>q.shanten===1)?`<div class="lx-route">${tool("paths","进听后能等什么？　逐张展开 ↓")}</div>`:""}</section>
   ${example?`<section class="lx-section lx-lesson"><h3>十手原谱讲解 · ${esc(example.title)}</h3>
   <small>针对当时的实战${cn(example.a)}与首选${cn(example.b)}，不随试切改变</small>
   <div class="lx-reasons">${[["当巡信息","read"],["实战的理由","tempt"],["验算","proof"],["还要考虑","fine"],["换个条件","test"]].map(([title,k])=>`<div><b>${title}</b><span>${esc(example[k])}</span></div>`).join("")}</div><p>下次遇到　${esc(example.rule)}</p></section>`:""}
   <section class="lx-evidence"></section>`;
 }

 function render(reset=true){
  const {o,best,chosen,actual,options}=s;
  const sel=options.slice().sort((a,b)=>a.label.localeCompare(b.label,"zh"));
  if(s.blind){
   body.innerHTML=`<div class="lx-wrap">${board()}<div class="lx-tools">
   <b>你的选择</b><select aria-label="盲选动作"><option disabled ${o?"":"selected"}>先选一手</option>${sel.map(a=>`<option value="${a.action_idx}" ${o===a?"selected":""}>${name(a)}</option>`).join("")}</select>
   </div><div class="lx-tools">优先考虑　${["安全","牌效","打点","顺位","还没想清"].map(x=>tool("intent",x,x,s.intent===x)).join("")}</div>
   <div class="lx-tools">${tool("reveal",o?"看理由与精算 ↓":"直接看讲解 ↓","",true)}<small>自由试切不计分，保留原谱选择和训练进度。</small></div></div>`;
   qs("select").onchange=e=>choose(Number(e.target.value));
   if(reset)body.scrollTop=0;
   return;
  }
  if(!s.exposed && typeof markPuzzleExposure==="function"){
   markPuzzleExposure({board:s.b},"answer");
   s.exposed=true;
  }
  const jump=(x,txt)=>x?tool("choose",txt+" "+name(x),x.action_idx,x===o):"";
  body.innerHTML=`<div class="lx-wrap">${board()}
    <div class="lx-tools"><b>试切</b><select aria-label="选择试切或其他合法动作">${sel.map(a=>`<option value="${a.action_idx}" ${o===a?"selected":""}>${name(a)}</option>`).join("")}</select>
    ${chosen!==actual?jump(chosen,"我选"):""}${jump(actual,"实战")}${jump(best,"首选")}${tool("blind","遮住答案重做")}</div>
    ${s.probe?`<div class="lx-note">刚才选择 ${name(s.probe)}　·　${s.intent?"优先考虑"+esc(s.intent)+"　·　":""}${s.probe===s.best?"命中首选，下方列出另一条路线供对照。":"对照首选，找出哪项判断值得再算一次。"}</div>`:""}
   <div class="lx-note">点手牌即可换切。鸣牌、立直及其他合法动作从列表选择。仅分析当巡，不改成绩。</div>
    ${detail()}<div class="lx-note">讲解是可见牌与规则推导的复盘建议，无法读取模型的内部思路。不会根据事后输赢修改分数。</div></div>`;
  qs("select").onchange=e=>choose(Number(e.target.value));
  if(reset)body.scrollTop=0;
  evidence();
 }
 function choose(id){
  const o=s.options.find(a=>a.action_idx===id);
  if(!o)return;
  s.o=o;s.mark=cut(o)||null;render(false);
 }
 function pathsHtml(data){
  const side=t=>{
   const rows=data[t]||[];
   if(!rows.length)return "";
   const thin=rows.reduce((n,q)=>n+(q.choices[0].clean<=2?q.rem:0),0);
   return `<div><b>切${cn(t)} · ${thin?"其中 "+thin+" 枚进听后，最多仅 2 枚非舍牌振听待牌":"各条进听路线"}</b>
    ${rows.map(q=>`<div class="lx-path">摸 ${cn(q.pai)} ×${q.rem}<span>${q.choices.map(c=>"切 "+c.cuts.map(cn).join(" 或 ")+" → "+(c.tiles.map(z=>cn(z.pai)+"×"+z.rem).join("、")||"无剩余等待")+(c.furiten?"（振听）":"")).map(esc).join("<br>")}</span></div>`).join("")}</div>`;
  };
  return `<p>假设下一摸直接进听，按当前可见枚数扣除该张。仅验算形状与舍牌振听，不保证有役、安全或实际能摸到。</p>${side(s.o.pai)}${side(s.best.pai)}`;
 }
 async function paths(){
  const target=qs(".lx-route"),{o,best,b,paths:cache,ctrl}=s;
  const key=o.pai+"/"+best.pai;
  target.textContent="正在枚举进听与切牌路线…";
  try{
   if(!cache.has(key))cache.set(key,await api("lens/paths",{hand:b.human_hand,rivers:b.discards.map(ds=>ds.map(d=>({pai:d.pai,called:!!d.called}))),melds:b.melds.map(ms=>ms.map(m=>m.tiles)),dora_markers:b.dora_markers,first:o.pai,second:best.pai},ctrl.signal));
   if(target.isConnected)target.innerHTML=pathsHtml(cache.get(key));
  }catch(e){if(target.isConnected)target.innerHTML=esc(e.message)+tool("paths","重试");}
 }
 async function loadEvidence(state){
  const q=await api("lab/queue",null,state.ctrl.signal);
  if(s!==state)return;
  const z=state.source;
  state.jobs=q.jobs.filter(j=>["entry","hand","event","digest"].every(k=>j.info[k]===z[k])&&(j.info.original||j.info.actual)===state.actual.label&&j.info.best===state.best.label);
  state.paused=q.paused;
  evidence();
 }
 function evidence(){
  if(!s.source||!s.verified||s.blind)return;
  const trial=s.o!==s.best&&(s.o!==s.actual||!s.eligible);
  const {jobs,notice,paused}=s;
  const row=j=>{
   const e=j.result?.evidence,c=e?.checks?.[0],hand=j.info.horizon==="hand";
   const head=(j.state==="ready"&&e?.n<200?"历史 · ":"")+(j.info.trial?"试切 "+esc(j.info.actual)+" · ":"")+(hand?"小局":"终局")+" · "+(e?.n||0)+" / "+j.info.limit+" 组";
   if(j.state!=="ready"||!c)return `<p>${head}　${j.state==="failed"?"需在队列重试":paused?"已暂停":"已入队，等待空闲计算"}</p>`;
   const stat=v=>hand?`和 ${v.wins}　铳 ${v.deal_ins}　净点 ${sign(v.mean_delta)}`:`四位率 ${(v.counts[3]/e.n*100).toFixed(1)}%`;
   if(e.n<200&&typeof Precision!=="undefined")return `<div class="lx-run"><b>${head}</b>${Precision.stage(e.n,
     `<span>${j.info.trial?"试切":"实战"}　${stat(j.result.moves[1])}<br>首选　${stat(j.result.moves[0])}</span>`,"lens")}</div>`;
   return `<div class="lx-run"><b>${head}　${hand?"净点差 ":"四位率改善 "}${sign(c.mean)}${hand?" 点":" 个百分点"}</b>
   <span>${j.info.trial?"试切":"实战"}　${stat(j.result.moves[1])}<br>首选　${stat(j.result.moves[0])}</span><small>标准误 ${c.se??"—"} · ${c.clear?"达到程序区分阈值":"尚未达到区分阈值"}${hand&&c.mean<0&&e.n>=32?" · 策略首选净点较低，建议复核":""}</small></div>`;
  };
  const current=j=>j.info.limit===200&&(j.state!=="ready"||j.result?.evidence?.n===200);
  const act=(h,n,t)=>!s.eligible||jobs.some(j=>!j.info.trial&&j.info.horizon===h&&current(j))?"":tool("verify",t,h+"-"+n);
  const extra=(h,t)=>!trial||jobs.some(j=>j.info.trial&&j.info.horizon===h&&current(j)&&j.info.actual===s.o.label)?"":tool("verify",t,h+"-200-trial");
  qs(".lx-evidence").innerHTML=`<div class="lx-section"><h3>精算复核 · 分开验证每种动作</h3>
  <p>实战 ${name(s.actual)}　/　首选 ${name(s.best)}。正值有利于首选。放铳次数包含后续巡目。试切结果单独标出，未标出的均为实战与首选对照。</p>
  ${jobs.filter(j=>current(j)&&(!j.info.trial||j.info.actual===s.o.label)).map(row).join("")}
  ${(()=>{const old=jobs.filter(j=>!current(j)&&(!j.info.trial||j.info.actual===s.o.label));return old.length?`<details><summary>历史结果 · ${old.length} 条</summary>${old.map(row).join("")}</details>`:""})()}
  ${trial?`<div class="lx-tools"><b>试切 ${name(s.o)}</b>${extra("hand","小局 200 组")}${extra("match","终局 200 组")}</div>`:""}
  <div class="lx-tools">${s.eligible?"<b>原谱</b>":""}${act("hand",200,"小局 200 组")}${act("match",200,"终局 200 组")}${tool("refresh","刷新")}${tool("queue","后台精算 ↗")}</div>
  <small>${esc(notice||"每手算满 200 组有效配对，旧结果单独保留。前台操作优先，终局需要更长时间。")}</small></div>`;
 }
 async function click(e){
  const btn=e.target.closest("button[data-lx]");if(!btn||!s)return;
  const {lx:k,v}=btn.dataset;
  if(k==="close")return dialog.close();
  if(k==="retry")return fromSource(s.source);
  if(k==="choose")return choose(+v);
  if(k==="blind"){s.o=null;s.intent=null;s.mark=null;s.blind=true;s.probe=null;return render();}
  if(k==="intent"){s.intent=v;return render(false);}
  if(k==="reveal"){s.probe=s.o;s.blind=false;s.o=s.o===s.best?s.first:s.o||s.first;s.mark=cut(s.o)||null;return render(false);}
  if(k==="paths")return paths();
  if(k==="mark"){
   s.mark=v;qs(".lx-table").outerHTML=board();
   for(const button of dialog.querySelectorAll(".lx-top button"))button.classList.toggle("lx-on",base(button.dataset.v)===base(v));
   body.scrollTop=0;return;
  }
  if(k==="queue"){if(document.getElementById("labDialog")?.open)dialog.close();return StudyLab.open("queue");}
  if(k==="verify"||k==="refresh"){
   const state=s;btn.disabled=true;
   try{
    if(k==="verify"){
     const [h,l,trial]=v.split("-");
     const res=await api("lab/add",{items:[trial?{...state.source,trial:state.o.label}:state.source],limit:+l,horizon:h},state.ctrl.signal);
     state.notice=res.added?"已加入后台队列，关闭讲解后也会继续。":"已复用同一任务。";
    }
    await loadEvidence(state);
   }catch(err){if(s===state){s.notice=err.message;evidence();}}
  }
 }
 function summary(results){
  const errors=results.map((r,i)=>({i,tag:r.grade!=="ok"&&r.lens?.tags?.[r.chosen]})).filter(q=>tags[q.tag]);
  if(!errors.length)return "";
  return `<div class="lx-group"><span>本组待复盘</span>${errors.map(q=>`<button type="button" data-ct="tab-${q.i}">第 ${q.i+1} 题 · ${esc(tags[q.tag])}</button>`).join("")}</div>`;
 }
 function fromArchive(p,it,historical=false){
  const played=p?.all_legal?.find(o=>o.is_actual);
  if(!played||played.label!==it.actual||(!historical&&p.all_legal[0].label!==it.best))
   throw Error("动作与原评分未能对应，请重新核对该巡。");
  const current=begin(null);
  if(historical)qs("#lxHeading").textContent="历史恶手 · 按当前模型讲解";
  mount(current,{...p,turn:it.turn},played);
 }
 return {button,bind,fromSource,fromArchive,summary};
})();
