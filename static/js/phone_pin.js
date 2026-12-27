// Both settings entries use the same dialog. Credentials live only for this interaction.
(()=>{
  "use strict";
  const $=id=>document.getElementById(id);
  const mobile=document.documentElement.dataset.phone==="true";
  const modal=$("fixedDialog"),form=$("fixedForm"),field=$("fixedInput");
  const submit=$("fixedNext"),msg=$("fixedMessage"),status=$("fixedStatus");
  const clear=pinPad(field,$("fixedPad"),$("fixedCount"));
  const api=mobile?"/phone/":"/api/phone/";
  let step="",values={},busy=false,reset=false,configured=false,turn=0;
  const ready=!!document.querySelector('meta[name="miao-fixed-pin"]');
  async function request(op,data={}){
    let r;
    try{
      r=await fetch(api+op,{method:"POST",headers:{"X-Miao-Phone":"1","Content-Type":"application/json"},
        body:JSON.stringify(data),cache:"no-store",redirect:"error",credentials:"same-origin"});
    }catch{throw Error("连接中断，请重新打开设置，确认固定码状态。");}
    if(r.status===401)throw Error("授权已失效，请重新配对。");
    if(r.status===404)throw Error("请先存局，再在电脑重启新版服务。");
    const result=await r.json().catch(()=>null);
    if(!r.ok||typeof result?.configured!=="boolean")throw Error(result?.detail||"请重新打开面板，检查电脑服务。");
    return result;
  }
  function forget(){
    values={};clear();
  }
  function lock(value){
    busy=value;
    field.disabled=submit.disabled=$("fixedReset").disabled=$("fixedOff").disabled=value;
  }
  function show(next){
    clear();step=next;
    const repeat=step==="confirm";
    $("fixedLabel").textContent=repeat?"再次输入新码":step==="old"?"输入原固定码":"设置新固定码";
    field.setAttribute("aria-label",$("fixedLabel").textContent);
    submit.textContent=repeat?(reset?"确认重置":"确认保存"):"下一步";
    $("fixedReset").hidden=mobile||step!=="old";
    $("fixedOff").hidden=mobile||step!=="old";
    form.hidden=false;
    field.enterKeyHint=repeat?"done":"next";
    if(!mobile)field.focus({preventScroll:true});
  }
  function first(){
    forget();show(configured&&!reset?"old":"pin");
  }
  function state(text,on){
    status.textContent=text;
    status.dataset.on=String(on);
    $("fixedSummary").textContent=text;
  }
  function finish(text){
    forget();form.hidden=true;
    $("fixedReset").hidden=$("fixedOff").hidden=true;
    msg.textContent=text;
    $("fixedClose").focus({preventScroll:true});
  }
  async function open(){
    if(modal.open||busy)return;
    const n=++turn;
    forget();reset=false;form.hidden=true;
    $("fixedReset").hidden=$("fixedOff").hidden=true;
    msg.textContent="";status.textContent="检查中";
    modal.showModal();modal.scrollTop=0;
    if(!ready){state("待重启",false);return finish("电脑仍在运行旧版。请先存局，重启新版电脑服务后重新配对。");}
    try{
      const info=await request("pin-status");
      if(n!==turn||!modal.open)return;
      configured=info.configured;
      state(info.damaged?"需重置":configured?"已设置":"未设置",configured);
      if(info.damaged){
        finish("固定码记录无法读取，请在电脑重置或关闭。");
        if(!mobile)$("fixedReset").hidden=$("fixedOff").hidden=false;
      }else if(!info.canSet){
        finish("请用电脑新生成的一次性码重新配对后再设置。");
      }else first();
    }catch(e){if(n===turn){state("不可用",false);finish(e.message);}}
  }
  $("fixedReset").onclick=()=>{
    if(mobile||busy)return;
    reset=true;msg.textContent="忘码重置无需原码，请输入新的专用码。";first();
  };
  $("fixedOff").onclick=async()=>{
    if(mobile||busy||!confirm("关闭固定码？已授权的设备仍可使用。要终止会话，请另外撤销设备。"))return;
    lock(true);
    try{
      await request("pin-disable",{confirm:true});
      state("未设置",false);finish("固定码已关闭。仍可使用电脑生成的一次性码。");
    }catch(e){forget();msg.textContent=e.message;}
    finally{lock(false);}
  };
  form.onsubmit=async e=>{
    e.preventDefault();
    if(busy||form.hidden)return;
    msg.textContent="";
    if(!/^[0-9]{6,12}$/.test(field.value)){msg.textContent="请输入 6 至 12 位数字。";return;}
    if(step!=="confirm"){
      values[step]=field.value;
      show(step==="old"?"pin":"confirm");
      return;
    }
    if(field.value!==values.pin){
      msg.textContent="两次输入不同，请重新输入新码。";
      delete values.pin;show("pin");return;
    }
    lock(true);msg.textContent="正在保存…";
    try{
      const sent=request(reset?"pin-reset":"pin-set",{...values,confirm:field.value});
      forget();await sent;
      state("已设置",true);
      finish("固定码已保存。下次打开同一家庭网地址，输入固定码即可配对。");
    }catch(e){
      if(e.message.includes("失效")&&e.message.includes("授权"))finish(e.message);
      else{first();msg.textContent=e.message;}
    }finally{lock(false);}
  };
  for(const id of ["fixedManage","fixedPrefs","fixedClient"])$(id).onclick=open;
  $("fixedClose").onclick=()=>{if(!busy)modal.close();};
  modal.addEventListener("cancel",e=>{if(busy)e.preventDefault();});
  modal.addEventListener("close",()=>{turn++;forget();});
  modal.addEventListener("keydown",e=>e.stopPropagation());
  window.addEventListener("pagehide",()=>{forget();if(modal.open)modal.close();});
  if(!mobile)$("phoneOpen").addEventListener("click",async()=>{
    if(!ready){$("fixedSummary").textContent="待重启";return;}
    try{
      const info=await request("pin-status");
      if(!modal.open&&$("phRetry").hidden)$("fixedSummary").textContent=info.damaged?"需重置":info.configured?"已设置":"未设置";
    }catch{$("fixedSummary").textContent="查看";}
  });
})();
