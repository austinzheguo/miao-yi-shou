// Build the prompt solely from the public board and unranked legal actions.
const Thinking=(()=>{
  const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const tile=t=>decisionReview.tileName(t);
  const label=o=>o.mjai_type==="dahai"?"切"+tile(o.pai):o.mjai_type==="reach"?"立直切"+tile(o.pai):
    o.mjai_type==="chi"?"用"+o.consumed.map(tile).join("、")+"吃"+tile(o.pai):
    o.mjai_type==="pon"?"碰"+tile(o.pai)+"（用"+o.consumed.map(tile).join("、")+"）":o.label;
  const calls=["chi","pon","daiminkan"];
  const who=["","下家","对家","上家"];
  const prefs="miao.thinking.v511";
  const button=(key,text,selected=false,extra="")=>`<button type="button" data-ct="${key}" class="${extra}" aria-pressed="${selected}">${esc(text)}</button>`;
  const choices=(q,types)=>q.actions.flatMap((o,i)=>types.includes(o.mjai_type)?[[i,label(o)]]:[]);
  function eligible(s,q){
    return (s.jade||s.august||s.pair)&&!s.results&&s.params?.mode!=="august_check"&&
      !(s.jade&&s.params?.step>=25)&&!q.actions.some(o=>o.mjai_type==="hora");
  }
  function path(q,a){
    const b=q.board,r=choices(q,["reach"]),c=choices(q,calls),d=choices(q,["dahai"]);
    const steps=[];
    const goal=["aim","你优先保留什么？","这一步只记录思路。交卷后，用牌形和点差检验你的理由。",
      [["tempo","速度与进张"],["win","打点和成役"],["safe","安全退路"],["place","顺位条件"]]];
    if(r.length&&d.length){
      steps.push(["reach","如果立直，切哪张？","先固定立直。比较待牌种类、未见张数，以及是否会振听。",r],
                 ["plain","如果不立直，切哪张？","可以默听，也可以拆听改良。默听时先确认普通荣和有没有役。",d]);
      if(!b.melds?.[0]?.length)steps.push(["dama","按刚选的不立直切法，普通荣和有役吗？","只看仍有未见张的待牌。先不计振听、海底等偶然条件。宝牌只能加番，不能单独起和。",
        [["break","已经拆听"],["all","每种待牌都有役"],["some","部分待牌有役"],["no","都没有役"],["dead","听牌但待牌全见"]]]);
      steps.push(goal);
    }else if(c.length&&choices(q,["none"]).length){
      steps.push(["method","如果鸣，选哪一种？","即使最后准备跳过，也先找出最想保留的鸣法。比较用掉的搭子和赤五。",c]);
      const cuts=q.post_call?.[a.method];
      if(cuts?.length)steps.push(["cut","鸣完准备切哪张？","已扣除鸣牌使用的牌并排除食替。检查剩余对子和可以继续进张的搭子。",cuts.map(t=>[t,tile(t)])]);
      steps.push(["role","准备靠什么役和牌？","宝牌不能单独成役。选择一条打算走的路线，交卷后核对副露限制。",
        [["value","役牌"],["simple","断幺九"],["flush","混一色／清一色"],["other","其他役或尚未确定"]]],goal);
    }else if(d.length){
      const pressure=[1,2,3].some(i=>b.riichi_declared[i]||b.melds[i].filter(m=>[...calls,"kakan"].includes(m.type)).length>=2);
      if(pressure){
        steps.push(["rivals","谁已经立直或至少两副露？","选择全部符合条件的对手。两副露是警戒信号，不能直接判为听牌。",
           [2,4,8,6,10,12,14].map(m=>[m,[1,2,3].filter(i=>m&(1<<i)).map(i=>who[i]).join("＋")])],
          ["safe","手中有没有对这些人都安全的现物？","挑一张共同现物。副露家只认本人的牌河，立直家还可核对立直后通过的牌。",
            [...Array.from(new Set(d.map(([i])=>q.actions[i].pai))).map(t=>[t,tile(t)]),["none","没有共同现物"]]],
          ["intent","准备怎么处理这一巡？","想清楚这手的收益和退出条件，再决定要承担几次危险。",[["push","进攻"],["turn","迂回"],["fold","弃和"]]]);
      }
      steps.push(goal,["shape","按你计划的打法，切完是几向听？","想好最终要打的牌，先预判切后的速度。这里问的是切完的手牌。",[[0,"听牌"],[1,"一向听"],[2,"二向听"],[3,"三向听或以上"]]]);
    }
    if(steps.length&&/^南[34]局/.test(b.round_label)&&[3,4].includes(b.seat_ranks?.[0])&&b.scores?.length===4){
      const points=q.swing_points||3900;
      steps.unshift(["swing",`四位直击三位 ${points} 点，能反超吗？`,"仅比较现在的三、四位。忽略本场和供托，先不考虑同分判位。",
        [["ahead","四位反超"],["tie","恰好同分"],["behind","四位仍落后"]]]);
    }
    return steps;
  }
  function state(s,q){
    if(!eligible(s,q))return null;
    if(s.guided==null){
      s.guided=true;
      try{s.guided=localStorage.getItem(prefs)!=="direct";}catch{}
    }
    if(s.thoughtRound!==s.round){
      s.thoughtRound=s.round;
      s.thoughts=[];
    }
    s.thoughts??=[];
    const a=s.thoughts[s.index]??={};
    const steps=path(q,a);
    if(!steps.length)return null;
    const at=steps.findIndex(([k])=>a[k]==null);
    const direct=s.picks[s.index]!=null&&at>=0;
    return {a,steps,at,direct,active:s.guided&&at>=0&&!direct};
  }
  function head(s,q){
    const data=state(s,q);
    if(!data)return "";
    const {a,steps,at}=data, now=at===-1?steps.length:at;
    const toggle=`<div class="think-mode">${button("guide-on","分步推理",s.guided&&!data.direct)}${button("guide-off","直接作答",!s.guided||data.direct)}</div>`;
    if(!s.guided||(s.picks[s.index]!=null&&at>=0))return toggle;
    const crumbs=steps.slice(0,now).map(([key,title,note,options],idx)=>{
      const v=options.find(o=>o[0]===a[key])?.[1]||"已选";
      return button("editstep-"+idx,(idx+1)+"　"+v,false,"think-chip");
    }).join("");
    const [k,title,note,list]=steps[at]||["last","现在做最终选择","点手牌或动作按钮。提交前点上方任一步可重选，只有最终动作计入训练分。",[]];
    const opts=list.map(([v,t],i)=>button("think-"+i,t)).join("");
    return `<section class="think-panel">
      <div class="think-top">${toggle}<small>${at<0?"最终判断":"第 "+(at+1)+" 步"} · ${now+1} / ${steps.length+1}</small></div>
      <div class="think-rail">${Array.from({length:steps.length+1},(_,i)=>`<i class="${i<=now?"filled":""}"></i>`).join("")}</div>
      ${crumbs?'<div class="think-chips">'+crumbs+'</div>':""}
      <h3 tabindex="-1">${esc(title)}</h3><p>${esc(note)}</p>
      ${opts?'<div class="think-options">'+opts+'</div>':""}
    </section>`;
  }
  function handle(s,act,num,index){
    if(s.frozen||s.saving||!["guide","editstep","think","pick"].includes(act))return false;
    const q=s.round.questions[s.index],data=state(s,q);
    if(!data)return false;
    const {a,steps,at,active}=data;
    if(act==="guide"){
      if(s.guided===(num==="on")&&!data.direct)return true;
      if(s.guided)s.thoughts[s.index]={};
      s.guided=num==="on";
      try{localStorage.setItem(prefs,s.guided?"steps":"direct");}catch{}
      // Changing mode must not erase answers already confirmed on other cards.
      if(s.guided&&at>=0)s.picks[s.index]=null;
    }else if(act==="editstep"){
      if(!steps[index])return true;
      for(const [k] of steps.slice(index))delete a[k];
      s.picks[s.index]=null;
    }else if(active){
      const [key,,,options]=steps[at];
      let choice=options[index];
      if(act==="pick"){
        const o=q.actions[index];
        choice=options.find(([val])=>key==="reach"||key==="plain"?q.actions[val]?.pai===o?.pai:
            (key==="safe"||key==="cut")&&val===o?.pai);
        if(!choice){showToast("请先完成当前推理步骤，或切换到直接作答。");return true;}
      }
      if(choice)a[key]=choice[0];
    }else return false;
    return true;
  }
  function payload(s){
    if(!s.thoughts||s.thoughtRound!==s.round)return {};
    return {thinking:s.picks.map((x,i)=>{
      const q=s.round.questions[i], a=s.thoughts[i];
      return a&&path(q,a).every(([k])=>a[k]!=null)?a:null;
    })};
  }
  function explain(r){
    const rows=r?.reasoning?.rows;
    if(!rows?.length)return "";
    const recap=r.grade==="ok"&&rows.some(x=>x.passed===false)?
      '<p class="rv-note">最终动作已通过。'+(r.jade?"推理还有分歧，保留成绩，次日可重练。":"再检查标记的步骤。")+"</p>":"";
    return `<section class="think-panel think-report"><div class="think-top"><h3>逐步核对</h3><small>仅最终动作计分</small></div>${recap}${rows.map(x=>`<article>
      <div><b>${esc(x.title)}</b>${x.passed==null?"":x.passed?'<span class="ok">吻合</span>':'<span class="miss">再检查</span>'}</div>
      <p>${esc(x.text)}</p></article>`).join("")}<small>路线比较来自 Miai C 的动作评价。向听、待牌和现物按当时可见信息核算。思路提示供复盘，不推断模型动机。</small></section>`;
  }
  return {head,state,handle,payload,explain,path};
})();
if(typeof module!=="undefined"&&module.exports)module.exports=Thinking;
