// Parse only the verified POV on this PC, outside the UI thread.
"use strict";
importScripts("trend_stats.js?v=5.15.0");
const S=TrendStats, memory=new Map();
async function get(path) {
  const r=await fetch(path,{cache:"no-store",credentials:"same-origin",headers:{"X-Miao-Phone":"1"},redirect:"error"});
  if(!r.ok) throw Error("读取本机数据失败");
  return r.json();
}
const seed=get("/static/data/trend_verified.json").catch(()=>null);
const reference=get("/static/data/trend_refs.json").catch(()=>null);
// Only counters not covered by the bundled snapshot need a browser cache.
// Cap it at the current selection. A denied or unavailable database is fine.
async function localCounters(write) {
  return new Promise(resolve=>{
    if(!self.indexedDB){resolve(null);return;}
    const req=indexedDB.open("miao-trend-counters",1);
    const timer=setTimeout(()=>finish(null),2500);
    let db,finished=false;
    function finish(result){
      finished=true;clearTimeout(timer);db?.close();resolve(result);
    }
    req.onblocked=req.onerror=()=>finish(null);
    req.onupgradeneeded=()=>req.result.createObjectStore("stats");
    req.onsuccess=()=>{
      db=req.result;
      if(finished){db.close();return;}
      try{
        const tx=db.transaction("stats",write?"readwrite":"readonly");
        const store=tx.objectStore("stats"),op=write?store.put(write,"recent"):store.get("recent");
        tx.oncomplete=()=>finish(op.result);
        tx.onabort=tx.onerror=()=>finish(null);
      }catch(_){finish(null);}
    };
  }).catch(()=>null);
}
async function load() {
  const [body,cache,refs]=await Promise.all([get("/api/paipu/list?category=majsoul&study=true"),seed,reference]);
  if(!refs||!Array.isArray(body.entries))throw Error("基准或牌谱列表暂不可用");
  if(!body.trend_profile){postMessage({error:"请设置 MIAO_ACCOUNT_ID 为本人的雀魂账号编号，重启本机服务后再查看。"});return;}
  S.configure(body.trend_profile);
  const rows=S.timeline(body.entries,body.study_catalogs||[]).slice(-200);
  // LAN HTTP may not expose Web Crypto. In that case recompute in memory,
  // without storing private replay identifiers or consulting digest caches.
  const canCache=!!self.crypto?.subtle;
  const keys=await Promise.all(rows.map((x,i)=>x.entry?(canCache?S.key(x.entry):"row-"+i):null));
  const sample=canCache&&cache?.revision===S.revision?cache:null;
  const todo=[],fresh={},pending=[];
  const previous=canCache?await localCounters():null;
  if(!canCache)memory.clear();
  rows.forEach((x,i)=>{
    if(!x.entry)return;
    const k=keys[i],saved=sample?.games?.[k];
    if(Array.isArray(saved) && saved.length===S.fields.length){
      const c=Object.fromEntries(S.fields.map((f,j)=>[f,saved[j]]));
      if(S.valid(c)){x.c=c;return;}
    }
    const c=memory.get(k)||previous?.[k];
    pending.push(i);
    if(S.valid(c))x.c=c;else todo.push(i);
  });
  let done=0,failed=0;
  // A cold start without the optional cache is intentionally sequential.
  for(const index of todo.reverse()){
    if(done%5===0)postMessage({progress:[done,todo.length]});
    const row=rows[index], e=row.entry;
    try{
      const {meta,payload}=await get("/api/paipu/file/"+encodeURIComponent(e.id));
      if(meta?.id!==e.id||meta.ms_uuid!==e.ms_uuid||meta.filename!==e.filename)throw Error();
      row.c=S.summarize(payload,e);
    }catch(_){failed++;}
    done++;
  }
  memory.clear();
  for(const i of pending){
    if(!rows[i].c)continue;
    memory.set(keys[i],rows[i].c);
    fresh[keys[i]]=Object.fromEntries(S.fields.map(f=>[f,rows[i].c[f]]));
  }
  if(canCache&&(todo.length||Object.keys(previous||{}).length!==memory.size||[...memory.keys()].some(k=>!previous?.[k])))
    await localCounters(fresh);
  const matches={};
  for(const [n,check] of Object.entries(sample?.checks||{})){
    if(!check || !Array.isArray(check.sample) || +n>rows.length || check.sample.length!==+n)continue;
    const tail=rows.slice(-Number(n));
    const totals=S.total(tail);
    if(check.sample.every((k,i)=>k && k===keys[keys.length-tail.length+i] && tail[i].c) &&
        totals.n===check.hands && S.metrics.every(m=>{
          if(!m.source)return true;
          const v=check.values?.[m.id],local=S.value(totals,m);
          return Number.isFinite(v)&&local!==null&&Math.abs(v-local)<(m.unit==="点"?1.01:1e-7);
        }))matches[n]=check.values;
  }
  postMessage({owner:S.owner,refs,checks:matches,checkedOn:sample?.date,failed,
    rows:rows.map(x=>({t:x.t,c:x.c||null,id:x.entry?.id||null,score:x.entry?.score??null})),
    catalog:!!body.study_catalogs?.some(x=>x.account_key===S.account&&x.room_id===12)});
}
self.onmessage=()=>load().catch(()=>postMessage({error:"暂时无法读取本机牌谱或参考数据。请确认喵之一手已启动，再点重新读取。"}));
