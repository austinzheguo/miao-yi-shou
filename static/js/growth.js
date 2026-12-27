// All metrics come from verified local snapshots. The page never needs raw
// event streams, account numbers, hidden hands or decision labels.
const GrowthReport = (() => {
  const topics={
    riichi:["立直取舍","合法动作包含立直时，分别检查是否立直和切哪张。","先选听牌形，再回答立直与否。比较默听能否和牌、剩余和牌张、打点和改良。"],
    threat:["无人立直 · 多副露","没有对手立直，至少一家有两组以上副露的受压切牌。","逐家核对役牌、副露、宝牌与牌河。对手开门并不能证明已听牌。"],
    open:["自己开门后受压","自己已开门，面对立直或同一对手至少两副露的受压切牌。","有役以后重新数向听、有效进张和退路，压力变化时再决定是否继续。"],
    guard:["门清对立直","自己未开门，已有对手立直的受压切牌。","找出对每位立直者分别安全的牌，再比较听牌质量与打点。"],
    call:["第一声鸣牌","尚未开门时可鸣或过的询问。即使最后没鸣，前面跳过的询问也算机会。","鸣之前说出役种、鸣后切牌和下一组进张，再与保留门清的路线比较。"],
    chase:["南二南三 · 三四位","半庄南二或南三，当巡处于三、四位的切牌、立直与鸣牌机会。南三同时计入另一组。","先算一手能否越过目标对手，再看余局与亲番是否允许等待更好的手牌。"],
    place:["南三南四 · 三四位","半庄南三或南四，当巡处于三、四位的切牌、立直与鸣牌机会。","还原当巡点差、供托和同分次序，判断速和、取听或守备的价值。"],
    pressure:["所有受压切牌","对手立直或同一对手至少两副露时的普通切牌。立直、鸣牌等机会有独立分类。","分开对照立直与副露压力，避免只盯着最显眼的一家。"],
    discard:["常规切牌","没有已成立的对手立直或同一对手两副露，且没有优先分类的普通切牌。","同向听先看未见进张，再比较好形变化和安全牌。"],
    all:["全部选择","包含切牌、立直、鸣牌、杠、和牌及特殊选择。每个可自主选择的动作只记一次。","先找多场反复出现的相同判断，再回到原局核实。"]
  };
  const units=["riichi","threat","open","guard","call","place"];
  const contrasts={guard:"门清对立直",riichi:"立直",call:"首鸣",threat:"多副露攻守",open:"开门受压",chase:"南场追分"};
  const metrics={
    turn:["逐次选择","次","每次同类机会都计入。一局多次受压或连续缓立，都会重复计数。"],
    first:["每局首次","局","每个小局只看第一次同类机会，保留没有明显分歧的判断。首鸣从第一次能鸣时算起。"],
    hand:["整局有无","局","有同类机会的小局中，出现过明显分歧就记一局。分类只看该局第一次明显分歧。"]
  };
  const priority="场景可重叠，不能相加。建议先练按每局首次的分歧率排序，限至少 20 局有机会、2 场有首次分歧的专项。";
  const gate="每段至少 5 场、20 个小局有同类机会才列差值。";
  const phases={first:"原题首答",repeat:"原题重练",fresh:"同类新题",check:"隔日盲测"};
  const esc=x=>String(x??"").replace(/[&<>"']/g,k=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[k]));
  const num=n=>Number(n).toLocaleString("zh-CN");
  const pct=(a,b)=>b?(100*a/b).toFixed(1)+"%":"—";
  const rate=s=>pct(s.bad,s.n);
  const pair=(a,b)=>b?num(a)+" / "+num(b):"—";
  const clock=t=>t?new Date((t+28800)*1000).toISOString().slice(0,16).replace("T"," "):"";
  const date=t=>clock(t).slice(0,10);
  const period=p=>p.n?date(p.oldest)+" 至 "+date(p.newest):"暂无对局";
  const avg=p=>p.known?(p.ranks.reduce((s,n,i)=>s+(i+1)*n,0)/p.known).toFixed(2):"—";
  const cutMode=x=>x.kind==="rolling"?"最新同步与本机原谱":x.kind==="catalog"?"目录快照":"本机开局";
  const scopeLabel=x=>x.name+" · "+x.suffix+" · "+x.room+" · "+cutMode(x);
  const current=d=>d.scopes.find(x=>x.id===d.scope);
  const fraction=(a,b)=>b?pair(a,b)+" · "+pct(a,b):"—";
  const button=(action,label,accent=false)=>'<button type="button" data-grow="'+action+'"'+(accent?' class="gr-cta"':'')+'>'+label+'</button>';
  const south=k=>k==="chase"||k==="place";
  const sceneIds=scope=>Object.keys(topics).filter(k=>!south(k)||scope.room.endsWith("南"));

  function project(s,metric){
    // first_bad is conditional on an affected hand. Never use it as a denominator.
    if(metric==="first")return {...s,...s.first};
    if(metric==="hand")return {...s,n:s.hands,bad:s.bad_hands};
    return s;
  }
  function recommendation(d){
    const counts=d.total.scenes;
    const eligible=[...units,"chase"].map(key=>({key,...counts[key].first}))
      .filter(s=>s.n>=20 && s.bad_games>=2);
    return eligible.sort((a,b)=>b.bad/b.n-a.bad/a.n || b.bad_games-a.bad_games)[0]?.key||"all";
  }
  function comparison(earlier,latest,metric="turn"){
    const a=project(earlier,metric),b=project(latest,metric);
    const reason=!a.n||!b.n?"有一段暂无机会":Math.min(a.games,b.games)<5?"每段至少需 5 场有机会":
      Math.min(a.hands,b.hands)<20?"每段至少需 20 局有机会":"";
    if(reason)return {label:"暂不比较",note:reason,tone:""};
    const change=(b.bad/b.n-a.bad/a.n)*100;
    const x=Math.abs(change).toFixed(1),flat=x==="0.0";
    return {label:flat?"持平":(change>0?"+":"−")+x+" 个百分点",
      note:"后段减前段 · "+metrics[metric][0],tone:flat?"":change>0?"gr-warm":"gr-good"};
  }
  function specific(key,raw,metric="turn"){
    const whole=metric==="hand",unit=metrics[metric][1];
    if(!raw.n)return "所选范围还没有此类可分析的机会。";
    if(whole&&!raw.bad_hands)return "目前未见明显分歧。";
    const s=whole?raw.first_bad:project(raw,metric);
    const prefix=whole?"每局只看首次分歧。":"";
    const part=(a,b)=>whole?num(a)+" 局":b?pair(a,b):"暂无机会";
    if(south(key)){
      return prefix+"三位时分歧 "+part(s.bad-s.fourth_bad,s.n-s.fourth)+"，四位时 "+part(s.fourth_bad,s.fourth)+
        (s.far?"。其中四位落后第三 ≥ 8,000 点时 "+part(s.far_bad,s.far)+"。":"。");
    }
    if(key==="threat"||key==="open"){
      const [field,one,two]=key==="threat"?["own_open","自己已副露","自己门清"]:["vs_riichi","有对手立直","仅多副露压力"];
      const n=s[field],b=s[field+"_bad"];
      return prefix+one+"时分歧 "+part(b,n)+"，"+two+"时 "+part(s.bad-b,s.n-n)+"。";
    }
    if(key==="call"||key==="riichi"){
      const [skip,take]=key==="call"?["跳过","鸣牌"]:["不立直","立直"];
      const side=(actual,best,b,n,cut)=>{
        const value=whole?num(b)+" 局":n?fraction(b,n):"暂无机会";
        const same=cut&&b?"（同切 "+num(cut.same_cut)+" "+unit+"）":"";
        return "实战"+actual+"、首选"+best+" "+value+same;
      };
      return (whole?prefix:"按实战选择分别看明显分歧。")+side(skip,take,s.missed,s.n-s.taken,s.cut?.missed)+"。"+side(take,skip,s.extra,s.taken,s.cut?.extra)+"。"+
        (s.variant?"另有 "+num(s.variant)+" "+unit+"方向一致，具体动作有明显分歧。":"")+
        (key==="riichi"&&(s.diff_cut||s.unknown_cut)?
          "方向相反的分歧中，"+[s.diff_cut?"异切 "+num(s.diff_cut)+" "+unit:"",s.unknown_cut?"切牌不可比 "+num(s.unknown_cut)+" "+unit:""].filter(Boolean).join("，")+"。不能把评价差都归因于是否立直。":"");
    }
    return s.bad?"":"目前未见明显分歧。";
  }
  function guide(key,s,metric){
    if(!s.n)return "";
    const c=metric==="hand"?s.first_bad:project(s,metric);
    if(key==="riichi"&&c.diff_cut){
      return "重打时先遮住立直选项，数清每种切法的待牌和未见张。固定切牌后，再比较立直与默听。";
    }
    if(key==="call"&&s.taken>s.first.taken){
      return "全程实际首鸣 "+num(s.taken)+" 次，其中 "+num(s.taken-s.first.taken)+" 次先过再鸣。重打时比较第一次能鸣和真正开门时的役、向听变化与退路。";
    }
    if((key==="open"||key==="threat"||key==="guard")&&s.bad_hands>s.first.bad){
      return "先找第一次受压后新出现的立直、副露和危险牌。每次摸牌都重新数向听，指出一张退路，再决定是否继续进攻。";
    }
    if(south(key)&&c.far_bad){
      return "大幅落后时，分别算直击第三、荣和他家和自摸后还差多少，再用剩余亲番和局数决定是否保留打点。";
    }
    return topics[key][2];
  }
  function detail(key,raw,metric){
    if(!raw.n)return;
    if(key==="riichi"||key==="call"){
      const a=raw.first;
      if(raw.n===a.n)return;
      const later={};
      for(const k of ["n","bad","taken","missed","extra","variant","diff_cut","unknown_cut"]){
        later[k]=raw[k]-a[k];
      }
      return ["同局第二次及以后 · 分歧 "+pair(later.bad,later.n)+" 次",
        specific(key,later,"turn")+" 同一局可重复计数。重打时指出两次选择间手牌或场况有何变化。"];
    }
    if(!["guard","open","threat","pressure"].includes(key))return;
    const whole=metric==="hand",s=whole?raw.first_bad:project(raw,metric);
    if(!s.n)return;
    const groups=[["tenpai","听牌形"],["one_away","一向听"],["two_plus","两向听以上"]];
    const known=groups.reduce((n,[k])=>n+s[k],0);
    if(!known)return;
    const rows=groups.map(([k,name])=>name+" "+(whole?num(s[k+"_bad"])+" 局":s[k]?pair(s[k+"_bad"],s[k]):"暂无机会"));
    if(known<s.n)rows.push("未分类 "+num(s.n-known)+" "+metrics[metric][1]);
    return ["按切牌前向听数看分歧 · "+(whole?"仅首次分歧":metrics[metric][0]),
      rows.join("，")+"。听牌形不保证有役或和牌张仍在。重打时先比较维持听牌或推进一向听要切什么，再找最安全的退路。"];
  }
  function modes(metric){
    const options=Object.entries(metrics).map(([key,m])=>`<button type="button" data-grow="metric-${key}" aria-pressed="${key===metric}">${m[0]}</button>`).join("");
    return `<div class="gr-modes"><div role="group" aria-label="实战统计口径">${options}</div>
      <small aria-live="polite">${metrics[metric][2]}</small></div>`;
  }
  function recurrence(s){
    if(!s.hands)return "";
    const later=s.bad_hands-s.first.bad;
    return `<div class="gr-recurrence"><span>首次就有分歧 <b>${num(s.first.bad)} 局</b></span>
      <span>后来才有分歧 <b>${num(later)} 局</b></span>
      <span>单局 ≥ 2 次分歧 <b>${num(s.repeated_hands)} 局</b></span></div>`;
  }
  function coverage(d){
    const p=d.total,k=current(d),z=p.status,coverage=pct(p.ready,p.n);
    const warning=p.ready<p.n?"逐巡统计仅含已分析的对局。缺谱不会补入更早的场次。":"本范围逐巡缓存已核对。";
    const notReady=[["missing","缺谱"],["pending","待分析"],["outdated","需重评"],["invalid","需核验"]]
      .filter(([key])=>z[key]).map(([key,name])=>name+" "+z[key]).join(" · ");
    const id=d.scope.replace(/-catalog$/,"-local");
    const local=k.kind==="rolling"&&d.scopes.some(s=>s.id===id);
    return `<section class="gr-coverage">
      <div><div class="gr-caption">${cutMode(k)}${k.date?" · 截至 "+esc(k.date):""}　${period(p)}（UTC+8）</div>
        <b>逐巡已分析 ${pair(p.ready,p.n)} 场 · ${coverage}</b>
        <span class="gr-muted">${notReady?"　"+notReady:""}</span>
        <div class="gr-strip" role="img" aria-label="逐巡覆盖 ${coverage}"><i style="width:${coverage}"></i></div>
        <small>${warning}${p.ready&&p.ready<p.n?" 已入库样本可能偏向某些顺位。":""}</small></div>
      <div class="gr-actions">${local?button("local","看本机开局"):""}${d.course?button("intake","雀魂同步",!p.ready):""}</div>
      </section>`;
  }
  function headline(d){
    const p=d.total,a=p.scenes.all,o=p.outcomes;
    const ranks=p.ranks.map((n,i)=>`<span>${i+1}位 <b>${n}</b></span>`).join("");
    const dist=p.known?p.ranks.map((n,i)=>`<i class="gr-rank${i}" style="width:${100*n/p.known}%"></i>`).join(""):"";
    return `<div class="gr-headline">
      <section><h3>终局顺位 <small>${cutMode(current(d))} · ${num(p.known)} 场</small></h3>
        <strong>${avg(p)} <span>均顺 · 四位 ${pct(p.ranks[3],p.known)}</span></strong>
        <div class="gr-strip">${dist}</div><div class="gr-ranks">${ranks}</div>
        ${p.fourth_gap?`<small>已知三四位差的 ${p.fourth_gap} 场四位中，${p.far} 场差 ≥ 8,000 点。</small>`:""}</section>
      <section><h3>逐次分歧率 <small>已逐巡 ${num(p.ready)} 场 · 全部选择</small></h3>
        <strong>${rate(a)} <span>${pair(a.bad,a.n)} 次</span></strong>
        <p>${pair(a.bad_hands,a.hands)} 个有选择的小局出现分歧</p>
        <small>涉及 ${pair(a.bad_games,a.games)} 个有选择的对局</small></section>
      <section><h3>已逐巡样本战绩 <small>${num(p.ready)} 场 · ${num(o.hands)} 局</small></h3>
        <strong>${pct(o.loss,o.hands)} <span>放铳 · ${num(o.loss)} 局</span></strong>
        <p>和牌 ${fraction(o.won,o.hands)}</p>
        <small>自己副露后放铳 ${fraction(o.loss_open,o.opened)}</small></section>
    </div>`;
  }
  function trend(d,topic,metric){
    const a=d.earlier.scenes[topic],b=d.latest.scenes[topic],change=comparison(a,b,metric);
    const [label,unit]=metrics[metric];
    const crossYear=date(d.total.oldest).slice(0,4)!==date(d.total.newest).slice(0,4);
    const width=p=>p.n?Math.min(100,100*p.ready/p.n):0;
    const bars=d.periods.map(p=>{
      const s=project(p.scenes[topic],metric);
      const h=s.n?100*s.bad/s.n:0;
      const range=crossYear?date(p.oldest)+"<br>"+date(p.newest):date(p.oldest).slice(5)+" – "+date(p.newest).slice(5);
      const detail=s.n?label+"分歧 "+pair(s.bad,s.n)+" "+unit+"，有机会 "+s.games+" 场 "+s.hands+" 局":"暂无同类机会";
      return `<div title="${period(p)}，${detail}，已分析 ${p.ready} / ${p.n} 场">
        <span class="gr-range">${range}</span>
        <div class="gr-track ${s.n?"":"gr-absent"}" aria-hidden="true" style="--gr-fill:${h}%"></div>
        <b>${rate(s)}</b><small>${pair(s.bad,s.n)}</small>
        <small class="gr-pop" style="--gr-cover:${width(p)}%">${p.ready}/${p.n}</small><small>${avg(p)}</small></div>`;
    }).join("");
    const part=(name,raw,p)=>{
      const s=project(raw,metric);
      return `<span>${name} · 已分析 ${p.ready}/${p.n} 场<b>${rate(s)} <small>${pair(s.bad,s.n)} ${unit}</small></b>
        有机会 ${num(s.games)} 场 ${num(s.hands)} 局</span>`;
    };
    return `<div class="gr-delta">${part("前段",a,d.earlier)}${part("后段",b,d.latest)}
      <span class="${change.tone}">${change.note}<b>${change.label}</b></span></div>
      <div class="gr-trend" aria-label="按开局时间从早到晚">
      <div><small>开局 · 早 → 晚</small><small>分歧率（0–100%）</small><small>分歧 / 机会（${unit}）</small><small>已分析</small><small>均顺</small></div>
      ${bars}</div>
      <p class="gr-caption">按开局时间对半，下表再分段。均顺取已知顺位。${d.total.ready<d.total.n?"覆盖不齐，差值只反映已分析样本。":"差值是描述性结果，局面难度也会变化。"}</p>`;
  }
  function sceneRows(d,focus,rec,metric){
    const rows=sceneIds(current(d)).map(key=>{
      const s=project(d.total.scenes[key],metric);
      return `<button type="button" data-grow="scene-${key}" aria-pressed="${focus===key}">
        <span>${topics[key][0]}${rec===key && key!=="all"?'<em>建议先练</em>':""}</span>
        <span>${pair(s.bad,s.n)}</span><b>${rate(s)}</b></button>`;
    }).join("");
    return `<section class="gr-scenes"><h3>按判断看实战 <small>${metrics[metric][0]} · 选一项看变化</small></h3>
      <div><span>判断</span><span>分歧 / 机会（${metrics[metric][1]}）</span><span>分歧率</span></div>${rows}
      <p class="gr-caption">${priority}</p></section>`;
  }
  function focusPanel(d,key,metric="turn"){
    const c=d.total.scenes[key],ts=topics[key],s=project(c,metric);
    const more=detail(key,c,metric);
    return `<section class="gr-focus" aria-live="polite">
      <h3>${ts[0]} <small>${metrics[metric][0]} · ${fraction(s.bad,s.n)}</small></h3>
      <p class="gr-caption">${ts[1]}${c.hands?" 整局看，"+pair(c.bad_games,c.games)+" 场、"+pair(c.bad_hands,c.hands)+" 局有分歧。":""}</p>
      ${recurrence(c)}${trend(d,key,metric)}
      <p class="gr-why">${specific(key,c,metric)} ${guide(key,c,metric)}</p>
      ${more?`<details class="gr-context"><summary>${more[0]}</summary><p>${more[1]}</p></details>`:""}
    </section>`;
  }
  function outcomes(o){
    return `<details class="gr-context"><summary>逐巡样本中，放铳时谁开了门？　自己已副露 ${o.loss_open} 局 · 和家已副露 ${o.to_open} 局 · 两者重合 ${o.overlap} 局</summary>
      <div class="gr-matrix"><span>仅看 ${o.loss} 局放铳</span><span>有和家副露</span><span>和家均门清</span>
        <span>自己已副露</span><b>${o.overlap}</b><b>${o.loss_open-o.overlap}</b>
        <span>自己门清</span><b>${o.to_open-o.overlap}</b><b>${o.loss-o.loss_open-o.to_open+o.overlap}</b></div>
      <p class="gr-caption">点给多人也只算一个小局。一家以上和家副露就计入左列。此处看结算结果，练习分类看你当时能观察到的信息。</p></details>`;
  }

  function sample(name,raw,metric){
    const s=project(raw,metric);
    if(!s.coverage)return name+"在所选范围没有对局";
    return name+"覆盖 "+pair(s.ready,s.coverage)+" 场，"+(s.n?
      "有机会 "+num(s.games)+" 场 "+num(s.hands)+" 局，分歧 "+fraction(s.bad,s.n):"暂无同类机会");
  }
  function transfer(key,t,metric="turn"){
    if(key==="chase")return "南二南三可从实战例局进入南场追分或对照盲练。原专项按南三南四取样，单独列在表中。";
    if(!units.includes(key))return "从表中选择一项专项，核对练习前后两段实战。";
    if(!t)return "此课暂无作答。练完后可对照首次练习前后的同类实战。";
    const delta=comparison(t.before,t.after,metric);
    return "首次练习 "+t.start+"。按"+metrics[metric][0]+"统计。"+sample("练前",t.before,metric)+"。"+sample("练后",t.after,metric)+"。"+
      delta.label+"（"+delta.note+"）。";
  }
  function training(d,key,metric="turn"){
    if(!d.course)return "";
    const rows=units.map(k=>{
      const u=d.training[k]||{};
      return `<button type="button" data-grow="train-${k}" aria-pressed="${key===k}">
        <span>${topics[k][0]}</span>${Object.keys(phases).map(p=>`<span>${u[p]?.n?pair(u[p].good,u[p].n):"—"}</span>`).join("")}</button>`;
    }).join("");
    return `<section class="gr-train"><h3>专项训练对照 <small>本机累计 · 妙手 / 作答</small></h3>
      ${d.training_error?`<p class="gr-alert">${esc(d.training_error)}</p>`:`
      <div><span>选课</span>${Object.values(phases).map(p=>"<span>"+p+"</span>").join("")}</div>
      ${rows}
      <p class="gr-why">${esc(transfer(key,d.training[key],metric))}</p>
      <p class="gr-caption">上表合并当前评分版本的两周计划、加练和专项。计划末两天首次出现的题列入同类新题。历史作答仍可在训练记录查看。实战只取所选范围，在首次练习日前后各取最近 30 场，按本机日期排除当天。未补录的场次保留空缺。练后变化不能直接归因于训练。</p>`}
      <footer class="gr-actions">${button("course","进入专项与盲测")}${units.includes(key)?button("fresh","练同类新题",true):""}</footer>
      </section>`;
  }
  const itemsFor=(d,key,metric)=>(metric==="first"?d.first_examples:d.examples)?.[key]||[];
  function examples(d,key,metric="turn"){
    const items=itemsFor(d,key,metric);
    const contrast=d.course&&contrasts[key];
    const picks=items.map((item,i)=>`<div><h4>${esc(item.label)} · 第 ${num(item.turn)} 巡</h4>
        <small>${clock(item.start)} 开局</small>
        <div class="gr-actions">${Number.isInteger(item.event)?button("event-"+i,"重打此手",true):""}${button("replay-"+i,"重练本局")}${south(key)?button("south-"+i,"南场追分"):""}</div></div>`).join("");
    return `<section class="gr-practice"><h3>回到实战 <small>${topics[key][0]}</small></h3>
      ${contrast?`<p class="gr-caption">盲练从最新玉南近 200 场已分析的实战中抽取，不受本页场次选择影响。</p>
        ${button("contrast",contrast+"对照盲练",true)}`:""}
      ${items.length?`<p>${topics[key][2]}</p>${picks}
      <p class="gr-caption">每场至多一局，${metric==="first"?"只取首次机会就有明显分歧的判断":"只取该局首次明显分歧"}。${key==="riichi"||key==="call"?"尽量覆盖两种方向。":""}重练本局会按原谱推进。</p>`:
      `<p>${metric==="first"&&d.total.scenes[key].bad_hands?"首次机会未见明显分歧。切换到「整局有无」查看后来才出现的分歧。":"暂无可回看的同类明显分歧，可查看其他判断。"}</p>
        ${d.course&&d.total.ready<d.total.n?button("intake","查看雀魂同步"):""}`}
      </section>`;
  }
  const rule=d=>`Miai C 已核对 ${d.primary_games||0} 场。实战动作权重低于 1% 计为明显分歧，跳过翻宝牌时点待核的选择。模型权重不能换算为失点。`;
  const notes="仅统计有自主选择的动作。首次机会和整局有无使用同一个分母，每个出现该类机会的小局只计一次。整局有无按该局第一次明显分歧归类，同一局可能有多次分歧。";
  function methodology(d){
    return `<details class="gr-context"><summary>统计口径与局限</summary>
      <p>${esc(rule(d))}</p><p>${notes}</p><p>目录快照先按账号、房间和实际开局时间截取最近场次，再核对牌谱与模型版本。顺位可来自目录，逐巡与放铳只看已分析牌谱。重导同场优先原生本人视角。</p>
      <p>本机开局只包含已核对身份、房间和时间的本机对局，可能遗漏未导入场次。列表尾码用于区分同名账号。${d.skipped?" 本机有 "+num(d.skipped)+" 份雀魂记录因身份、房间或时间不足等未采用。":""}</p>
      <p>${gate}同一场的多个小局仍有关联，无法排除对手、手牌难度、局数或缺谱造成的影响。</p>
      </details>`;
  }
  function markdown(d,metric="first"){
    const p=d.total,a=p.scenes.all,o=p.outcomes,rec=recommendation(d);
    const ids=sceneIds(current(d)),[label,unit]=metrics[metric];
    const periodCell=raw=>{
      const s=project(raw,metric);
      return s.n?fraction(s.bad,s.n)+"（"+s.games+" 场 "+s.hands+" 局）":"暂无机会";
    };
    const clean=s=>s.replace(/[\r\n\t|<>#*_\[\]~!`\\]/g," ");
    const lines=["# 喵之一手 · 打法成长报告","",clean(scopeLabel(current(d)))+" · "+period(p)+"（UTC+8）",
      "","所选 "+p.n+" 场，已分析 "+p.ready+" 场。"+(p.n===p.ready?"":"逐巡仅限已分析，缺谱不回填。"),
      "","终局顺位 "+p.ranks.join(" / ")+"，均顺 "+avg(p)+"，已知 "+p.known+" 场。",
      "","## 已逐巡样本战绩 · "+p.ready+" 场 · "+o.hands+" 局","","明显分歧 "+fraction(a.bad,a.n)+"，涉及 "+pair(a.bad_hands,a.hands)+" 个有选择的小局。",
      "","和牌 "+fraction(o.won,o.hands)+"，放铳 "+fraction(o.loss,o.hands)+"。放铳时自己副露 "+o.loss_open+" 局，和家副露 "+o.to_open+" 局，重合 "+o.overlap+" 局。",
      "","## 实战对照","",notes,"",priority,"",
      "|场景|逐次选择（次）|每局首次（局）|整局有无（局）|单局至少两次分歧（局）|",
      "|---|---|---|---|---|"];
    for(const k of ids){
      const s=p.scenes[k],initial=project(s,"first");
      lines.push(["",topics[k][0],fraction(s.bad,s.n),fraction(initial.bad,initial.n),fraction(s.bad_hands,s.hands),num(s.repeated_hands),""].join("|"));
    }
    lines.push("","## 前后段趋势 · "+label,"",metrics[metric][2],"",
      "按开局时间对半，前段覆盖 "+pair(d.earlier.ready,d.earlier.n)+" 场，后段覆盖 "+pair(d.latest.ready,d.latest.n)+" 场。括号内列出有同类机会的场数和局数。"+gate,"",
      "|场景|前段分歧 / 机会（"+unit+"）|后段分歧 / 机会（"+unit+"）|后段减前段|","|---|---|---|---|");
    for(const k of ids){
      const a=d.earlier.scenes[k],b=d.latest.scenes[k];
      lines.push(["",topics[k][0],periodCell(a),periodCell(b),comparison(a,b,metric).label,""].join("|"));
    }
    lines.push("","## 全部选择 · 按开局时间分段","","|时间|已分析 / 所选|均顺|"+label+"分歧 / 机会（"+unit+"）|","|---|---|---|---|");
    for(const block of d.periods){
      lines.push(["",period(block),pair(block.ready,block.n),avg(block),periodCell(block.scenes.all),""].join("|"));
    }
    if(p.ready)lines.push("","## 练习重点","",rec==="all"?"样本尚不足以推荐优先专项。":"建议先练 "+topics[rec][0]+"。");
    for(const k of ids.filter(k=>(contrasts[k]||units.includes(k))&&p.scenes[k].n)){
      const s=p.scenes[k];
      lines.push("","### "+topics[k][0],"",topics[k][1],"",
        "首次就有分歧 "+num(s.first.bad)+" 局，后来才出现 "+num(s.bad_hands-s.first.bad)+" 局。"+(s.repeated_hands?
        "有 "+num(s.repeated_hands)+" 局出现多次分歧，单局最多 "+num(s.worst)+" 次。":""));
      const modes=k==="riichi"||k==="call"?["first","hand","turn"]:[metric];
      for(const mode of modes){
        const text=specific(k,s,mode);
        if(text)lines.push("",metrics[mode][0]+" · "+text);
      }
      const more=detail(k,s,metric);
      if(more)lines.push("",more[0]+"。"+more[1]);
      lines.push("","重打提示 · "+guide(k,s,metric));
    }
    if(d.course){
      lines.push("","## 本机专项对照","",d.training_error||"同版计划、加练和专项的累计妙手 / 作答。仅按所选实战核对首次练习日前后各最近 30 场，排除当天，不能据此推断因果。");
      if(!d.training_error)for(const k of units){
        const t=d.training[k]||{};
        lines.push("","### "+topics[k][0],"",Object.keys(phases).map(x=>phases[x]+" "+(t[x]?.n?pair(t[x].good,t[x].n):"—")).join(" · "),"",transfer(k,d.training[k],metric));
      }
    }
    lines.push("","## 统计口径","",clean(rule(d)),"","目录快照按真实开局截取，本机开局只统计已核对本机牌谱。缺少分析时，分歧不宜外推至全部对局。同场多个小局仍有关联，趋势只描述这批样本。","");
    return lines.join("\n");
  }

  let dialog,body,actions,status,title,abort,data,topic,metric="first";
  const sizeLabel=n=>n?"近 "+n+" 场":"全部";
  function controls(d){
    const scopes=d.scopes.map(s=>`<option value="${esc(s.id)}"${s.id===d.scope?" selected":""}>${esc(scopeLabel(s))} · ${s.games} 场</option>`).join("");
    actions.innerHTML=`<select aria-label="账号、房间与样本范围">${scopes}</select>
      <div class="gr-sizes" role="group" aria-label="按开局时间截取">${[30,50,100,200,0].map(n=>`<button type="button" data-grow="size-${n}" aria-pressed="${d.window===n}">${sizeLabel(n)}</button>`).join("")}</div>`;
    title.querySelector('[data-grow="export"]').disabled=false;
  }
  function render(d,keep=false){
    const rec=recommendation(d);
    if(!keep||!sceneIds(current(d)).includes(topic))topic=rec;
    controls(d);
    const warning=d.warning?`<div class="gr-alert">${esc(d.warning)}</div>`:"";
    const detail=d.total.ready?
      `${modes(metric)}<div class="gr-split">${sceneRows(d,topic,rec,metric)}${focusPanel(d,topic,metric)}</div>
      <details class="gr-context" data-level ${document.body?.dataset?.detail==="pro" || body.querySelector?.("details[data-level]")?.open?"open":""}>
        <summary>详细指标 · 和牌、放铳与副露</summary>${outcomes(d.total.outcomes)}
      </details>
      <div class="gr-lower">${examples(d,topic,metric)}${training(d,topic,metric)}</div>`:
      `<div class="gr-empty"><h3>暂无可比对的逐巡记录</h3>
       <p>已知顺位仍可查看。补录并完成当前版本的 Miai C 分析后，刷新这里查看分歧与具体局面。</p></div>${training(d,topic,metric)}`;
    body.innerHTML=warning+headline(d)+coverage(d)+detail+methodology(d);
    body.scrollTop=0;
  }
  function choose(key,source){
    // Keep keyboard focus on the row. Only change dependent panels.
    topic=key;
    if(source==="metric"){
      body.querySelectorAll("button[data-grow^=metric-]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.grow==="metric-"+metric)));
      body.querySelector(".gr-modes small").textContent=metrics[metric][2];
      body.querySelector(".gr-scenes").outerHTML=sceneRows(data,key,recommendation(data),metric);
    }
    body.querySelectorAll("button[data-grow^=scene-]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.grow==="scene-"+key)));
    const pane=body.querySelector(".gr-focus");
    if(pane)pane.outerHTML=focusPanel(data,key,metric);
    const practice=body.querySelector(".gr-practice");
    if(practice)practice.outerHTML=examples(data,key,metric);
    const chart=body.querySelector(".gr-train");
    if(chart)chart.outerHTML=training(data,key,metric);
    if(source==="metric")return;
    if(source==="train")body.querySelector('[data-grow="train-'+key+'"]')?.focus({preventScroll:true});
    const next=body.querySelector(source==="train"?".gr-train .gr-why":".gr-focus");
    if(next && next.getBoundingClientRect().bottom>body.getBoundingClientRect().bottom){
      next.scrollIntoView({block:source==="train"?"center":"nearest"});
    }
  }
  async function load(scope=null,size=200,keep=false){
    abort?.abort();
    const request=abort=new AbortController();
    data=null;
    status.textContent="";
    actions.innerHTML="";
    title.querySelector('[data-grow="export"]').disabled=true;
    body.innerHTML='<div class="gr-empty" role="status">正在核对逐巡缓存与训练记录…</div>';
    try{
      const response=await fetch("/api/growth/report",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({scope_id:scope,window:size}),signal:request.signal});
      const result=await response.json();
      if(request!==abort)return;
      if(!response.ok)throw Error(typeof result.detail==="string"?result.detail:"报告暂时无法读取。");
      if(!result.scopes.length){
        body.innerHTML=`<div class="gr-empty"><h3>还没有可核对的本人雀魂实战</h3>
          <p>${esc(result.warning||"本地 AI 对战和何切不计入成长。请同步本人雀魂实战，确认账号、房间和开局时间。")}</p>${document.documentElement.dataset.phone?"<p>请在电脑「牌谱复盘」登录同步，再点刷新。</p>":button("intake","在电脑同步雀魂",true)}</div>`;
        return;
      }
      data=result;
      lastScope=data.scope;lastWindow=data.window;
      render(data,keep);
    }catch(e){
      if(request!==abort||request.signal.aborted)return;
      data=null;
      body.innerHTML=`<div class="gr-empty" role="alert"><h3>报告暂不可用</h3><p>${esc(e instanceof TypeError?"无法连接电脑服务，请检查启动窗口。":e.message)}</p>${button("reload","重新读取",true)}</div>`;
    }
  }
  function save(){
    const url=URL.createObjectURL(new Blob([markdown(data,metric)],{type:"text/markdown;charset=utf-8"}));
    const link=document.createElement("a");
    link.download="喵之一手-成长报告-"+current(data).suffix+"-"+current(data).room+"-"+cutMode(current(data))+"-"+data.total.n+"场-"+metrics[metric][0]+"-"+date(data.total.newest)+".md";
    link.href=url;
    dialog.appendChild(link);
    link.click();
    link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
  }
  async function click(event){
    const btn=event.target.closest("button[data-grow]");
    if(!btn||btn.disabled)return;
    const [act,arg]=btn.dataset.grow.split("-");
    status.textContent="";
    if(act==="close")return dialog.close();
    if(act==="reload")return load(data?.scope,data?.window,!!data);
    try{
      if(act==="intake"){
        if(document.getElementById("intakeDialog")?.open)return dialog.close();
        return AccountSync.open();
      }
      if(!data)return;
      if(act==="export")return save();
      if(act==="metric"){
        if(metric!==arg&&Object.hasOwn(metrics,arg)){
          metric=arg;
          choose(topic,act);
        }
        return;
      }
      if(act==="contrast"){
        btn.disabled=true;
        status.textContent="正在用本机 Miai C 复核对照题…";
        try{
          await ReplayIntake.openContrast(topic);
          if(btn.isConnected)status.textContent="";
        }catch(e){
          if(btn.isConnected)status.textContent=e.message||"暂时无法开始对照盲练。";
        }finally{
          btn.disabled=false;
        }
        return;
      }
      if(act==="size")return load(data.scope,Number(arg),true);
      if(act==="local")return load(data.scope.replace(/-catalog$/,"-local"),data.window,true);
      if(act==="scene"||act==="train")return choose(arg,act);
      if(act==="course")return await CoachTraining.august(topic);
      if(act==="fresh")return await CoachTraining.augustFresh(topic);
      const item=itemsFor(data,topic,metric)[Number(arg)];
      if(!item)return;
      if(act==="event")return await SequenceReview.openEvent(item.entry_id,item.seat,item.hand,item.event,item.stamp);
      if(act==="south")return await SouthTraining.open(item.entry_id,item.seat,item.hand);
      if(act==="replay"){
        if(SequenceReview.openHand)return await SequenceReview.openHand(item.entry_id,item.seat,item.hand);
        return await SequenceReview.open(item.entry_id,item.seat);
      }
    }catch(e){
      status.textContent="暂时无法打开，请刷新并确认对应功能已就绪。";
    }
  }
  function init(){
    dialog=document.createElement("dialog");
    dialog.id="growthDialog";
    dialog.setAttribute("aria-labelledby","growthDialogTitle");
    dialog.innerHTML=`<div class="gr-title"><h2 id="growthDialogTitle">打法成长报告</h2>
      <div class="gr-actions">${button("reload","刷新")}${button("export","导出报告")}${button("close","关闭")}</div></div>
      <div class="gr-controls"></div><div class="gr-status" role="alert"></div><div class="gr-body" tabindex="0"></div>`;
    document.body.appendChild(dialog);
    body=dialog.querySelector(".gr-body");
    actions=dialog.querySelector(".gr-controls");
    status=dialog.querySelector(".gr-status");
    title=dialog.querySelector(".gr-title");
    dialog.addEventListener("click",click);
    actions.addEventListener("change",e=>{if(data)load(e.target.value,data.window);});
    dialog.addEventListener("close",()=>{
      if(dialog.open)return;
      abort?.abort();abort=data=null;
      if(location.hash==="#growth")history.replaceState(null,"",location.pathname+location.search);
    });
  }
  let lastScope=null, lastWindow=200;
  async function open(){
    if(!dialog)init();
    if(dialog.open&&data)return load(data.scope,data.window,true);
    if(!dialog.open){
      if(typeof Workspace==="undefined")dialog.showModal();
      else Workspace.present(dialog);
    }
    await load(lastScope,lastWindow);
  }
  return {open,topics,project,...(typeof module==="object"&&module.exports?{recommendation,comparison,specific,transfer,markdown,project,
    focusPanel,examples,sceneRows,guide,training,modes}: {})};
})();
if(typeof module==="object"&&module.exports)module.exports=GrowthReport;
