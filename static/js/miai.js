// Read-only archive. Grading and spaced review share the regular training flow.
const MiaiReview=(()=>{
  "use strict";
  const dialog=()=>document.getElementById("miaiDialog");
  const esc=x=>paipuHtml(String(x??""));
  const count=x=>x.toLocaleString("zh-CN");
  const rate=(n,d)=>d?(100*n/d).toFixed(1)+"%":"—";
  const prob=p=>p<.0001?"<0.01%":p>=.00995&&p<.01?"<1%":p>.9999?">99.99%":(100*p).toFixed(p<.01?2:1)+"%";
  const gap=x=>x>0&&x<.005?"<0.01":x>=.395&&x<.4?"<0.40":x>=.995&&x<1?"<1.00":x.toFixed(2);
  const topics={all:"全部",first:"第一声",call:"全部鸣牌",riichi:"立直",pressure:"受压攻守",avoid:"终盘避四",discard:"普通何切"};
  const names={...topics,win:"和牌",kan:"杠牌",special:"特殊动作"};
  const filters={low:"明显分歧",mid:"可改进",near:"近似首选",hit:"命中首选",all:"全部决策"};
  const pattern=/^#miai(?:\/([0-9a-f]{12})\/([1-9]\d{0,2})\/([1-9]\d{0,3}))?$/;
  const hasTarget=()=>pattern.test(location.hash);
  const opt=(r,i)=>r.options[i], m=r=>opt(r,r.best), a=r=>opt(r,r.actual);
  function grade(r){
    if(r.delayed)return "pending";
    if(["hit","near","mid","low","pending"].includes(r.grade))return r.grade;
    if(r.best===r.actual)return "hit";
    if(a(r)[1]<.01)return "low";
    return a(r)[2]<.4?"near":"mid";
  }
  const category=r=>filters[grade(r)]||"时点待核";
  function inTopic(r,k){
    if(k==="all")return true;
    if(k==="first")return r.topic==="call"&&!r.open;
    if(k==="avoid")return r.avoid;
    return r.topic===k;
  }
  const accepts=(r,k)=>k==="all"||grade(r)===k;
  const cacheKey="meow.miai.2612.practice.1", pageSize=24;
  let choices=null,games=[],rows=[],shown=[],page=0,topic="all",filter="low",game="",focus="",opened=new Set();
  let controller,timer,job={},saved={},saveError=false,pinned="",expanded=new Set();

  function loadSaved(){
    try{saved=JSON.parse(localStorage.getItem(cacheKey)||"{}")||{};}
    catch{saved={};saveError=true;}
  }
  const mkKey=(g,r)=>g.stamp+"."+g.seat+"."+r.hand+"."+r.event;
  function qs(sel){return dialog().querySelector(sel);}
  function btn(key,text,main=false,disabled=false){
    return `<button type="button" data-mi="${key}" class="${main?"mi-primary":""}" ${disabled?"disabled":""}>${text}</button>`;
  }
  function opts(obj,v){
    return Object.entries(obj).map(([k,t])=>`<option value="${k}" ${v===k?"selected":""}>${esc(t)}</option>`).join("");
  }
  async function api(path,method="GET"){
    const res=await fetch("/api/miai/"+path,{method,cache:"no-store",signal:controller.signal,headers:{"X-Dojo-Sync":"1"}});
    if(!res.ok){
      if(res.status===404)throw Error("当前窗口仍连接旧服务。请重新启动桌面版喵之一手。");
      throw Error((await res.json()).detail||"本机请求失败，请重新载入。");
    }
    return res.json();
  }
  function message(text){
    const box=qs(".mi-status");
    if(box)box.textContent=text;
  }
  function monitor(data){
    job=data;
    clearTimeout(timer);
    const b=qs("[data-mi=refresh]");
    if(!b)return;
    b.textContent=job.running?"暂停补算":"补算新谱";
    const info=[job.message,job.done!=null?`已补 ${job.done} 场 · 复用 ${job.reused} 场`:"",job.issues?.length?`${job.issues.length} 场待核对 · ${job.issues[0]}`:""].filter(Boolean);
    message(info.join("　")||"雀魂同步后自动补算 · 只使用本机原谱");
    if(job.running)timer=setTimeout(async()=>{
      const now=controller;
      try{
        const state=await api("status");
        if(now!==controller)return;
        if(state.running)monitor(state);else await load();
      }catch(e){if(!now.signal.aborted)message(e.message);}
    },3500);
  }
  async function load(target,back){
    clearTimeout(timer);
    controller?.abort();
    const now=controller=new AbortController();
    const box=dialog();
    box.innerHTML=`<header class="mi-head"><div><small>本机玩家　·　玉之间半庄</small><h2 id="miaiTitle">逐巡复盘</h2></div>
      <div>${btn("reload","重新载入")}${btn("refresh","补算新谱",false,true)}<button type="button" data-mi="close" aria-label="关闭逐巡复盘">×</button></div></header>
      <div class="mi-status" role="status">正在核对本机原谱、座位和模型版本…</div>
      <div class="mi-body"><div class="mi-loading">正在读取逐巡建议</div></div>`;
    try{
      const data=await api("library"+(pinned?"?ref="+encodeURIComponent(pinned)+"&single=true":""));
      if(controller!==now)return;
      games=data.games;
      choices=Array.isArray(data.choices)?data.choices:null;
      rows=[];
      loadSaved();
      for(const g of games){
        if(!g.data)continue;
        for(const r of g.data.turns){
          r.g=g;r.key=mkKey(g,r);r.last=saved[r.key]?.ok;
          rows.push(r);
        }
      }
      if(target?.[1]){
        const hit=rows.filter(r=>r.g.ref===target[1]&&r.hand===+target[2]&&r.event===+target[3]);
        if(hit.length===1){
          focus=hit[0].key;game=hit[0].g.ref;topic="all";filter="all";
        }
      }
      if(game&&!games.some(g=>g.ref===game))game="";
      if(choices&&games.length===1)game=games[0].ref;
      if(back){
        topic=back.topic;game=back.game;filter=back.filter;
        if(back.expanded)expanded.add(back.key);
      }
      draw();
      if(back){
        const idx=shown.findIndex(r=>r.key===back.key);
        if(idx>=0){
          page=Math.floor(idx/pageSize);
          drawPage();
          const row=qs('article[data-pos="'+idx+'"]');
          const body=qs(".mi-body");
          body.scrollTop+=row.getBoundingClientRect().top-body.getBoundingClientRect().top-back.offset;
          row.querySelector('[data-mi="retry"]')?.focus({preventScroll:true});
        }else message("本机牌谱已更新，原巡已不在当前筛选中。");
      }
      qs("[data-mi=refresh]").disabled=false;
      monitor(data.job);
      if(choices&&games.length===1&&!games[0].data)
        message(games[0].issue||"本场暂时无法核对，请补算后重试。");
      else if(target?.[1]&&!focus)message("没有找到这一巡。请核对本机原谱与补算状态。");
    }catch(e){
      if(!now.signal.aborted){
        qs(".mi-body").innerHTML=`<p role="alert">${esc(e.message)}</p>`;
        message("无法读取本机数据，原有记录不受影响。");
      }
    }
  }
  function open(link=false,ref="",mode="low",back=null){
    const box=dialog();
    if(!box.dataset.ready){
      box.dataset.ready=1;
      box.addEventListener("click",click);
      box.addEventListener("change",e=>{
        if(e.target.id==="miGame"){
          game=e.target.value;
          if(choices){
            pinned=game;
            resetPage();
            load();
            return;
          }
        }
        else if(e.target.id==="miFilter")filter=e.target.value;
        else return;
        resetPage();draw();
        qs("#"+e.target.id)?.focus({preventScroll:true});
      });
      box.addEventListener("close",()=>{
        controller?.abort();clearTimeout(timer);opened.clear();expanded.clear();
        if(hasTarget()){
          history.replaceState(history.state,"",location.pathname+location.search);
          if(typeof refreshPaipuLibrary==="function")void refreshPaipuLibrary();
        }
        choices=null;games=[];rows=[];shown=[];box.innerHTML="";
      });
    }
    const target=link&&location.hash.match(pattern);
    pinned=target?.[1]||ref;
    topic="all";filter=mode;game=ref;
    resetPage();
    if(!box.open)box.showModal();
    return load(target,back);
  }
  function resetPage(){page=0;focus="";}
  function card(label,value,caption){
    return `<div><small>${label}</small><b>${value}</b><span>${caption}</span></div>`;
  }
  function fact(pool){
    if(!pool.length)return "当前范围没有可核实的决策。";
    const n=pred=>pool.filter(pred).length;
    if(["first","call","riichi"].includes(topic)){
      const ri=topic==="riichi", take=o=>ri?o[3]==="reach":o[3]!=="none";
      const times=fn=>n(r=>take(fn(r)));
      const yes=ri?"立直":"鸣牌";
      return `${yes}机会 ${count(pool.length)} 次 · 实战${yes} ${times(a)} 次 · 建议${yes} ${times(m)} 次。建议${yes}而未选 ${n(r=>take(m(r))&&!take(a(r)))} 次，反向 ${n(r=>take(a(r))&&!take(m(r)))} 次。`;
    }
    if(topic==="pressure"){
      return `面对立直 ${n(r=>r.threats)} 次 · 实战切全现物 ${n(r=>r.threats&&a(r)[4])} 次 · 首选全现物 ${n(r=>r.threats&&m(r)[4])} 次。非现物仍可能安全。`;
    }
    if(topic==="avoid")return `南四及西入，三四位差不超过 8,000 点。守三 ${n(r=>r.rank===3)} 次 · 追三 ${n(r=>r.rank===4)} 次。与其他主题有交叉。`;
    return "选定牌局和评价后，点「何切」独立作答，或点「讲解」直接对照实战与首选。";
  }
  function gameOptions(){
    return (choices||games).map(g=>{
      const missing=choices?!g.present:!g.data;
      const issue=choices?"缺少原谱":g.issue;
      return `<option value="${esc(g.ref)}" ${game===g.ref?"selected":""} ${missing?"disabled":""}>${esc(g.at)}${missing?" · "+esc(issue):""}</option>`;
    }).join("");
  }
  function summarize(pool){
    const strict=pool.filter(r=>grade(r)!=="pending");
    const counts=Object.fromEntries(Object.keys(filters).map(k=>[k,k==="all"?pool.length:strict.filter(r=>accepts(r,k)).length]));
    return {strict,counts};
  }
  function draw(){
    const selected=rows.filter(r=>!game||r.g.ref===game);
    const pool=selected.filter(r=>inTopic(r,topic)),{strict,counts}=summarize(pool);
    const ready=games.filter(g=>g.data);
    // Keep explicit grade selections, even for empty topics and games.
    shown=pool.filter(r=>accepts(r,filter));
    if(focus)page=Math.max(0,Math.floor(shown.findIndex(r=>r.key===focus)/pageSize));
    const date=ready.length?ready.at(-1).at.slice(0,10)+" 至 "+ready[0].at.slice(0,10):"请先同步玉南原谱";
    qs(".mi-body").innerHTML=`<div class="mi-cards">
      ${game&&selected.length?card("当前牌谱","1 <i>场</i>",esc(selected[0].g.at)):card("最近玉南",ready.length+" <i>/ "+games.length+" 场</i>",date)}
      ${card("已核对",count(strict.length)+" <i>手</i>",`另有 ${pool.length-strict.length} 手时点待核`)}
      ${card("首选命中率",rate(counts.hit,strict.length),`近似首选 ${count(counts.near)} 手`)}
      ${card("明显分歧率",rate(counts.low,strict.length),`可改进率 ${rate(counts.mid,strict.length)}`)}
      </div>
      <nav aria-label="选择专项">${Object.entries(topics).map(([k,n])=>`<button type="button" data-mi="topic" data-kind="${k}" aria-pressed="${topic===k}">${n}<small>${count(selected.filter(r=>inTopic(r,k)&&grade(r)!=="pending").length)}</small></button>`).join("")}</nav>
      <p class="mi-fact">${fact(strict)}</p>
      <div class="mi-controls">
      <div class="mi-grade-tabs" role="group" aria-label="操作评价">${["low","mid"].map(k=>`<button type="button" data-mi="grade" data-grade="${k}" aria-pressed="${filter===k}">${filters[k]} <b>${count(counts[k])}</b></button>`).join("")}</div>
      <label class="mi-more"><select id="miFilter" aria-label="其他操作评价">${["low","mid"].includes(filter)?`<option value="${filter}" selected disabled>其他评价</option>`:""}${opts(Object.fromEntries(["all","near","hit"].map(k=>[k,filters[k]+" · "+count(counts[k])])),filter)}</select></label>
      <label>牌局<select id="miGame"><option value="">全部场次 · 最新在前</option>${gameOptions()}</select></label>
      ${btn("reset","清除筛选")}
      ${btn("batch","批量精算",true,!shown.some(r=>accepts(r,"low")))}${btn("queue","精算队列")}
      </div>
      <div class="mi-mix" role="status">${filter==="low"?"明显分歧 · 非首选动作，模型权重低于 1%。权重反映选牌偏好，与放铳率、和牌率无关。":filter==="mid"?"可改进 · 非首选动作权重至少 1%，训练差达到 0.40。单独练习，不计入明显分歧复习。":"按原局时间排序，待核动作不参与评分。"}${topic==="all"?"":"点「何切」独立作答，点「讲解」对照实战与首选。"}</div>
      <section class="mi-list"></section>
      <details class="mi-notes"><summary>判定口径与数据说明</summary>
      <p>复盘以避四为目标。首选沿用 Mikiri 的第一候选，策略权重合并同色同牌的手切与摸切，保留赤五、鸣牌用牌及立直宣言差异。权重表示模型对动作的偏好，不代表和牌率。</p>
      <p>实战动作与首选不同且权重低于 1% 时计为明显分歧。其他非首选动作的训练差达到 0.40 计为可改进，低于 0.40 计为近似首选。采用原始数值判定，显示值可能四舍五入。训练差不等于失点。</p>
      <p>第一声指自己尚未开门时每次可鸣机会。受压指对手已立直或至少两副露时的普通舍牌。杠后出牌时公开的新指示牌计入他家的响应。时点不明的记录仅展示，不参与评分。</p>
      <p>Miai Mahjong by nanomena · riichi.miai.moe · 仅分析本机已结束的牌谱。</p></details>`;
    drawPage();
    if(focus)qs(".mi-focus")?.scrollIntoView({block:"nearest"});
  }
  function title(r){
    const h=r.g.data.hands[r.hand-1];
    return `${esc(h.label.split("局")[0])}局${h.ben?" · "+h.ben+" 本场":""} · ${r.turn} 巡`;
  }
  function describe(r){
    const t=r.topic;
    if(r.delayed)return "杠后宝牌指示牌出现的时点可能不同，本巡只展示，排除在严格统计和计分之外。";
    let note="";
    if(r.avoid)note=`${r.rank===3?"守三，领先四位":"追三，落后三位"} ${count(r.margin)} 点。先比较直击、被自摸和流局听牌对顺位的影响。`;
    if(t==="call")note+=r.open?"已开门，检查再鸣能否提速，以及下一张安全牌在哪里。":"第一声先想好鸣后切什么，再数向听、役种和退路。";
    if(t==="riichi")note+=m(r)[3]!==a(r)[3]?"实战和首选在是否立直上不同。比较可见枚数、默听是否有役，以及支付立直棒后的顺位。":"先判断是否立直，再比较切牌后的待牌质量和宣言牌安全度。";
    if(t==="pressure"){
      if(r.threats)note+=`面对 ${r.threats} 家立直，实战选择${a(r)[4]?"全现物":"非全现物"}，首选${m(r)[4]?"全现物":"非全现物"}。结合向听退步与后续安牌判断。`;
      else note+="对手已有两副露或以上。先看可见役种与打点，再评估推进一巡的代价。";
    }
    if(!note&&t==="discard")note="比较各路线的向听、有效进张和最终两面率，再评估宝牌与安牌的取舍。";
    if(!r.reaction_dora)return note;
    const indicator=decisionReview.tileName(r.reaction_dora);
    return `杠宝牌已核对。对手杠后出牌时翻开了指示牌「${indicator}」，本巡判断已计入这张牌。` + note;
  }
  function detail(r,chosen=""){
    const important=new Set([r.actual,0,r.best,r.options.findIndex(o=>o[0]===chosen)]);
    const line=([label,pr,q,type,safe,after],i)=>{
      const labels=[i===r.best?"首选":"",i===r.actual?"实战":"",label===chosen?"本次":""].filter(Boolean);
      return `<tr><td>${esc(label)}<small>${labels.join(" · ")}</small></td><td>${prob(pr)}</td><td>${gap(q)}</td>
        <td>${after==null?"—":after===0?"听牌":after+" 向听"}${safe==null?"":safe?" · 现物":" · 非全现物"}</td></tr>`;
    };
    const table=all=>`<table><thead><tr><th>动作</th><th>权重</th><th>训练差</th><th>切后</th></tr></thead>
      <tbody>${r.options.map((o,i)=>all||important.has(i)?line(o,i):"").join("")}</tbody></table>`;
    return `<div class="mi-detail"><p>${esc(describe(r))}</p>${table(false)}${accepts(r,"low")?'<p class="lab-cache"></p>'+btn("single","精算本巡"):""}
      ${r.options.length>[...important].filter(i=>i>=0).length?`<details><summary>全部 ${r.options.length} 个候选</summary>${table(true)}</details>`:""}</div>`;
  }
  function drawPage(){
    const pages=Math.max(1,Math.ceil(shown.length/pageSize));
    page=Math.min(page,pages-1);
    const begin=page*pageSize;
    const bar=`<div class="mi-pages"><b>${count(shown.length)} 手</b>${btn("prev","上一页",false,!page)}<span>${page+1} / ${pages}</span>${btn("next","下一页",false,page+1>=pages)}</div>`;
    qs(".mi-list").innerHTML=bar+(shown.length?shown.slice(begin,begin+pageSize).map((r,i)=>{
      const see=expanded.has(r.key)||focus===r.key;
      if(see)opened.add(r.key);
      const subtitle=names[r.topic]+(r.avoid?" · 避四":"")+(r.open?" · 已开门":"");
      const group=grade(r),retry=group==="low"||group==="mid";
      return `<article data-pos="${i+begin}" data-grade="${group}" class="${focus===r.key?"mi-focus":""}">
        <div class="mi-row"><div><small>${r.g.at}</small><b>${title(r)}</b></div>
         <div><small>${subtitle}</small>${r.rank} 位 · ${r.threats?"他家立直":r.open?r.open+" 副露":"门清"}</div>
         <div class="mi-last"><span class="mi-grade-label">${category(r)}</span>${retry?`<small>训练差 ${gap(a(r)[2])}</small>`:""}</div>
         <div>${retry?btn("retry",group==="low"?"错题何切":"何切",true):!r.delayed&&typeof ReviewLens!=="undefined"?btn("blind","先试切",true):""}${!r.delayed&&typeof ReviewLens!=="undefined"?btn("lens","讲解"):""}${btn("peek",see?"收起":"候选")}${btn("play","重打本巡")}</div>
        </div>${see?detail(r):""}
      </article>`;
    }).join("")+(pages>1?bar:""):`<p class="mi-empty">${rows.length?"此筛选下暂无题目，可切换到「全部决策」。":"尚无逐巡记录。请先同步雀魂原谱，再点「补算新谱」。"}</p>`);
    for(const host of dialog().querySelectorAll(".lab-cache")){
      const row=host.closest("article");showCache(row,shown[Number(row.dataset.pos)]);
    }
  }
  function showCache(row,r){
    if(typeof StudyLab!=="undefined" && row && r)StudyLab.cached(r,row.querySelector(".lab-cache"));
  }
  function launch(r){
    if(!r)return;
    return SequenceReview.openEvent(r.g.id,r.g.seat,r.hand,r.event,r.g.stamp,r);
  }
  async function click(e){
    const b=e.target.closest("button[data-mi]");
    if(!b||b.disabled)return;
    const r=shown[Number(b.closest("article")?.dataset.pos)];
    switch(b.dataset.mi){
      case "grade":
        filter=b.dataset.grade;resetPage();draw();
        qs('[data-mi="grade"][aria-pressed="true"]')?.focus({preventScroll:true});
        return;
      case "blind":if(r&&!r.delayed)ReviewLens.fromSource({entry:r.g.id,digest:r.g.stamp,hand:r.hand,event:r.event},true);return;
      case "lens":if(r&&!r.delayed)ReviewLens.fromSource({entry:r.g.id,digest:r.g.stamp,hand:r.hand,event:r.event});return;
      case "batch":return StudyLab.pick(shown.filter(x=>accepts(x,"low")));
      case "queue":return StudyLab.open("queue");
      case "single":if(r&&accepts(r,"low"))StudyLab.pick([r]);return;
      case "close":return dialog().close();
      case "reload":return load();
      case "refresh":{
        b.disabled=true;
        try{monitor(await api(job.running?"pause":"refresh","POST"));}
        catch(err){message(err.message);}
        finally{b.disabled=false;}
        return;
      }
      case "topic":topic=b.dataset.kind;resetPage();draw();qs('[aria-pressed="true"]')?.focus({preventScroll:true});return;
      case "reset":{
        resetPage();topic="all";game="";filter="all";
        if(choices||pinned&&games.length===1){pinned="";return load();}
        return draw();
      }
      case "prev":case "next":page+=b.dataset.mi==="next"?1:-1;drawPage();qs(".mi-list").scrollIntoView({block:"start"});return;
      case "retry":{
        if(!r||!["low","mid"].includes(grade(r)))return;
        const row=b.closest("article");
        const back={key:r.key,game,topic,filter,pinned,hand:r.hand,event:r.event,actual:a(r)[0],best:m(r)[0],
          expanded:!!row.querySelector(".mi-detail"),
          offset:row.getBoundingClientRect().top-qs(".mi-body").getBoundingClientRect().top};
        b.disabled=true;
        try{
          await openSavedMajsoulEntry(r.g.id,grade(r)==="low"?"miai_mistakes":"miai_improve",r.g.seat,null,{back,button:b});
        }catch(err){message(err.message);}
        finally{b.disabled=false;}
        return;
      }
      case "play":return launch(r);
      case "peek":{
        if(!r)return;
        const parent=b.closest("article");
        if(parent.querySelector(".mi-detail")){
          expanded.delete(r.key);if(focus===r.key)focus="";
          parent.querySelector(".mi-detail").remove();b.textContent="候选";
        }else{
          expanded.add(r.key);opened.add(r.key);parent.insertAdjacentHTML("beforeend",detail(r));showCache(parent,r);b.textContent="收起";

        }
      }
    }
  }
  function resume(){ /* Keep the review page and its scroll position. */ }
  return {open,hasTarget,resume,inTopic,accepts,category,mkKey,summarize,prob,gap,rate};
})();
if(typeof module==="object"&&module.exports)module.exports=MiaiReview;
