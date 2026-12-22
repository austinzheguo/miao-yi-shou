// One face selection for the hand, rivers, melds, study cards and replay dialogs.
const TileFaces=(()=>{
  const key="miao.tileFace.v2";
  const packs={watercolor:"水彩日麻",sumi:"白瓷彩绘",duobaota:"颜体多宝塔",indigo:"靛蓝白瓷",celadon:"青瓷原版",local:"本地牌组"};
  const sprites={sumi:"painted-sumi.svg?v=1",duobaota:"sumi.svg?v=4",indigo:"indigo.svg?v=1",celadon:"riichi.svg?v=celadon2"};
  const codes=[..."mps"].flatMap(s=>[..."1234567890"].map(n=>n+s)).concat([..."1234567"].map(n=>n+"z"));
  const names=Object.fromEntries(codes.map(c=>[c[1]==="z"?"ESWNPFC"[Number(c[0])-1]:c[0]==="0"?"5"+c[1]+"r":c,c+".png"]));
  const files=Object.values(names);
  const installed=typeof document!=="undefined"&&!!document.querySelector('meta[name="watercolor-v5"]');
  const defaultStyle=installed?"watercolor":"sumi";
  let selected=defaultStyle,urls={},dialog,storageReady=false,working=false;
  const el=id=>document.getElementById(id);
  const url=(pai,style=selected)=>{
    if(!Object.hasOwn(names,pai))return "";
    if(style==="watercolor")return "/static/tiles/watercolor-v5/"+names[pai];
    if(style==="local"&&urls[names[pai]])return urls[names[pai]];
    const file=Object.hasOwn(sprites,style)?sprites[style]:sprites.sumi;
    return "/static/tiles/"+file+"#tile-"+pai;
  };
  function readPref(){
    try{
      const saved=localStorage.getItem(key);
      if(Object.hasOwn(packs,saved)&&(saved!=="watercolor"||installed))return saved;
      // Upgrade the built-in artwork once, without overriding an imported set.
      return localStorage.getItem("miao.tileFace.v1")==="local"?"local":defaultStyle;
    }catch{return defaultStyle;}
  }
  function paint(style){
    if(!Object.hasOwn(packs,style)||style==="local"&&!urls[files[0]])return;
    selected=style;
    document.body.dataset.face=selected;
    if(style==="local"&&urls["-1.png"]){
      document.body.style.setProperty("--face-back",'url("'+urls["-1.png"]+'")');
    }else document.body.style.removeProperty("--face-back");
    document.querySelectorAll(".tile[data-tile-key] img[alt]").forEach(img=>{
      const src=url(img.alt);
      if(src&&img.getAttribute("src")!==src)img.setAttribute("src",src);
    });
    document.querySelectorAll(".face-open").forEach(b=>b.title="牌面 · "+packs[style]);
    if(dialog?.open)preview();
  }
  function choose(style){
    paint(style);
    try{localStorage.setItem(key,selected);}catch{}
    restoreTileBack();
  }
  function preview(){
    dialog.querySelectorAll("[data-pack]").forEach(b=>{
      b.setAttribute("aria-pressed",String(b.dataset.pack===selected));
      b.hidden=(b.dataset.pack==="local"&&!urls[files[0]])||(b.dataset.pack==="watercolor"&&!installed);
      b.disabled=working;
    });
    el("faceImport").disabled=!storageReady||working;
    el("faceGrid").innerHTML=Object.keys(names).map(pai=>`<span class="tile-surface"><img src="${url(pai)}" alt="${pai}" title="${decisionReview.tileName(pai)}"></span>`).join("");
  }
  async function validate(input){
    const set={},list=[...files,"-1.png"];
    for(const file of input){
      const n=file.name.toLowerCase();
      if(!list.includes(n))continue;
      if(set[n])throw Error("有重复的牌图文件 "+n);
      if(!file.size||file.size>1024*1024)throw Error(n+" 不能为空或超过 1 MB。");
      set[n]=file;
    }
    const missing=files.filter(n=>!set[n]);
    if(missing.length)throw Error("缺少 "+missing.length+" 张牌图，包括 "+missing.slice(0,4).join("、")+"。当前牌面已保留。");
    // Check the signature and pixel bounds before decoding any PNG.
    for(const [n,file] of Object.entries(set)){
      const bytes=new DataView(await file.slice(0,24).arrayBuffer());
      if(bytes.byteLength!==24||bytes.getUint32(0)!==0x89504e47||bytes.getUint32(4)!==0x0d0a1a0a||
          bytes.getUint32(12)!==0x49484452)throw Error(n+" 不是有效的 PNG 文件。");
      const w=bytes.getUint32(16),h=bytes.getUint32(20);
      if(w<14||h<20||w>1400||h>2000||w/h<.55||w/h>.85)throw Error(n+" 请使用竖版完整牌图，推荐比例 7∶10。");
      const blob=file.slice(0,file.size,"image/png");
      try{(await createImageBitmap(blob)).close();}catch{throw Error("图片损坏，无法读取 "+n);}
      set[n]=blob;
    }
    return set;
  }
  // Store one complete set in a single transaction. No files or paths leave the browser.
  async function storage(value){
    const db=await new Promise((resolve,reject)=>{
      const req=indexedDB.open("miao.tileFaces",1);
      req.onupgradeneeded=()=>req.result.createObjectStore("sets");
      req.onsuccess=()=>resolve(req.result);
      req.onerror=()=>reject(req.error);
    });
    try{
      return await new Promise((resolve,reject)=>{
        const tx=db.transaction("sets",value?"readwrite":"readonly");
        const store=tx.objectStore("sets");
        const req=value?store.put(value,"user"):store.get("user");
        tx.oncomplete=()=>resolve(req.result);
        tx.onabort=()=>reject(tx.error);
      });
    }finally{db.close();}
  }
  function install(set){
    const previous=urls;
    urls=Object.fromEntries(Object.entries(set).map(([k,blob])=>[k,URL.createObjectURL(blob)]));
    Object.values(previous).forEach(x=>URL.revokeObjectURL(x));
  }
  async function importSet(files){
    if(working||!storageReady||!files?.length)return;
    const status=el("faceStatus");
    working=true;
    preview();
    status.textContent="正在核对 37 张牌面…";
    try{
      const set=await validate(files);
      await storage(set);
      install(set);
      choose("local");
      status.textContent="已在此浏览器保存 37 张牌面"+(set["-1.png"]?"和牌背":"")+"。";
    }catch(err){status.textContent=err instanceof DOMException?"浏览器未能保存牌组，请检查可用空间。":err.message;}
    finally{working=false;el("faceFiles").value="";preview();}
  }
  function open(){
    el("faceStatus").textContent=storageReady?"":working?"正在读取本地牌组…":"此浏览器未开放本地存储，仍可切换内置牌面。";
    preview();
    dialog.showModal();
  }
  async function init(){
    dialog=el("faceDialog");
    const pref=readPref();
    // A missing local pack must never leave a hand with blank tiles.
    document.addEventListener("error",event=>{
      const img=event.target;
      if(selected!=="watercolor"||img.tagName!=="IMG"||
          !img.getAttribute("src")?.startsWith("/static/tiles/watercolor-v5/"))return;
      paint("sumi");
      el("faceStatus").textContent="水彩牌图未能载入，已暂时切回白瓷彩绘。";
    },true);
    paint(pref==="local"?defaultStyle:pref);
    document.querySelectorAll(".face-open").forEach(b=>b.onclick=open);
    dialog.querySelectorAll("[data-pack]").forEach(b=>b.onclick=()=>{
      choose(b.dataset.pack);
      if(storageReady)el("faceStatus").textContent="";
    });
    const input=el("faceFiles");
    el("faceImport").onclick=()=>input.click();
    input.onchange=()=>importSet(input.files);
    // Dropping artwork into this modal must never invoke the replay importer.
    for(const event of ["dragenter","dragover","dragleave","drop"]){
      dialog.addEventListener(event,e=>{
        e.preventDefault();
        e.stopPropagation();
        if(event==="drop")importSet([...e.dataTransfer.files]);
      });
    }
    working=true;
    try{
      const saved=await storage();
      if(saved&&files.every(k=>saved[k] instanceof Blob)){
        install(saved);
        if(readPref()==="local"){paint("local");restoreTileBack();}
      }
      storageReady=true;
    }catch{/* The built-in sets work with storage disabled. */}
    finally{
      working=false;
      if(dialog.open){preview();el("faceStatus").textContent=storageReady?"":"浏览器未开放本地存储。";}
    }
  }
  return {url,init,validate};
})();
if(typeof module!=="undefined"&&module.exports)module.exports=TileFaces;
