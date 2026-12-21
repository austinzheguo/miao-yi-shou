// Replay one hand from the point of view chosen in the library.
// Do not reuse ordinary puzzle state, answer history or an active game.
const SequenceReview = (()=>{
  const el=id=>document.getElementById(id);
  const esc=x=>paipuHtml(String(x??""));
  const fmt=x=>Number(x).toLocaleString("zh-CN");
  const grade={ok:"妙手",mid:"可改进",bad:"明显分歧"};
  const units={threat:"读副露",open:"开门押退",call:"第一声",guard:"应对立直",riichi:"立直取舍",place:"末局点差"};
  const move=o=>esc(decisionReview.moveName(o));
  const button=(id,text,main=false,disabled=false)=>`<button type="button" data-sq="${id}" ${main?'class="sq-main"':""} ${disabled?"disabled":""}>${text}</button>`;
  let dialog,body,foot,felt,s=null,loading=null;
  let featured=[];
  function sync(rows){
    featured=Array.isArray(rows)?rows:[];
    const entry=el("seqFeatured");
    entry.hidden=!featured.length;
    entry.innerHTML="<b>本机玩家 · 连续复盘</b><span>精选 "+featured.length+" 局　›</span>";
    entry.onclick=series;
  }
  function series(){
    mount();
    if(dialog.open && !leave())return;
    loading?.abort();
    const completed=s?.completed||new Set();
    s={completed,cards:[],series:true};
    if(!dialog.open)dialog.showModal();
    frame("本机玩家 · 实战精选");
    body.innerHTML=`<p class="ct-instruction">每局先独立重做关键选择，交卷后再看实战原选、逐巡讲解与结算。开局时间为 UTC+8。</p>
      <div class="sq-series">${featured.map((f,i)=>button("feature-"+i,
        '<span>0'+(i+1)+'</span><b>'+esc(f.name)+'</b><small>'+(completed.has(f.name)?"已练":"开始 ›")+'</small>')).join("")}</div>
      <p class="ct-caption">本次复盘独立于正式测验，关闭后不保留作答。也可以从牌谱列表按视角选择任一小局。</p>`;
    foot.innerHTML=button("close","返回牌谱");
  }
  function feature(i){
    const f=featured[i];
    if(!f)return;
    s={completed:s.completed,series:true,source:{entry_id:f.entry_id,seat:f.seat},name:f.name,done:new Set(),cards:[]};
    busy("正在读取小局");
    send("hands",s.source,data=>{
      s.menu=data;
      const j=data.hands.findIndex(h=>h.hand===f.hand);
      if(j===-1)return error("未找到对应小局，请核对原谱。",true);
      start(j);
    },msg=>error(msg,true));
  }
  function mount(){
    if(dialog)return;
    dialog=el("sequenceDialog");body=el("seqBody");foot=el("seqFoot");felt=el("seqFelt");
    mountTableStage("seqFelt","sq");
    initHandHoverHighlight("sqHumanHand","seqFelt");
    dialog.addEventListener("click",click);
    dialog.addEventListener("cancel",e=>{e.preventDefault();close();});
    dialog.addEventListener("change",e=>{
      if(e.target.closest(".dr-select"))compare(Number(e.target.value));
    });
  }
  function leave(){
    return !s || s.results || (!s.cards.length && s.pick==null) ||
      confirm("离开后本局盲练不会保留。确定退出吗？");
  }
  function close(){
    if(!leave())return;
    loading?.abort();
    const dual=!!s?.dual;
    s=null;
    if(window.location.hash==="#sequence")window.history.replaceState(window.history.state,"",location.pathname+location.search);
    dialog.close();
    body.innerHTML=foot.innerHTML="";
    felt.hidden=true;
    if(dual)MiaiReview.resume();
  }
  function frame(title,wide=false){
    el("seqTitle").textContent=title;
    const label=dialog.querySelector(".ct-header small");
    if(label)label.textContent="MIAI C · 连续复盘";
    dialog.classList.toggle("sq-wide",wide);
    felt.hidden=!wide;
    body.innerHTML=foot.innerHTML="";
    body.scrollTop=0;
  }
  function busy(label){
    frame("逐局盲练");
    body.innerHTML=`<div class="ct-busy" role="status"><i></i><b>${label}</b><span>本机原谱 · Miai C</span></div>`;
  }
  async function send(path,param,done,fail){
    loading?.abort();
    const req=loading=new AbortController();
    const timer=setTimeout(()=>req.abort(),90000);
    try{
      const response=await fetch("/api/sequence/"+path,{method:"POST",
        body:JSON.stringify(param),headers:{"Content-Type":"application/json"},signal:req.signal});
      const data=await response.json();
      if(!response.ok)throw Error(typeof data.detail==="string"?data.detail:"请求未通过校验，请重新选局。");
      if(loading===req && s)done(data);
    }catch(e){
      if(loading===req && s)fail(e.name==="AbortError"?"本机请求超时，请重试。":
        e instanceof TypeError?"无法完成请求，请检查本机服务。":e.message);
    }finally{
      clearTimeout(timer);
      if(loading===req)loading=null;
    }
  }
  function error(msg,back=false){
    frame("未能还原牌局");
    body.innerHTML=`<p class="ct-alert" role="alert">${esc(msg)}</p>`;
    foot.innerHTML=button("close","关闭")+(back?button("list","换一局",true):button("retry","重新读取",true));
  }
  function open(entry_id,seat,hand=null,event=null,expected=null,dual=null){
    mount();
    if(dialog.open && !leave())return;
    s={source:{entry_id,seat},cards:[],done:new Set(),dual};
    if(!dialog.open)dialog.showModal();
    busy("正在读取小局");
    return send("hands",s.source,data=>{
      s.menu=data;
      if(expected&&data.stamp!==expected)return error("牌谱已更新，请刷新逐巡明细。");
      const i=Number.isInteger(hand)?data.hands.findIndex(h=>h.hand===hand):-1;
      if(i>=0)start(i,event);else if(dual)error("找不到这一局，请重新载入逐巡复盘。");else list();
    },msg=>error(msg));
  }
  function list(){
    if(s.series)return series();
    if(!leave())return;
    loading?.abort();
    s={source:s.source,menu:s.menu,done:s.done,cards:[]};
    frame("选一局，重做关键选择");
    body.innerHTML=`<div class="ct-subhead"><b>${esc(s.menu.name)} 视角</b><span>共 ${s.menu.hands.length} 局</span></div>
      <p class="ct-instruction">每局抽取 1–4 个关键动作，也包含实战判断合理的局。按实际顺序作答，最后再看模型建议和结算。</p>
      <div class="sq-hands">${s.menu.hands.map((r,i)=>button("hand-"+i,esc(r.label)+(s.done.has(i)?"<small>已练</small>":""))).join("")}</div>
      <p class="ct-caption">本次回看不改变牌谱评分，也不计入独立新题成绩。已练标记在关闭窗口时清除。</p>`;
    foot.innerHTML=button("close","返回牌谱")+button("draw",s.done.size===s.menu.hands.length?"随机重练":"随机抽一局",true,!s.menu.hands.length);
  }
  function start(i,event=null){
    s.event=event;
    s.hand=i;
    s.cards=[];s.picks=[];s.results=null;s.index=0;s.pick=null;s.locked=false;s.wait=false;
    busy("正在核对本局的公开信息和合法动作");
    send("start",{...s.source,stamp:s.menu.stamp,hand:s.menu.hands[i].hand,event},
      data=>{s.current=data;display();},msg=>error(msg,true));
  }
  function confirmPick(){
    if(!s || s.wait || s.results || s.pick==null)return;
    const cur=s.current;
    s.locked=s.wait=true;
    display();
    send("answer",{token:cur.token,step:cur.step,pick:s.pick},data=>{
      s.wait=false;s.locked=false;
      s.cards.push(cur.question);
      s.picks.push(s.pick);s.pick=null;
      if(data.results){
        s.results=data.results;s.outcome=data.outcome;s.index=0;
        s.done.add(s.hand);
        if(s.series)s.completed.add(s.name);
      }else s.current=data;
      display();
    },msg=>{
      s.wait=false;
      display();
      el("sqError").textContent=msg+"　可重试同一选择或返回选局。";
    });
  }
  function tiles(q,choice,result){
    const b=q.board;
    renderSharedTable("sq",b,q.shanten,q.waits,q.at_furiten,q.actions.some(o=>o.mjai_type==="hora"));
    const top=result?.all_legal[0],tagged=new Set();
    el("sqHumanHand").innerHTML=b.human_hand.map((pai,i)=>{
      const pos=q.actions.findIndex(o=>o.mjai_type==="dahai" && o.pai===pai);
      const picked=choice?.pai===pai && choice.mjai_type==="dahai" && !tagged.has(pai);
      const best=top?.pai===pai && (top.mjai_type==="dahai" || top.mjai_type==="reach") && !tagged.has(pai);
      tagged.add(pai);
      const playable=pos>=0 && !result && !s.locked;
      const cls=(b.has_drawn_gap && i===b.human_hand.length-1?"drawn-gap ":"")+
        (playable?"playable ":"")+(picked||best?"hint-pick ":"");
      const tile=tileHtmlForBoard(pai,b.dora_tiles,"lg",cls);
      const mark=best||picked?`<span class="tile-opt-tag ${best?"best":""}">${best?"★ ":""}${picked?"我":""}</span>`:"";
      return playable?`<button type="button" class="hand-slot sq-tile" data-sq="pick-${pos}" aria-label="${move(q.actions[pos])}" aria-pressed="${picked}">${mark}${tile}</button>`:
        `<div class="hand-slot">${mark}${tile}</div>`;
    }).join("");
    rescaleTableStage(felt);
  }
  function display(){
    const done=!!s.results,index=done?s.index:s.current.step;
    const q=done?s.cards[index]:s.current.question;
    const b=q.board,r=s.results?.[index],choice=q.actions[done?s.picks[index]:s.pick];
    frame(s.dual?(done?"逐巡复盘":"还原当巡"):done?"回看判断":"连续盲练",true);
    tiles(q,choice,r);
    if(done)return reveal(q,r,choice);
    const first=!index;
    const actions=freeActionOrder(q.actions).map(o=>
      `<button type="button" data-sq="pick-${q.actions.indexOf(o)}" aria-pressed="${o===choice}" ${s.locked?"disabled":""}>${move(o)}</button>`).join("");
    const discard=q.actions.some(o=>o.mjai_type==="dahai");
    body.innerHTML=`<div class="ct-subhead"><b>${esc(s.menu.name)}</b><span>第 ${index+1} / ${s.current.total} 手</span></div>
      <div class="sq-bars">${Array.from({length:s.current.total},(_,i)=>'<i class="'+(i<index?"done":i===index?"now":"")+'"></i>').join("")}</div>
      <section class="ct-round"><span>${esc(b.round_label)} · ${b.honba} 本场 · 第 ${q.turn} 巡</span>
      <strong>${b.seat_ranks[0]} 位 · ${fmt(b.scores[0])} 点</strong><span>供托 ${b.kyotaku} 根 · 剩余 ${b.live_left} 张</span></section>
      <p class="ct-instruction">${first?"只根据这一刻的牌面作答。确认后不能返回修改。":"已回到实战路线。当前局面沿用原谱，与你上一手的选择无关。"}</p>
      <div class="ct-actions">${actions}</div>
      <div class="ct-choice" aria-live="polite"><small>本次选择</small><strong>${choice?move(choice):discard?"点击手牌切牌":"请选择一个动作"}</strong></div>
      <p class="ct-caption">${discard&&actions?"点击手牌为普通切牌，特殊动作用上方按钮。":""}全部完成后，才会显示原选和结算。</p>
      <p id="sqError" role="alert"></p>`;
    foot.innerHTML=(s.dual?button("close","返回逐巡复盘",false,s.wait):button("list","换一局",false,s.wait))+button("confirm",s.wait?"提交中…":s.locked?"重试提交":index+1===s.current.total?"确认并看复盘":"确认，进入下一手",true,!choice||s.wait);
  }
  function compare(other){
    if(!s?.results)return;
    const r=s.results[s.index], board=s.cards[s.index].board;
    const pick=r.all_legal.find(o=>o.action_idx===r.chosen);
    const view=decisionReview.compare({...r,board},pick,other);
    if(view)decisionReview.mountDetail(el("sqEvidence"),view);
  }
  function context(r){
    const names=["自己","下家","对家","上家"];
    return r.context.map(([n,riichi],i)=>{
      const prev=s.results[s.index-1]?.context[i];
      const change=prev && (n!==prev[0] || riichi!==prev[1])?" · 新":"";
      const value=riichi?"立直":n?n+" 副露":"门清";
      return `<div class="${riichi?'sq-riichi':n?'sq-open':''}" title="${change?"与上一题相比，副露或立直状态变化":""}"><small>${names[i]}${change}</small>${value}</div>`;
    }).join("");
  }
  function reveal(q,r,choice){
    const o=s.outcome,actual=r.all_legal.find(a=>a.action_idx===r.actual);
    const chosen=r.all_legal.find(a=>a.action_idx===r.chosen);
    const after=s.results.length-1>s.index;
    const tabs=s.cards.map((c,i)=>`<button type="button" aria-pressed="${s.index===i}" data-sq="review-${i}">
      <small>${c.turn} 巡</small><span class="ct-${s.results[i].grade}">${grade[s.results[i].grade]}</span></button>`).join("");
    body.innerHTML=`<div class="ct-subhead"><b>${esc(q.board.round_label)} · ${q.board.honba} 本场</b><span>本次妙手 ${s.results.filter(x=>x.grade==="ok").length} / ${s.results.length}</span></div>
      ${typeof TeacherUI!=="undefined"?TeacherUI.compare(r,chosen):""}
      <nav aria-label="切换关键巡" class="ct-tabs sq-tabs">${tabs}</nav>
      <section class="sq-turn"><b>第 ${q.turn} 巡</b> · ${esc(r.reasons.join(" · "))}</section>
      ${typeof ReviewLens!=="undefined"?ReviewLens.button(r,chosen):""}
      <div class="sq-context">${context(r)}</div>
      ${r.facts && r.unit?`<p class="ct-caption">${esc(r.facts)}</p>`:""}
      <dl class="aug-moves"><div><dt>本次选择</dt><dd>${move(choice)}</dd></div>
      <div><dt>${r.primary?"Miai C":"历史"} 首选</dt><dd>${move(r.all_legal[0])}</dd></div>
      <div><dt>实战原选</dt><dd>${move(actual)}</dd></div></dl>
      <p class="ct-caption">实战原选 · ${grade[r.diagnoses[r.actual].grade]}　 / 　本次 · ${grade[r.grade]}</p>
      ${r.note?`<section class="sq-note"><b>这一巡怎么想</b><p>${esc(r.note)}</p></section>`:""}
      ${MoveDiagnosis.render({...r,board:q.board},chosen)}
      ${!s.dual && r.unit && featured.length?button("fresh","练陌生题 · "+units[r.unit]):""}
      <div class="decision-review"><div id="sqEvidence" class="dr-body"></div></div>
      <section class="sq-end"><small>实战结算 · ${o.wall==="recorded"?"原谱牌山":"重建牌山，未知牌序由本机补全"}</small>
        <h3>${esc(o.label)}　${o.net>0?"+":""}${fmt(o.net)} 点</h3>
        <p>全局 ${o.decisions} 次自主选择，${o.bad} 次明显分歧。${esc(o.note)}</p>
        ${o.later_discards?"<p>最后一个可选动作之后仍有出牌，后续强制动作未列为选择题。</p>":""}
      </section>`;
    foot.innerHTML=s.dual?button("close","返回逐巡复盘",true):Number.isInteger(s.event)?button("list","选其他局")+button("close","返回逐巡",true):
      button("list","返回选局")+button(after?"review-"+(s.index+1):"replay",after?"看下一手":"再练本局",true);
    if(typeof ReviewLens!=="undefined") ReviewLens.bind(body,{...r,board:q.board,turn:q.turn},chosen);
    compare(r.chosen===r.all_legal[0].action_idx && r.actual!==r.chosen?r.actual:undefined);
  }
  function click(e){
    const alternative=e.target.closest("#sqEvidence button[data-choice]");
    if(alternative && s?.results){
      compare(Number(alternative.dataset.choice));
      el("sqEvidence").querySelector(".dr-good [aria-pressed=true]")?.focus({preventScroll:true});
      return;
    }
    const btn=e.target.closest("button[data-sq]");
    if(!btn || btn.disabled || !s)return;
    const [act,num]=btn.dataset.sq.split("-"),i=Number(num);
    if(act==="close")return close();

    if(act==="retry")return s.dual?open(s.source.entry_id,s.source.seat,s.dual.hand,s.dual.event,s.dual.g.stamp,s.dual):open(s.source.entry_id,s.source.seat);
    if(act==="list")return list();
    if(act==="feature")return feature(i);
    if(act==="hand")return start(i);
    if(act==="draw"){
      const all=s.menu.hands.map((_,j)=>j),remaining=all.filter(j=>!s.done.has(j));
      const options=remaining.length?remaining:all;
      return start(options[Math.floor(Math.random()*options.length)]);
    }
    if(act==="pick" && !s.locked && !s.results){
      const top=body.scrollTop;
      s.pick=i;display();body.scrollTop=top;
      foot.querySelector('[data-sq="confirm"]')?.focus({preventScroll:true});
    }
    if(act==="confirm")return confirmPick();
    if(act==="review"){s.index=i;display();}
    if(act==="replay")return start(s.hand);
    if(act==="fresh"){
      const unit=s.results[s.index].unit;
      if(unit && CoachTraining.augustFresh)CoachTraining.augustFresh(unit);
    }
  }
  function removed(id){sync(featured.filter(row=>row.entry_id!==id));}
  return {open,openHand:open,openEvent:open,sync,series,removed};
})();
