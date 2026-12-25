// The ranked overlay never changes Miai C's candidates, values or practice score.
const RankPanel = (() => {
  const pos = ["自家","下家","对家","上家"];
  const places = ["","一","二","三","四"];
  const profileKey = "dojo.placement.v1";
  const esc = s => paipuHtml(String(s));
  const signed = n => (n>0?"+":"")+n;
  const fmt = n => n.toLocaleString("en-US");
  const pct = (n,total) => (100*n/total).toFixed(1)+"%";
  const states = new WeakMap();
  let profile = {level:"雀豪1",room:"玉",all:false};
  try {
    const p = JSON.parse(localStorage.getItem(profileKey));
    if (p && RankPoints.table(p.level,p.room,false,p.all))
      profile = {level:p.level,room:p.room,all:p.all};
  } catch {}
  function estimate(ctx,rank,score) {
    const n=RankPoints.estimate(profile.level,profile.room,ctx.east,rank,score,profile.all);
    return n==null ? "—" : signed(n)+(profile.level==="魂天"?" 魂珠":" pt");
  }
  function profileName(ctx) {
    return profile.level+" · "+profile.room+(ctx.east?"东":"南")+(profile.all?" · 全魂天":"");
  }
  function options(list,selected) {
    return list.map(([value,title])=>`<option value="${esc(value)}"${selected===value?" selected":""}>${esc(title)}</option>`).join("");
  }
  function stakes(ctx) {
    const {level,room,all}=profile;
    const table=RankPoints.table(level,room,ctx.east,all);
    const celestial=level==="魂天";
    const unit=celestial?"魂珠":"pt";
    const diff=i=>Number((table[i]-table[i+1]).toFixed(2));
    const levelSel=options(RankPoints.levels.map(l=>[l,l]),level);
    const roomSel=options(RankPoints.rooms(level).map(r=>[r,r+"之间"]),room);
    return `<div class="rk-line"><label>段位 <select data-rk="level">${levelSel}</select></label>
      <label>场馆 <select data-rk="room">${roomSel}</select></label><span>${ctx.east?"东风":"半庄"}</span></div>
      ${celestial?`<label><input type="checkbox" data-rk="all"${all?" checked":""}> 全员魂天，魂珠翻倍</label>`:""}
      <div class="rk-bases">${table.map((n,i)=>`<div>${places[i+1]}位<b>${signed(n)}</b></div>`).join("")}</div>
      <p class="rk-tip">四升三 <b>+${diff(2)}</b> · 三升二 +${diff(1)} · 二升一 +${diff(0)} ${unit}</p>
      <p>若一位率和素点收益不变，最终四位率每增加 1 个百分点，二位率要增加约 <strong>${(diff(2)/diff(1)).toFixed(2)}</strong> 个百分点才能抵消。</p>
      <p>${celestial?"魂珠只按最终顺位结算。":"上表仅含顺位分。终局另加（持点 − 25,000）÷ 1,000，向上取整。估算未计保底和升降段重置。"}</p>
      <small>本机练习设置，按对局场次切换东风或半庄。调整设置只改变段位试算。</small>
      <div class="rk-links"><a href="https://mahjongsoul.com/news/46/" target="_blank" rel="noreferrer">段位场规则</a>
      <a href="https://game8.jp/jantama/631616" target="_blank" rel="noreferrer">段位点表</a>
      <a href="https://riichi.miai.moe/" target="_blank" rel="noreferrer">模型说明</a></div>`;
  }
  function updateProfile(key,value) {
    if (key==="level" && RankPoints.levels.includes(value)) {
      profile.level=value;
      const rooms=RankPoints.rooms(value);
      if (!rooms.includes(profile.room)) profile.room=rooms.at(-1);
      profile.all=false;
    } else if (key==="room" && RankPoints.rooms(profile.level).includes(value)) profile.room=value;
    else if (key==="all" && profile.level==="魂天") profile.all=!!value;
    try { localStorage.setItem(profileKey,JSON.stringify(profile)); } catch {}
  }

  function contextLine(ctx) {
    const {rank,byRank,scores}=ctx;
    const diff=i=>Math.abs(scores[0]-scores[byRank[i]]);
    if (rank===4) return diff(2)?"距三位 "+fmt(diff(2)):"与三位同点";
    return diff(3)?"领先四位 "+fmt(diff(3)):"与四位同点";
  }
  function pressure(ctx,state) {
    const {byRank,scores,rank}=ctx;
    const seat=rank===4?byRank[2]:byRank[3];
    const tie=ctx.pov<(ctx.pov+seat)%4 ? "我同点优先" : "对方同点优先";
    let note=rank===4 ? "追"+pos[seat] : "防"+pos[seat]+"反超";
    if (rank===1) note=(scores[0]===scores[byRank[1]]?"与二位同点":"领先二位 "+fmt(scores[0]-scores[byRank[1]]))+" · 对"+pos[seat];
    if (rank===2 || rank===3) note+=" · 距"+places[rank-1]+"位 "+fmt(scores[byRank[rank-2]]-scores[0]);
    const caution=[];
    if (state.canReach) {
      const after=Placement.afterStick(ctx);
      if (after>rank) caution.push("立直成立扣 1,000 点后，暂降至第"+places[after]+"位。");
    }
    if (rank===3) {
      const incoming=Placement.minimum(ctx,seat,seat,4,state.deposit);
      if (incoming) caution.push(pos[seat]+"自摸 "+incoming.label+" 起，也会让你落四。");
    }
    if (rank===4 && ctx.round>=ctx.last) {
      if (ctx.dealer===0) caution.push("你是庄家。小和未升位时通常还能连庄，留意击飞。");
      else {
        const small=Placement.sheet(ctx,0,seat)[0];
        const direct=Placement.settle(ctx,0,seat,small);
        const sides=byRank.slice(0,2).filter(s=>{
          const result=Placement.settle(ctx,0,s,small);
          return result.final && result.rank===4;
        });
        if (sides.length) caution.push("荣和"+sides.map(s=>pos[s]).join("或")+" "+small.label+" 点仍以四位终局。"+
          (direct.rank<4?"同样打点直击"+pos[seat]+"可脱四。":""));
      }
    }
    return `<div class="rk-context">${note} · ${tie}</div>`+
      (caution.length?`<p class="rk-warn">${caution.join("")}</p>`:"");
  }
  function exercise(board,state) {
    const ctx=Placement.afterDeclaration(board);
    const {target,deposit}=state;
    let pending="";
    if(ctx!==board) {
      const now=Placement.minimum(board,0,board.pending,target);
      const immediate=state.canRon?"现在荣和宣言牌不收新棒，目标最低 "+(now?.label??"—")+" 点。":"当前不能荣和宣言牌。";
      pending='<p class="rk-warn">'+pos[board.pending]+'立直尚未成立。'+immediate+
        '下表按无人荣和、立直成立后计算。'+pos[board.pending]+'余 '+fmt(ctx.scores[board.pending])+' 点，你暂列第'+places[ctx.rank]+'位。</p>';
    }
    const {opponents,tsumo}=Placement.thresholds(ctx,target,deposit);
    const hint=ctx.rank===1?"保一":ctx.rank===4 && target===3?"脱四":"升"+places[target];
    const targetSel=ctx.rank>2 ? `<select aria-label="目标顺位" data-rk="target">${options(
      Array.from({length:ctx.rank-1},(_,i)=>[i+1,"至少"+places[i+1]+"位"]),target)}</select>` :
      "<b>"+(ctx.rank===1?"保住一位":"升至一位")+"</b>";
    const cell=o=>o?.label??"—";
    const ready=Placement.drawRanks(ctx,true,deposit);
    const noten=Placement.drawRanks(ctx,false,deposit);
    return pending+`<div class="rk-line">${targetSel}<span>自摸最低 <strong>${cell(tsumo)}</strong></span></div>
      <table><thead><tr><th>对手</th><th>点差¹</th><th>荣和${hint}</th><th>${ctx.rank===4?"同分优先":"放铳落四"}</th></tr></thead>
      <tbody>${opponents.map(({seat,rank,ron,danger})=>{
        const early=ctx.pov<(ctx.pov+seat)%4;
        return `<tr${rank===state.target || (rank===4 && ctx.rank===3)?' class="rk-target"':""}>
          <th scope="row">${pos[seat]} · ${rank}位${seat===ctx.dealer?" 庄":""}</th>
          <td>${signed(ctx.scores[0]-ctx.scores[seat])}</td><td class="rk-rise">${cell(ron)}</td>
          <td class="${danger?"rk-fall":""}">${ctx.rank===4?(early?"自己":pos[seat]):cell(danger)}</td></tr>`;
      }).join("")}</tbody></table>
      <small>¹ 自己减对方。已计 ${ctx.honba} 本场、${ctx.pot} 根供托，表内为所需基础打点。— 表示单倍役满内达不到。按单家和牌试算，未判断手牌能否做成。${ctx.east?"东风战按东四起判断终局。":""}</small>
      ${state.canReach?`<label class="rk-check"><input type="checkbox" data-rk="deposit"${deposit?" checked":""}> 立直成立后再看风险（先扣 1,000 点）</label>`:""}
      ${pressure(ctx,state)}
      <details class="rk-try"${state.trial?" open":""}><summary>试算一手牌 · 和牌、放铳与流局</summary>
        ${trial(ctx,state)}
        <small>荒牌流局时，听牌可排第 ${ready.join(" / ")} 位${noten.length?"，不听可排第 "+noten.join(" / ")+" 位":""}。按已知立直与罚符试算，不含流满。</small>
      </details>`;
  }

  function trial(ctx,state) {
    const routes=[[0,"自己自摸"],...[1,2,3].map(s=>[s,"荣和"+pos[s]]),
      ...[1,2,3].map(s=>[-s,"放铳给"+pos[s]]),...[1,2,3].map(s=>[3+s,pos[s]+"自摸"])];
    const r=state.route;
    const winner=r<0?-r:r>3?r-3:0, payer=r<0?0:r>3?r-3:r;
    const sheet=Placement.sheet(ctx,winner,payer);
    const payment=sheet.find(p=>p.label===state.payment) || sheet[0];
    const after=Placement.settle(ctx,winner,payer,payment,state.deposit);
    const gain=after.scores[0]-ctx.scores[0];
    const end=after.final ? " · "+profileName(ctx)+" 估算 "+estimate(ctx,after.rank,after.scores[0]) : "";
    const missed=winner===0 && after.rank>state.target ? " · 未达目标" : "";
    return `<div class="rk-line">
       <select data-rk="route" aria-label="和牌方式">${options(routes,r)}</select>
       <select data-rk="payment" aria-label="基础打点">${options(sheet.map(p=>[p.label,p.label+(p.tsumo?"（自摸）":" 点")]),payment.label)}</select>
      </div><p class="rk-tip">自己 ${signed(gain)} 点，结算后 <b>${fmt(after.scores[0])} · 第${places[after.rank]}位</b>${missed}<br>${after.next}${end}</p>`;
  }

  function samples(pz,pick,ctx) {
    const v=decisionReview.selected(pz,pick);
    if (!v) return "";
    const name=o=>esc(decisionReview.moveName(o));
    const data=pz.analysis || {};
    const options=[...pz.ranked];
    for (const o of [v.chosen,v.other]) if (!options.some(a=>a.action_idx===o.action_idx)) options.push(o);
    const meta=o=>data[o.action_idx];
    const mode=currentPerspective(pz);
    const chasing=ctx.rank===4;
    const first=meta(v.best), second=meta(v.other);
    const pair=Placement.paired(first,second);
    const n=first?.n_rollouts;
    const working=["partial","computing"].includes(pz.deep_status)||["computing","partial"].includes(pz.analysis_status);
    const heading=mode==="original"?"原局手牌":mode==="public"?"实战视角":"旧存档";
    const note="统计本小局结算后暂列的名次。连庄或延长后，最终顺位仍会变化。"+
      (typeof MatchStudy==="undefined"?"":MatchStudy.samplingNote(pz.board,mode));
    if (!Placement.counts(first) || !n) {
      const status=working?"等待同一批局面结算…":n===0?"没有完成结算的样本。":"存档缺少顺位统计。";
      return `<p>${status}${!working && (pz.puzzle_id || pz.replay?.seed!=null)?"点精算重新推演。":""}</p><small>${note}</small>`;
    }
    const labels=chasing?["脱四","rk-rise"]:["落四","rk-fall"];
    const count=o=>chasing?o.n_rollouts-o.placement.counts[3]:o.placement.counts[3];
    const rows=options.map(o=>{
      const row=meta(o);
      const c=Placement.counts(row);
      const mark=o.action_idx===v.best.action_idx?"首选":o.action_idx===v.chosen.action_idx?"本次":
        o.is_actual?"原局":o.action_idx===v.other.action_idx?"对照":"";
      const title=`<th scope="row">${name(o)}${mark?" <small>"+mark+"</small>":""}</th>`;
      if (!c || !row.n_rollouts) return `<tr>${title}<td colspan="3">无样本</td></tr>`;
      const curr=row.n_rollouts;
      const ev=Number.isFinite(row.mean_delta)?signed(row.mean_delta):"—";
      return `<tr class="${[v.best.action_idx,v.other.action_idx].includes(o.action_idx)?"rk-target":""}">
         ${title}<td>${ev}</td><td>${pct(c[0]+c[1],curr)}</td>
         <td class="${labels[1]}">${pct(count(row),curr)}</td></tr>`;
    }).join("");
    let pairedText="";
    if (pair && pair.n) {
      const {x,y}=pair;
      const diff=100*(x-y)/pair.n;
      const verdict=x===y ? "次数相同" : "首选"+labels[0]+"比例"+((chasing?-diff:diff)<0?"低":"高")+" "+Math.abs(diff).toFixed(1)+" 个百分点";
      pairedText=`<p class="rk-tip">${name(v.best)} 与 ${name(v.other)} 同局面对比<br>仅前者${labels[0]} ${chasing?y:x} 次，仅后者${labels[0]} ${chasing?x:y} 次。${verdict}。${x+y<10 || Math.abs(x-y)<2*Math.sqrt(x+y)?"差异尚不稳定。":""}</p>`;
    } else if (!second) {
      const canRun=(pz.puzzle_id || pz.replay?.seed!=null) && !["computing","partial"].includes(pz.deep_status);
      pairedText=`<p>对照项 ${name(v.other)} 尚未推演。${canRun?'<button type="button" class="rk-retry" onclick="triggerDeepRollout()">加入对照项精算</button>':"「决策分析 → 候选与牌效」可换另一项。"}</p>`;
    }
    const lines=options.filter(o=>Placement.counts(meta(o)) && meta(o).n_rollouts).map(o=>{
      const a=meta(o);
      return `<tr><th scope="row">${name(o)}</th>${a.placement.counts.map(t=>"<td>"+t+"</td>").join("")}
        <td>${rateInterval95(count(a),a.n_rollouts)}</td></tr>`;
    }).join("");
    const detail=`<div class="rk-line"><b>${heading}${first.ruleset==="mjsoul"?" · 雀魂":first.ruleset==="tenhou"?" · 天凤":""}</b><span>${working?"推演中 · ":""}已结算 ${n} 盘/项</span></div>
      <table class="rk-samples"><thead><tr><th>打法</th><th>局收支</th><th>前二</th><th>${labels[0]}</th></tr></thead><tbody>${rows}</tbody></table>
      ${pairedText}
      ${!pz._legacyScores && typeof pairedIncomeLine === "function" ? pairedIncomeLine(second, first) : ""}
      <small>${note}同一批样本中的差异会波动，不能据此改判妙手。</small>
      <details class="rk-try"${pz._rankIntervals?" open":""}><summary>名次计数与 95% 抽样区间</summary>
      <table class="rk-counts"><thead><tr><th>打法</th><th>一</th><th>二</th><th>三</th><th>四</th><th>${labels[0]}区间</th></tr></thead><tbody>${lines}</tbody></table>
      <small>每行独立计算 Wilson 区间，未计对手建模误差。两打法使用相同局面，单行区间不能检验配对差异。</small></details>`;
    return typeof Precision==="undefined"?detail:Precision.stage(n,detail,"rank");
  }

  let playState, playKey;
  function render(host,ctx,state,pz,pick) {
    const same=host._rkState===state;
    const active=state.tab;
    if (same && active!=="samples" && active!=="match" && host._rkProfile===profileName(ctx) && !state.dirty) return;
    state.dirty=false;
    if (!same) {
      host._rkState=state;
      host.hidden=false;
      host.innerHTML=`<details class="rk-main"${state.open?" open":""}>
        <summary><b>顺位与避四</b><span>第${places[ctx.rank]}位</span><strong>${contextLine(ctx)}</strong></summary>
        <div class="rk-body"><div class="rk-tabs"></div><div class="rk-content"></div></div>
      </details>`;
      host.querySelector("details").ontoggle=e=>{state.open=e.target.open;};
    }
    host._rkProfile=profileName(ctx);
    const tabs=host.querySelector(".rk-tabs"), body=host.querySelector(".rk-content");
    if (tabs.dataset.active!==active) {
      tabs.dataset.active=active;
      tabs.innerHTML=[["points","点差条件"],...(pz?[["samples","本局推演"],["match","终局推演"]]:[]),["stakes","段位点"]]
        .map(([id,label])=>`<button type="button" data-tab="${id}" aria-pressed="${id===active}">${label}</button>`).join("");
    }
    if (same && body.querySelector(".rk-try")) {
      if (body.dataset.tab==="points") state.trial=body.querySelector(".rk-try").open;
      if (body.dataset.tab==="samples") pz._rankIntervals=body.querySelector(".rk-try").open;
    }
    body.dataset.tab=active;
    const html=active==="stakes"?stakes(ctx):active==="points"?exercise(ctx,state):
      active==="match"?MatchStudy.view(pz,pick,ctx,profile,profileName(ctx)):samples(pz,pick,ctx);
    if (body._last!==html) {
      body.innerHTML=html;
      body._last=html;
    }
    const update=selector=>{
      state.dirty=true;
      render(host,ctx,state,pz,pick);
      host.querySelector(selector)?.focus({preventScroll:true});
    };
    tabs.onclick=e=>{
      const tab=e.target.closest("button")?.dataset.tab;
      if (!tab || tab===state.tab) return;
      state.tab=tab;
      update('button[aria-pressed="true"]');
    };
    body.onclick=e=>{
      const action=e.target.closest("button[data-match]")?.dataset.match;
      if (action==="run") MatchStudy.start(pz,pick);
      if (action==="stop") { MatchStudy.cancel(); renderPuzzle(); }
    };
    body.onchange=e=>{
      const el=e.target, key=el.dataset.rk;
      if (!key) return;
      if (key==="compare") {
        const select=document.querySelector("#pzDecisionReview select");
        select.value=el.value;
        select.dispatchEvent(new Event("change",{bubbles:true}));
        body.querySelector('[data-rk="compare"]')?.focus({preventScroll:true});
        return;
      }
      if (key==="scope") pz._terminalMode=el.value;
      else if (key==="target" || key==="route") {
        state[key]=Number(el.value);
        if (key==="route") {
          // Keep the same hand value when switching ron targets.
          state.payment=body.querySelector('[data-rk="payment"]').value;
        }
      } else if (key==="payment") state.payment=el.value;
      else if (key==="deposit") state.deposit=el.checked;
      else updateProfile(key,el.type==="checkbox"?el.checked:el.value);
      update('[data-rk="'+key+'"]');
    };
  }
  function init(ctx,canReach) {
    return {open:ctx.round>=ctx.last, tab:"points", target:Math.max(1,Placement.afterDeclaration(ctx).rank-1),canReach,
      route:0, payment:null, trial:false,deposit:false};
  }
  function close(host) {
    if (!host) return;
    host.hidden=true;
    host.innerHTML="";
    host._rkState=null;
    host._rkProfile=null;
  }
  function puzzle(pz,pick) {
    const host=document.getElementById("pzPlacement");
    if (!host || !pick || pz._legacyScores) return close(host);
    const ctx=Placement.situation(pz.board,pz.replay);
    if (!ctx) return close(host);
    if (!states.has(pz)) {
      const choices=pz.all_legal||pz.ranked;
      states.set(pz,{...init(ctx,choices.some(o=>o.mjai_type==="reach")),
        canRon:choices.some(o=>o.mjai_type==="hora")});
    }
    render(host,ctx,states.get(pz),pz,pick);
  }
  function play(game) {
    const host=document.getElementById("playPlacement");
    if (!host || game.pending_round_summary || game.game_over) return close(host);
    const ctx=Placement.situation(game,game.replay);
    if (!ctx) return close(host);
    const canReach=game.legal_actions.some(o=>o.kind==="riichi");
    const id=[game.replay?.seed,ctx.pov,ctx.last,ctx.round,ctx.honba].join("-");
    const canRon=game.legal_actions.some(o=>o.kind==="ron");
    const signature=[...ctx.scores,ctx.pot,canReach,canRon,ctx.pending,...ctx.riichi].join("-");
    if (id!==playKey) {
      playKey=id;
      playState=init(ctx,canReach);
    } else if (playState.signature!==signature) {
      const futureRank=Placement.afterDeclaration(ctx).rank;
      const retain=playState.rank===futureRank;
      playState={...init(ctx,canReach),open:playState.open,tab:playState.tab,trial:playState.trial,
        route:playState.route,payment:playState.payment,target:retain?playState.target:Math.max(1,futureRank-1)};
    }
    playState.signature=signature;
    playState.canRon=canRon;
    playState.rank=Placement.afterDeclaration(ctx).rank;
    render(host,ctx,playState,null,null);
  }
  function final(game) {
    const me=game.game_over?.standings?.find(s=>s.seat===0);
    if (!me) return "";
    const ctx={east:game.game_mode==="4p-red-east"};
    return `<div class="rank-note">按${profileName(ctx)}试算 · 第${places[me.rank]}位 · ${estimate(ctx,me.rank,me.score)}（保底与升降段前）</div>`;
  }

  // Only fetch the expanded replay. Never attach player metadata to a puzzle.
  function timeline(data,entry,seat) {
    const s=seat.seat;
    const final=data.final_scores;
    const rank=Placement.order(final).indexOf(s)+1;
    const level=data.levels[s];
    const room=String(entry.room||"").match(/(王座|铜|银|金|玉)之间/)?.[1];
    const east=/东风|東風|四人[东東]/.test(entry.room);
    const mode=east || /半庄|半荘|四人南/.test(entry.room);
    const known=Number.isFinite(data.grading[s]) && level!=="魂天";
    const official=room && level && known;
    const usePreset=!level && RankPoints.rooms(profile.level).includes(room);
    const use=usePreset?profile.level:level;
    const group=usePreset?profile.all:level==="魂天" && data.levels.every(l=>l===level);
    const pts=mode?RankPoints.estimate(use,room,east,rank,final[s],group):null;
    const result=official?`牌谱记录 ${level} · ${signed(data.grading[s])} pt`:
      pts!==null?`按${use}${group?"全魂天":""}估算 · ${signed(pts)} ${use==="魂天"?"魂珠":"pt"}`:"";
    const gap=scores=>{
      const order=Placement.order(scores), rank=order.indexOf(s)+1;
      const margin=scores[s]-scores[order[rank===4?2:3]];
      return {rank,margin};
    };
    let dropped=0,escaped=0;
    const rows=data.rounds.map(r=>{
      const before=gap(r.start), after=gap(r.end);
      const fall=before.rank!==4 && after.rank===4, rise=before.rank===4 && after.rank!==4;
      if (fall) dropped++;
      if (rise) escaped++;
      const why=r.winners.includes(s)?(r.loser==null?"自摸":"荣和"):r.loser===s?"放铳":
        !r.winners.length?"流局":r.loser==null?"被自摸":"横移";
      const delta=r.end[s]-r.start[s];
      const index=seat.bads?.findIndex(b=>b.round_idx===r.idx)??-1;
      const button=index>=0?`<button type="button" class="rk-retry" data-action="puzzle" data-seat="${s}" data-index="${index}" title="重做这局的第一道错题">重做</button>`:"";
      return `<tr${fall?' class="rk-fall"':rise?' class="rk-rise"':""}><th scope="row">${esc(r.label)}</th>
        <td>${why}</td><td>${signed(delta)}</td><td>${before.rank}→${after.rank}</td>
        <td>${signed(after.margin)}</td><td>${button}</td></tr>`;
    }).join("");
    return `<summary><b>顺位回顾</b><span>${result || data.rounds.length+" 局 · 第"+places[rank]+"位"}</span></summary>
      <div class="rk-history-body">
        <p>${data.rounds.length} 局 · 落四 ${dropped} 次 · 脱四 ${escaped} 次 · 终局 ${fmt(final[s])} 点</p>
        <table><thead><tr><th>局次</th><th>结果</th><th>收支</th><th>顺位</th><th>余量</th><th>错题</th></tr></thead><tbody>${rows}</tbody></table>
        <small>余量为局后领先四位的点数。负数表示落后第三，同点按起家顺序。重做会打开该局第一道错题。${!official && pts!==null?(usePreset?"牌谱缺段位，使用练习段位估算。":"按记录段位估算。"):""}</small>
      </div>`;
  }
  function attachHistory(root) {
    const host=root.querySelector?.(".rk-history");
    if (!host) return;
    const entry=paipuLibEntries.find(e=>e.id===paipuLibExpandedId);
    const selected=Number(host.dataset.seat);
    const seat=entry?.seats?.find(s=>s.seat===selected);
    if (!seat) return;
    const load=async()=>{
      try {
        if (!entry._rankData) {
          const res=await fetch("/api/paipu/placement/"+encodeURIComponent(entry.id));
          if (!res.ok) throw Error();
          entry._rankData=await res.json();
        }
        if (host.isConnected) host.innerHTML=timeline(entry._rankData,entry,seat);
      } catch {
        if (host.isConnected) host.innerHTML="<summary>顺位回顾</summary><small>无法核对牌谱点数，其他复盘功能仍可使用。</small>";
      }
    };
    host.ontoggle=()=>{entry._rankOpen=host.open;};
    host.open=!!entry._rankOpen;
    load();
  }
  return {puzzle,play,final,attachHistory,timeline};
})();
