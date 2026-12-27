/* All credentials stay in the native window. No application login fields on the web page. */
const AccountSync=(()=>{
  "use strict";
  const rooms={12:"玉南",9:"金南",16:"王座南"};
  const labels={ready:"已复盘",saved:"已取回",pending:"待复盘",conflict:"需核对",missing:"待取谱"};
  const stages={idle:"本机目录",check:"核对中",login:"登录与查新",download:"同步中",analyze:"逐巡复盘",
    paused:"已暂停",error:"同步中断",warning:"需核对",done:"已完成"};
  const esc=x=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const fmt=x=>Number(x).toLocaleString("zh-CN");
  let dialog,doc,job,epoch=0,timer,page=1,busy=false,view=0;
  const $=id=>dialog.querySelector("#as-"+id);
  const selection=()=>({room:+$("room").value,limit:+$("limit").value});
  const same=j=>j?.room===selection().room&&j.limit===selection().limit;
  const range=j=>rooms[j.room]+" · "+(j.limit?"近 "+j.limit+" 场":"全部可读");
  const perPage=40;

  async function request(path,payload){
    const init={cache:"no-store",headers:{"X-Dojo-Sync":"1"}};
    if(payload){
      init.method="POST";
      init.headers["Content-Type"]="application/json";
      init.body=JSON.stringify(payload);
    }
    const res=await fetch("/api/account-sync/"+path,init);
    if(res.status===404)throw Error("当前服务尚未升级。请重新双击桌面的「喵之一手」，在新版窗口打开雀魂同步。");
    const d=await res.json();
    if(!res.ok)throw Error(typeof d.detail==="string"?d.detail:"本机请求失败，请刷新后重试。");
    return d;
  }
  function mount(){
    if(dialog)return;
    dialog=document.createElement("dialog");
    dialog.id="syncDialog";
    dialog.setAttribute("aria-labelledby","as-title");
    dialog.innerHTML=`<header><div><small>本机玩家　 /　 国际中文服</small>
      <h2 id="as-title">雀魂牌谱同步</h2></div><button data-a="close" type="button">关闭</button></header>
      <div class="as-main">
        <section class="as-config" aria-label="同步选项">
          <div class="as-line">
            <select id="as-room" aria-label="房间">
              <option value="12">玉之间 · 四人南</option><option value="16">王座之间 · 四人南</option><option value="9">金之间 · 四人南</option>
            </select>
            <select id="as-limit" aria-label="范围">
              <option value="50">最近 50 场</option><option value="200" selected>最近 200 场</option>
              <option value="500">最近 500 场</option><option value="0">全部可读</option></select>
            <span class="as-fill"></span>
            <button id="as-local" data-a="local" type="button">继续本机复盘</button>
            <button id="as-server" data-a="server" class="as-primary" type="button">登录雀魂并同步</button>
            <button id="as-pause" data-a="pause" type="button" hidden>暂停任务</button>
          </div>
          <p id="as-help">登录后按开局时间查找历史对局，只取缺少的原谱，自动在本机逐巡复盘，玉南由 Miai C 逐巡评分。</p>
          <details id="as-options"><summary>登录说明与按本机清单补谱</summary>
            <p>先结束对局。在独立窗口输入网页版绑定邮箱和雀魂密码，可勾选「记住登录」。本人账号核验成功后，邮箱和可登录的凭据保存在本机 Windows 凭据管理器中。请仅在个人电脑上启用。</p>
            <p>下次确认已结束对局即可同步。可在登录窗口点「忘记登录」，改密后可取消使用已保存的登录，重新输入并勾选记住。取谱时请勿重登或开局。仅核对本机玩家本人账号，遇到拒绝或限流会停止。</p>
            <p>若雀魂未返回历史清单，可用已知对局编号补缺。这一步同样需要登录，不会查询新场次。两次取谱至少间隔 5 秒。选择「全部可读」可能需要较长时间，服务器能提供的历史范围有限。</p>
            <button id="as-saved" data-a="saved" type="button">按本机清单补谱</button>
          </details>
        </section>
        <div id="as-summary"></div>
        <section id="as-task" aria-live="polite" role="status"></section>
        <div id="as-error" role="alert" hidden></div>
        <div class="as-line as-tools">
          <strong>对局记录</strong>
          <select id="as-filter" aria-label="复盘状态"><option value="all">全部状态</option>
            <option value="ready">已复盘</option><option value="missing">待取谱</option><option value="pending">待本机复盘</option><option value="conflict">需核对</option></select>
          <span id="as-count"></span><span class="as-fill"></span>
          <button type="button" data-a="files" id="as-files" aria-haspopup="dialog">玉南导入与导出</button>
          <button data-a="refresh" id="as-refresh" type="button">刷新本机</button>
        </div>
        <div id="as-list" tabindex="0" aria-label="同步对局，按开局时间倒序"></div>
        <div class="as-line as-nav" id="as-nav"></div>
      </div>
      <footer>仅同步选定房间的段位场，时间为东八区。原 200 场训练样本和答题进度单独保留。</footer>`;
    document.body.append(dialog);
    // Keep a single range definition and the dialog as the source of truth.
    for(const key of ["room","limit"]){
      const field=$(key).cloneNode(true);
      field.id="plSync-"+key;
      if(key==="room")for(const option of field.options)option.textContent=rooms[option.value];
      field.onchange=()=>{$(key).value=field.value;controls();};
      document.getElementById("plSyncRange").append(field);
    }
    dialog.addEventListener("close",()=>{
      if(dialog.open)return;
      // Closing the panel must not unlock or resubmit an in-flight start.
      view++;
      if(location.hash==="#sync")history.replaceState(null,"",location.pathname+location.search);
    });
    dialog.addEventListener("change",ev=>{
      if(ev.target===$("filter")){page=1;list();return;}
      if(ev.target===$("room")||ev.target===$("limit")){
        page=1;$("filter").value="all";refresh();
      }
    });
    dialog.addEventListener("click",ev=>{
      const b=ev.target.closest("button[data-a]");
      if(!b||b.disabled)return;
      action(b).catch(error);
    });
  }
  function error(err){
    $("error").textContent=err?.message||"本机服务未响应，请刷新后重试。";
    $("error").hidden=false;
  }
  function controls(){
    const running=!!job?.running, locked=busy||running;
    $("room").disabled=$("limit").disabled=locked;
    $("refresh").disabled=busy;
    $("files").disabled=locked;
    $("server").hidden=running;
    $("pause").hidden=!running;
    $("pause").disabled=busy||!!job?.stopping;
    $("pause").textContent=job?.stopping?"正在暂停…":"暂停任务";
    $("server").disabled=locked||!doc?.available;
    const rows=doc?.rows||[], todo=rows.filter(r=>["saved","pending"].includes(r.status)).length;
    const missing=rows.filter(r=>r.status==="missing").length;
    $("saved").disabled=locked||!doc?.available||!missing;
    $("saved").textContent="按本机清单补谱"+(missing?" · "+fmt(missing)+" 场":"");
    $("local").disabled=locked||!todo;
    $("local").textContent="继续本机复盘"+(todo?" · "+fmt(todo):"");
    $("help").textContent=doc&&!doc.available?"未安装本机登录组件，仍可使用本机逐巡复盘。":
      "仅补缺谱，自动逐巡复盘。可在独立窗口记住登录。请先结束对局，非官方登录可能挤下其他客户端，并有账号受限风险。";
    const badge=document.getElementById("syncOpen");
    if(badge)badge.textContent=running?"同步中…":"雀魂同步";
    for(const key of ["room","limit"]){
      const field=document.getElementById("plSync-"+key);
      field.value=$(key).value;
      field.disabled=locked;
    }
    const button=document.getElementById("plSyncStart");
    button.disabled=busy;
    // Login is per job. A saved login or a previous sync is not a live session.
    button.textContent=job?.connected?"同步牌谱":running?"查看进度":"登录雀魂";
    document.getElementById("plSyncStatus").textContent=running?
      (job.stopping?"正在暂停…":job.connected?"已连接 · 取谱 "+job.received+" / "+job.target:
        job.stage==="analyze"?"本机复盘 "+job.done+" / "+job.planned:stages[job.stage]+"…"):
      job?.stage==="error"&&same(job)?job.message:
      "请先结束对局，再在独立窗口确认同步。";
  }
  function summary(){
    const rows=doc.rows, ready=rows.filter(r=>r.status==="ready");
    const count=status=>rows.filter(r=>r.status===status).length;
    const sum=k=>ready.reduce((n,r)=>n+r[k],0);
    const cell=(value,title)=>`<div><span>${title}</span><b>${value}</b></div>`;
    $("summary").innerHTML=`<div class="as-metrics">
      ${cell(fmt(ready.length)+' <small>/ '+fmt(rows.length)+'</small>',"已复盘 / 本机清单")}
      ${cell(fmt(count("missing")),"待取原谱")}
      ${cell(fmt(count("pending")+count("saved")),"待本机复盘")}
      ${cell(fmt(sum("turns")),"逐巡选择")}
      ${cell(fmt(sum("bad")),"明显分歧")}</div>
      <div class="as-caption">${doc.checked?"上次读取雀魂清单 "+esc(doc.checked):"仅显示本机已有清单，尚未联网查新"}${rows.length?"　·　最新开局 "+esc(rows[0].at.slice(0,16)):""}${count("conflict")?"　·　需核对 "+count("conflict")+" 场":""}</div>`;
  }
  function progress(){
    controls();
    const j=job;
    if(!j||j.stage==="idle"||(!j.running&&!same(j)&&!j.restored)){$("task").hidden=true;return;}
    $("task").hidden=false;
    $("task").dataset.stage=j.stage;
    const stats=`已核对 ${j.checked}　跳过 ${j.skipped}　取谱 ${j.received} / ${j.target}　复盘 ${j.done} / ${j.planned}`;
    $("task").innerHTML=`<div class="as-line"><b>${j.stopping?"正在暂停":stages[j.stage]} · ${range(j)}</b>
      <span>${esc(j.stopping?"正在保留当前进度并断开连接…":j.message)}</span></div>
      ${j.restored&&!same(j)?'<button type="button" data-a="restore">查看上次范围</button>':""}
      ${j.running||j.checked?`<div class="as-detail">${stats}${j.current?"　·　Miai C 正在复盘 "+esc(j.current):""}</div>`:""}
      ${j.running?`<progress aria-label="逐巡复盘进度" max="${j.planned||1}" ${j.planned?'value="'+j.done+'"':""}></progress>`:""}
      ${j.issues?.length?`<details><summary>需要核对的场次</summary>${j.issues.map(t=>"<p>"+esc(t)+"</p>").join("")}</details>`:""}`;
  }
  function list(y=0){
    if(!doc)return;
    const state=$("filter").value;
    const rows=doc.rows.filter(r=>state==="all"||state===r.status||state==="pending"&&r.status==="saved");
    const pages=Math.max(1,Math.ceil(rows.length/perPage));
    page=Math.min(pages,Math.max(1,page));
    $("count").textContent=fmt(rows.length)+" 场";
    $("list").innerHTML=rows.slice((page-1)*perPage,page*perPage).map(r=>{
      const ready=r.status==="ready";
      return `<article class="as-game" data-state="${r.status}">
        <div><b>${esc(r.at.slice(0,16))}</b><small>${rooms[doc.room]}　起家${"东南西北"[r.seat]}</small></div>
        <div><b>${r.rank} 位</b><small>${fmt(r.score)} 点</small></div>
        <div><b>${ready?fmt(r.turns)+" 次有效选择 · 待核 "+fmt(r.pending_count??0):labels[r.status]}</b><small>${ready?r.hands+" 局 · "+(r.primary?"Miai C ":"Miai C ")+r.bad+" 次明显分歧":r.status==="missing"?"只有清单":r.status==="conflict"?"已保留原记录":"可离线继续"}</small></div>
        <div>${ready?`<button type="button" data-a="turns" data-index="${r.index}" aria-label="${esc(r.at)} 逐巡">逐巡 <span aria-hidden="true">›</span></button>`:""}</div>
      </article>`;
    }).join("")||`<div class="as-empty">${doc.rows.length?"没有符合这个状态的对局。":"本机暂无该房间的清单。登录同步后会显示可读取的对局。"}</div>`;
    $("list").scrollTop=y;
    $("nav").hidden=pages<=1;
    $("nav").innerHTML=pages<=1?"":`<button type="button" data-a="prev" ${page===1?"disabled":""}>上一页</button>
      <span>${page} / ${pages}</span><button type="button" data-a="next" ${page===pages?"disabled":""}>下一页</button>`;
  }
  function updateJob(next,started=false){
    const finished=(started||job?.running)&&!next.running;
    job=next;
    if(finished&&(next.done||next.received||next.stage==="done"))void refreshPaipuLibrary();
  }
  function poll(retrying=false){
    clearTimeout(timer);
    const token=epoch;
    timer=setTimeout(async()=>{
      try{
        const j=await request("status");
        if(token!==epoch)return;
        if(retrying)$("error").hidden=true;
        updateJob(j);
        progress();
        if(j.running){poll();return;}
        if(dialog.open)await refresh(true);
      }catch(err){
        if(token!==epoch)return;
        error(err);
        if(job?.running)poll(true);
      }
    },1250);
  }
  async function refresh(keep=false){
    const token=++epoch;
    clearTimeout(timer);
    busy=true;$("error").hidden=true;
    const y=keep?$("list").scrollTop:0;
    if(!keep){doc=null;$("summary").innerHTML="";$("list").textContent="正在核对本机原谱与逐巡记录…";$("nav").hidden=true;$("count").textContent="";}
    controls();
    try{
      const {room,limit}=selection();
      const data=await request("catalog?room="+room+"&limit="+limit);
      if(token!==epoch)return;
      doc=data;updateJob(data.job);
      if(job.running&&!same(job)){
        $("room").value=job.room;$("limit").value=job.limit;
        page=1;await refresh();return;
      }
      summary();progress();list(y);
      if(job.running)poll();
      else return doc.available;
    }catch(err){
      if(token!==epoch)return;
      error(err);
      if(!doc)$("list").textContent="无法读取本机目录。";
      if(job?.running)poll();
    }finally{if(token===epoch){busy=false;controls();}}
  }
  async function action(b){
    const a=b.dataset.a;
    if(a==="close"){dialog.close();return;}
    if(a==="refresh")return refresh(true);
    if(a==="files"){
      if(job?.running||busy)return;
      await ReplayIntake.open();
      document.getElementById("intakeDialog")?.addEventListener("close",()=>{
        if(dialog.open&&!busy)refresh(true);
      },{once:true});
      return;
    }
    if(a==="restore"){
      $("room").value=job.room;$("limit").value=job.limit;page=1;$("filter").value="all";
      return refresh();
    }
    if(a==="next"||a==="prev"){page+=a==="next"?1:-1;list();return;}
    if(a==="turns"){
      const r=doc?.rows.find(v=>v.index===Number(b.dataset.index));
      if(r)return ReplayIntake.fromSync(r,doc,rooms[doc.room]);
      return;
    }
    if(busy||(job?.running&&a!=="pause"))return;
    const token=++epoch;
    busy=true;controls();clearTimeout(timer);$("error").hidden=true;
    try{
      const next=a==="pause"?await request("pause",{}):await request("start",{...selection(),source:a});
      if(token!==epoch)return;
      updateJob(next,a!=="pause");
      $("options").open=false;
      progress();
      if(!next.running)return refresh(true);
      poll();
    }catch(err){
      if(token===epoch){error(err);if(job?.running)poll();}
    }finally{if(token===epoch){busy=false;controls();}}
  }
  function library(){
    if(document.documentElement.dataset.phone)return;
    if(dialog)return;
    mount();
    const token=epoch;
    // Reattach to an existing sync after a reload. Never start one on render.
    request("status").then(j=>{
      if(token!==epoch||(!j.running&&!j.connected))return;
      job=j;
      if(!j.running){controls();return;}
      $("room").value=j.room;$("limit").value=j.limit;
      progress();poll();
    }).catch(()=>{}); // The explicit open always checks the local catalog again.
  }
  async function show(quick){
    if(document.documentElement.dataset.phone)return showToast("请在电脑的「牌谱复盘 → 雀魂」登录同步。");
    mount();
    if(dialog.open)return;
    const current=++view, start=quick&&!job?.running;
    dialog.showModal();
    dialog.querySelector(".as-main").scrollTop=0;
    if(busy)return;
    page=1;$("filter").value="all";
    const ready=await refresh();
    if(start&&ready&&dialog.open&&current===view)return action($("server"));
  }
  return {open:()=>show(false),library,quick:()=>show(true)};
})();
