const test = require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const read=file=>fs.readFileSync(path.resolve(__dirname,"../static",file),"utf8");

test("phone UI and desktop sync coexist; boot performs no pairing or automatic sharing",()=>{
  const html=read("index.html"),js=read("js/phone.js");
  assert.match(html,/id="phoneOpen"/);
  assert.match(html,/id="plSyncStart"/);
  assert.match(html,/id="syncOpen"/);
  assert.match(html,/id="phStart"[^>]*disabled/);
  assert.ok(html.indexOf("/js/phone.js")<html.indexOf("/js/app.js"));
  assert.doesNotMatch(js,/localStorage|document\.cookie|console\.|https?:\/\//);
  assert.match(js,/\.onclick=\(\)=>control\("start"/);
  assert.match(js,/credentials:"same-origin"/);
});

test("LAN trend worker accepts authenticated HTTP without SubtleCrypto or persistent raw cache",async()=>{
  const S=require("../static/js/trend_stats.js");
  const trend_profile={owner:10001,account:"a".repeat(24)};
  S.configure(trend_profile);
  const entry={personal_match:true,section:"majsoul",source:"majsoul",category:"majsoul",ruleset:"mjsoul",
    seat_detected:true,account_key:S.account,room_id:12,game_mode:"4p-red-half",pov_seat:0,
    id:"sample",filename:"test.json",ms_uuid:"sample",score:25000,start_time:1750000000,created_at:1};
  const head={accountId:S.owner,uuid:"sample",startTime:entry.start_time,config:{meta:{modeId:12}},
    players:[0,1,2,3].map(seat=>({seat,accountId:seat||S.owner})),
    finalResults:[0,1,2,3].map(seat=>({seat,partPoint1:25000}))};
  const payload={head,rounds:[{}],actions:[{type:"RecordNewRound",data:{tiles0:["1m"],doras:["2m"]}},
    {type:"RecordNoTile",data:{players:[{tingpai:false},{},{},{}]}}]};
  let reads=0,attemptedDB=false,result;
  const ctx={TrendStats:S,importScripts(){},self:{crypto:{},get indexedDB(){attemptedDB=true;return null}},
    postMessage(out){if(!out.progress)result=out},
    fetch:async(url,init)=>{
      assert.equal(init.credentials,"same-origin");
      assert.equal(init.headers["X-Miao-Phone"],"1");
      const doc=url.startsWith("/api/paipu/list")?{trend_profile,entries:[entry,{...entry,id:"ai",section:"play"}]}:
        url.startsWith("/api/paipu/file/")?(reads++,{meta:entry,payload}):{};
      return {ok:true,json:async()=>doc};
    }};
  vm.runInNewContext(read("js/trend_loader.js"),ctx);
  for(let n=1;n<=2;n++){
    await ctx.self.onmessage();
    assert.equal(result.failed,0);
    assert.equal(result.rows.length,1);
    assert.equal(result.rows[0].c.games,1);
    assert.equal(reads,n);
  }
  assert.equal(attemptedDB,false);
});

test("snapshot clicks cannot commit twice while awaiting the same response",async()=>{
  let calls=0,finish;
  const ctx=vm.createContext({document:{getElementById:()=>null},window:{addEventListener(){}},
    fetch:()=>{calls++;return new Promise(resolve=>{finish=()=>resolve({ok:true,json:async()=>({entry:{title:"demo"}})})})},
    activeTab:"play",buildCurrentExportPayload:()=>({payload:{}}),showToast(){}});
  vm.runInContext(read("js/paipu_lib.js")+"\nrefreshPaipuLibrary=async()=>{};",ctx);
  const first=ctx.saveCurrentToLibrary();
  await ctx.saveCurrentToLibrary();assert.equal(calls,1);
  finish();await first;
  const next=ctx.saveCurrentToLibrary();assert.equal(calls,2);
  finish();await next;
});
