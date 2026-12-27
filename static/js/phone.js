// Same page, two transports. Only the loopback instance can control the listener.
const PhoneAccess=(()=>{
  "use strict";
  const $=id=>document.getElementById(id);
  const mobile=document.documentElement.dataset.phone==="true";
  const dialog=$("phoneDialog"),button=$("phoneOpen");
  const nativeFetch=window.fetch.bind(window);
  let challenge="",enabled=mobile,locked=false,networks=[],poll,invalid=false,qrUrl="",revision=0;
  const headers={"X-Miao-Phone":"1","Content-Type":"application/json"};
  async function post(path,body={}){
    const status=path==="/api/phone/status";
    const abort=new AbortController();
    const timer=status?setTimeout(()=>abort.abort(),8000):null;
    let r;
    try{
      r=await nativeFetch(path,{method:"POST",headers,cache:"no-store",redirect:"error",body:JSON.stringify(body),signal:abort.signal});
    }catch{throw new TypeError("连接中断，请重试。");}
    finally{clearTimeout(timer);}
    if(r.status===404)throw Error("请先在电脑存局，退出旧版服务后双击「启动喵之一手.bat」，确认版本为 5.15.0。");
    const data=await r.json().catch(()=>null);
    if(!r.ok||!data)throw Error(typeof data?.detail==="string"?data.detail:"未能连接本机服务，请确认电脑已启动 5.15.0。");
    return data;
  }
  function note(msg=""){
    $("phError").textContent=msg;
    $("phError").hidden=!msg;
  }
  function state(active,text){
    enabled=active;
    button.dataset.active=$("phState").dataset.active=String(active);
    $("phState").textContent=text;
    button.textContent=mobile?(active?"已连接":"重连"):"手机访问";
  }
  function forgetCode(){
    $("phCode").textContent="";
    $("phQR").removeAttribute("src");
    qrUrl="";
  }
  function network(){
    const a=networks[$("phNetwork").selectedIndex];
    $("phProfile").textContent=a?(a.private?"Windows 专用网络":"Windows 未标为专用网络，防火墙可能阻止连接。请先核实网络可信，勿放行公用网络。"):
      "未发现可用的物理网卡和私网 IPv4 地址。请接入家庭网络后刷新。";
    $("phStart").disabled=locked||!a||!$("phTrust").checked;
  }
  function devices(rows){
    $("phCount").textContent="授权设备 · "+rows.length+" / 6";
    const box=$("phDevices");
    if(!rows.length){box.textContent="等待手机配对";return;}
    if(box.firstElementChild===null)box.replaceChildren();
    const keep=new Set(rows.map(d=>d.id));
    for(const item of [...box.children])if(!keep.has(item.dataset.id))item.remove();
    for(const d of rows){
      let item=[...box.children].find(el=>el.dataset.id===d.id);
      if(!item){
        item=document.createElement("div");item.className="ph-row";item.dataset.id=d.id;
        const title=document.createElement("div"),revoke=document.createElement("button");
        title.append(document.createElement("b"),document.createElement("small"));
        revoke.textContent="撤销";
        revoke.onclick=()=>{if(confirm("撤销本次授权？请先保存对局。知道固定码仍可重新配对，必要时请改码或关闭固定码。"))control("revoke",{id:d.id});};
        item.append(title,revoke);box.append(item);
      }
      item.querySelector("b").textContent=d.label+" · "+d.ip;
      item.querySelector("small").textContent=(d.ago<40?"在线":Math.ceil(d.ago/60)+" 分钟前活跃")+" · 授权剩余 "+d.minutes+" 分钟";
    }
  }
  function disconnected(){
    state(false,"连接中断");
    forgetCode();
    networks=[];
    $("phDevices").replaceChildren();
    $("phComputer").hidden=true;
    $("fixedSummary").textContent="查看";
    $("phRunning").hidden=$("phSetup").hidden=true;
    $("phRetry").hidden=false;
    note("无法连接电脑服务，请检查启动窗口。恢复后会重新核对手机访问状态。");
  }
  function render(data){
    $("phRetry").hidden=true;
    $("phComputer").hidden=false;
    state(data.enabled,data.enabled?"已开启":"未开启");
    $("phSetup").hidden=enabled;$("phRunning").hidden=!enabled;
    if(data.note)note(data.note);
    if(!enabled){
      forgetCode();$("phDevices").replaceChildren();
      if(data.networks){
        networks=data.networks;
        $("phNetwork").replaceChildren(...networks.map((a,i)=>new Option(a.name+" · "+a.ip,String(i))));
        $("phTrust").checked=false;
      }
      network();return;
    }
    $("phUrl").textContent=data.url;
    if(challenge!==data.challenge)$("phCode").textContent="";
    challenge=data.challenge;
    if(data.pin)$("phCode").textContent=data.pin;
    if(!data.remaining)$("phCode").textContent="";
    const shown=!!$("phCode").textContent;
    $("phCode").hidden=!shown;
    $("phTime").textContent=data.cooldown?"请等 "+data.cooldown+" 秒再生成新码":
      shown?"一次有效 · 剩余 "+data.remaining+" 秒":"可用已设固定码，或生成一次性码。";
    $("phRenew").disabled=!!data.cooldown||data.devices.length>=6;
    devices(data.devices);
  }
  async function control(op,data={}){
    if(locked||mobile)return;
    clearTimeout(poll);locked=true;
    const turn=++revision;
    $("phClose").disabled=op==="start";
    $("phStart").disabled=true;$("phNetwork").disabled=true;
    $("phRetry").disabled=true;
    try{
      if(op==="networks")$("phProfile").textContent="正在查找电脑网卡…";
      const result=await post("/api/phone/"+op,data);
      if(!dialog.open||turn!==revision)return;
      note();
      render(result);
      if(result.enabled&&qrUrl!==result.url){
        const qr=await post("/api/phone/qr");
        if(turn===revision&&dialog.open&&qr.url===result.url){
          $("phQR").src=qr.image;qrUrl=result.url;
        }
      }
    }catch(e){
      if(turn!==revision||!dialog.open)return;
      if(e instanceof TypeError||op==="status"||op==="networks"){
        disconnected();
        if(!(e instanceof TypeError))note(e.message);
      }else note(e.message);
    }
    finally{
      locked=false;$("phRetry").disabled=false;$("phNetwork").disabled=false;$("phClose").disabled=false;
      if(!enabled)network();
      if(dialog.open&&turn===revision){
        if(!$("phRetry").hidden)poll=setTimeout(refresh,5000);
        else if(enabled)poll=setTimeout(()=>control("status"),2500);
        else if(op==="status"||op==="stop")await control("networks");
      }
    }
  }
  function refresh(){return control("status");}
  function offline(){
    if(invalid)return;
    state(false,"暂时离线");
    note("请检查家庭网络。恢复后可继续，未提交的动作不会自动重发。");
  }
  function exit(){
    if(invalid)return;
    invalid=true;
    location.replace("/");
  }
  async function check(){
    if(document.hidden||invalid)return;
    try{
      const r=await nativeFetch("/phone/session",{cache:"no-store",headers,redirect:"error"});
      if(r.status===401||r.status===403)return exit();
      if(!r.ok)throw Error();
      const {minutes}=await r.json();
      if(!enabled){state(true,"已连接");note();}
      if(minutes<16){
        state(true,"还剩 "+minutes+" 分钟");
        button.textContent="即将到期";
        note("授权即将到期。请先在实战模拟中存局，到期后重新配对。");
      }
    }catch{offline();}
  }
  async function practice(hand){
    const el=$("phPractice");
    try{
      const data=await post("/api/practice-today",{hand});
      if(!data.enabled&&hand!==undefined)return;
      el.hidden=!data.enabled&&!data.count;
      el.textContent="今日跨设备何切 · "+data.count+" 题（开启手机访问期间去重）";
    }catch{
      if(enabled){el.hidden=false;el.textContent="跨设备计数暂不可用，本次保留浏览器记录。";}
    }
  }
  // Mirror the actual legal controls, retaining drawn-tile identity and state guards.
  function touchHand(handId,barId,container,isPuzzle){
    const hand=$(handId),bar=$(barId),strip=document.createElement("div");
    strip.className="ph-hand";
    strip.setAttribute("role","group");
    strip.setAttribute("aria-label","放大手牌与动作");
    container.prepend(strip);
    function draw(){
      strip.replaceChildren();
      const tiles=hand.querySelectorAll(".tile"),actions=bar.querySelectorAll("button");
      if(isPuzzle&&(!isFreePuzzle()||pzRevealed))return;
      if(!hand.querySelector(".playable")&&!actions.length)return;
      for(const el of [...tiles,...actions]){
        const btn=document.createElement("button"),img=el.querySelector("img");
        btn.type="button";
        if(el.tagName==="BUTTON"){
          btn.className="ph-call";
          btn.textContent=[...el.querySelectorAll("span:not(.act-seal):not(.pz-btn-let)")].map(e=>e.textContent).join(" ")||el.textContent;
        }else if(img){
          const drawn=el.classList.contains("drawn-gap");
          btn.classList.toggle("ph-drawn",drawn);
          btn.disabled=!el.classList.contains("playable");
          btn.setAttribute("aria-label",(drawn?"摸切 ":"切 ")+img.alt);
          btn.append(img.cloneNode(false));
        }else continue;
        btn.onclick=()=>{if(el.isConnected&&btn.isConnected&&!el.disabled)el.click();};
        strip.append(btn);
      }
    }
    const observer=new MutationObserver(draw);
    for(const el of [hand,bar])observer.observe(el,{childList:true,subtree:true});
  }
  if(mobile){
    document.addEventListener("DOMContentLoaded",()=>{
      touchHand("humanHand","actionBar",$("playSideBody"),false);
      touchHand("pzHumanHand","pzActionBar",$("pzOptions").parentNode,true);
    });
    $("savedDrills").setAttribute("aria-label","打开何切存局");
    state(true,"已连接");
    $("phComputer").hidden=true;$("phClient").hidden=false;$("phSource").hidden=false;
    $("phLeave").onclick=async()=>{
      if(!confirm("退出前请先存局。确定撤销这台设备？"))return;
      try{await post("/phone/session");try{sessionStorage.removeItem("miaoPaired")}catch{}exit();}catch{offline();}
    };
    // Every protected API, including reads, must originate from the paired app.
    window.fetch=async(input,init={})=>{
      const url=new URL(input instanceof Request?input.url:input,location.href);
      if(url.origin!==location.origin)throw Error("手机端只访问已配对电脑。");
      if(!url.pathname.startsWith("/api/"))return nativeFetch(input,init);
      const h=new Headers(init.headers||(input instanceof Request?input.headers:undefined));
      h.set("X-Miao-Phone","1");
      const r=await nativeFetch(input,{...init,headers:h,credentials:"same-origin",redirect:"error"});
      if(r.status===401)exit();
      return r;
    };
    setInterval(check,15000);
    window.addEventListener("pageshow",check);
    window.addEventListener("online",check);
    window.addEventListener("offline",offline);
    document.addEventListener("visibilitychange",check);
  }else{
    $("phRetry").onclick=refresh;
    $("phNetwork").onchange=()=>{$("phTrust").checked=false;network();};
    $("phTrust").onchange=network;
    $("phRefresh").onclick=()=>control("networks");
    $("phStart").onclick=()=>control("start",{adapter:networks[$("phNetwork").selectedIndex],trusted:$("phTrust").checked});
    $("phStop").onclick=async()=>{
      if(!confirm("停止所有手机访问？请先在手机保存进行中的对局。"))return;
      $("phTrust").checked=false;await control("stop");
    };
    $("phRenew").onclick=()=>control("renew");
    post("/api/phone/status").then(data=>{if(!revision)state(data.enabled,data.enabled?"已开启":"未开启");}).catch(()=>{if(!dialog.open)state(false,"无法连接");});
  }
  button.onclick=async()=>{
    if(dialog.open||locked)return;
    dialog.showModal();
    if(mobile){check();return;}
    $("phTrust").checked=false;
    $("phStart").disabled=true;
    await refresh();
  };
  $("phClose").onclick=()=>dialog.close();
  dialog.addEventListener("cancel",e=>{if(locked)e.preventDefault();});
  dialog.addEventListener("close",()=>{
    clearTimeout(poll);forgetCode();revision++;
    if(!mobile)post("/api/phone/status").then(d=>{if(!dialog.open)state(d.enabled,d.enabled?"已开启":"未开启");}).catch(()=>{if(!dialog.open)state(false,"无法连接");});
  });
  new MutationObserver(()=>{if($("pzStatsPop").classList.contains("show"))practice();})
    .observe($("pzStatsPop"),{attributes:true,attributeFilter:["class"]});
  return {practice};
})();
