// The server owns one explicit batch, even if the browser is refreshed.
const ReplayTools=(()=>{
  const endpoint="/api/paipu/rescore_batch";
  let job=null,timer=null,seq=0,pending=false,message="";
  const el=id=>document.getElementById(id);
  const busy=e=>!!(job?.active&&e.batch_eligible);
  const candidates=()=>paipuLibEntries.filter(e=>e.batch_eligible&&replaySection(e)==="majsoul");
  function render(){
    const host=el("plBatch");
    if(!host)return;
    host.hidden=paipuLibFilter!=="majsoul"||paipuCleanMode;
    if(host.hidden)return;
    const rows=candidates(), results=job?.results||[], errors=results.filter(r=>r.error);
    const active=job?.active;
    const status=active?(job.stopping?"本场完成后停止":"正在评分"):job?.total>results.length?"已停止":"已完成";
    const old=host.querySelector("details")?.open;
    const byId=new Map(paipuLibEntries.map(e=>[e.id,e]));
    const retryable=errors.some(r=>byId.get(r.id)?.batch_eligible);
    const count=Math.min(5000,rows.length);
    let details="";
    if(job?.total){
      const lines=results.map(r=>{
        const e=byId.get(r.id);
        const date=e?libraryClock(libraryStart(e))||e.time_str||"时间未知":"已移出列表";
        return `<li>${paipuHtml(date)} · ${r.error?paipuHtml(r.error):"已更新"}</li>`;
      });
      details=`<details ${old?"open":""}><summary>${status} · ${results.length}/${job.total} · 成功 ${results.length-errors.length} · 失败 ${errors.length}</summary>
        <ol>${lines.join("")}</ol></details>`;
    }
    const off=pending||paipuRescoring.size?"disabled":"";
    host.innerHTML=`<div class="pl-batch-line">${active
      ? `<progress value="${results.length}" max="${job.total}"></progress><button id="plStop" ${pending||job.stopping?"disabled":""}>停止后续</button>`
      : `<button id="plRun" ${!count?"disabled":off}>批量重新评分 · ${count} 场</button>${retryable?`<button id="plRetry" ${off}>重试失败项</button>`:""}
        <small>仅旧雀魂谱 · 需选座的请单场重评</small>`}</div>
      ${details}<span role="status">${paipuHtml(message)}</span>`;
    host.onclick=event=>{
      switch(event.target.id){
        case "plRun":return start(false);
        case "plRetry":return start(true);
        case "plStop":return request("/stop",{job:job.job});
      }
    };
  }
  async function request(path="",body){
    if(pending)return;
    clearTimeout(timer);
    const token=++seq;
    pending=!!body;
    if(pending)render();
    let refresh=false;
    try{
      const response=await fetch(endpoint+path,body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{cache:"no-store"});
      const out=await response.json();
      if(token!==seq)return;
      if(!response.ok)throw Error(typeof out.detail==="string"?out.detail:"无法读取任务状态");
      refresh=!!out.job && !out.active && (job?.active || job?.job!==out.job);
      const changed=!!job?.active!==out.active;
      job=out;
      message="";
      if(changed)renderPaipuLibrary();
    }catch(error){
      if(token!==seq)return;
      message=error.message+"，请刷新确认任务进度。";
      if(body)void refreshPaipuLibrary();
    }finally{
      if(token===seq){
        pending=false;
        render();
        if(job?.active||body&&message)timer=setTimeout(()=>request(),1000);
        if(refresh)void refreshPaipuLibrary();
      }
    }
  }
  function start(retry){
    if(paipuLibFilter!=="majsoul"||paipuCleanMode||job?.active||pending||paipuRescoring.size)return;
    const errors=new Set(job?.results.filter(r=>r.error).map(r=>r.id));
    const ids=candidates().filter(e=>!retry||errors.has(e.id)).slice(0,5000).map(e=>e.id);
    if(!ids.length)return;
    if(!confirm(`${retry?"重试失败的":"跨页重新评分"} ${ids.length} 场旧雀魂牌谱？\n逐场更新四家评分和错题，保留原谱与历史评分。可停止后续场次。此操作不启动后台精算。`))return;
    return request("",{ids,confirmed:true});
  }
  async function snapshots(){
    const dlg=document.createElement("dialog");
    dlg.className="pl-snapshots";
    dlg.innerHTML='<button class="pl-mini-btn" data-close>关闭</button><h3>何切存局</h3><div>读取中…</div>';
    dlg.onclose=()=>dlg.remove();
    dlg.querySelector("[data-close]").onclick=()=>dlg.close();
    const list=dlg.querySelector("div");
    document.body.append(dlg);
    dlg.showModal();
    try{
      const res=await fetch("/api/paipu/list?category=puzzle");
      if(!res.ok)throw Error("暂时无法读取何切存局");
      const rows=(await res.json()).entries.filter(e=>e.category==="puzzle");
      list.innerHTML=rows.map((e,i)=>`<p>${paipuHtml(e.time_str)} · ${paipuHtml(e.title)} <button data-i="${i}" class="pl-mini-btn gold">重做</button>
        <button data-i="${i}" data-play="1" class="pl-mini-btn">接管</button>
        <button data-i="${i}" data-remove="1" class="pl-mini-btn">移入回收站</button></p>`).join("")||"还没有何切存局。";
      list.onclick=ev=>{
        const b=ev.target.closest("button[data-i]");
        if(!b)return;
        dlg.close();
        const id=rows[Number(b.dataset.i)].id;
        if(b.dataset.remove)return ReplayFiles.remove(id);
        return openSavedDojoEntry(id,b.dataset.play?"play":"puzzle");
      };
      const trash=document.createElement("button");
      trash.className="pl-mini-btn";
      trash.textContent="何切回收站";
      trash.onclick=()=>{dlg.close();ReplayFiles.trash("puzzle");};
      dlg.append(trash);
    }catch(error){list.textContent=error.message;}
  }
  window.addEventListener("focus",()=>{if(!job?.active)void request();});
  window.addEventListener("DOMContentLoaded",()=>request());
  return {render,busy,snapshots};
})();
