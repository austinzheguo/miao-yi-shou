const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const script=file=>fs.readFileSync(path.join(__dirname,"../static/js",file+".js"),"utf8");
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const ok=body=>({ok:true,json:async()=>body});
const error=detail=>({ok:false,status:409,json:async()=>({detail})});

function fixture(){
  const keys=["threat","guard","open","chase","riichi","call"];
  const card={game_mode:"4p-red-half",turn:5,shanten:1,board:{
    round_label:"南2局",human_hand:["1p","2p"],seat_ranks:[3,4,1,2],
    scores:[20000,19000,31000,30000],kyotaku:0,honba:1},
    actions:["1p","2p"].map(pai=>({mjai_type:"dahai",pai}))};
  const round={mode:"pair",key:"threat",title:"无人立直 · 多副露",guide:"找出两副露的对手 <先观察>",
    token:"set-1",questions:[card,card]};
  const result=i=>({grade:"ok",chosen:1,gap:0,
    pair:{label:"南2局",at:"2025-12-20 20:00",hand:i,event:i+1,turn:5,seat:i,entry_id:"source-"+i,
      stamp:"validated-"+i,tip:"核对实战退路 <已揭晓>",actual:i?"原打 B":"原打 A",gap:i?0:2,issue:!i},
    all_legal:card.actions.map((a,j)=>({...a,action_idx:j,q:j*2,is_actual:j===i})).reverse()});
  const info={covered:42,total:200,as_of:"2025-12-20",note:"题目有交叉",
    topics:keys.map((key,i)=>({key,title:key+" 标题",guide:key+" 提示 <观察>",available:i<5,
      reason:"缺一个方向的样本",games:7,hands:12,bad:3,n:20,bad_at_first:1,bad_hands:2,
      training:{n:i?5:0,bad:i?1:0,good:i?2:0,hands:i?4:0}}))};
  const catalog={rows:[],date:"2025-12-20",job:{running:false,errors:[]},bad:1};
  const responses={
    "/api/intake/catalog":()=>ok(catalog),
    "/api/practice_sets":()=>ok(info),
    "/api/coach/submit":()=>ok({results:[result(0),result(1)]}),
    ...Object.fromEntries(keys.map(k=>["/api/practice_sets/"+k,()=>ok(round)]))
  };
  const calls=[], replay=[], nodes={};
  const elem=k=>nodes[k]??=Object.assign(new EventTarget(),{
    open:false,dataset:{},textContent:"",innerHTML:"",scrollTop:0,
    classList:{toggle(){}},setAttribute(){},focus(){},scrollIntoView(){},
    querySelector:elem,querySelectorAll:()=>[],showModal(){this.open=true;},
    close(){this.open=false;this.dispatchEvent(new Event("close"));}
  });
  const context=vm.createContext({
    setTimeout:(fn,ms)=>setTimeout(fn,ms).unref(),clearTimeout,AbortController,
    document:{getElementById:elem,createElement:elem,body:{append(){}},
      querySelector:q=>q==="#growthDialog[open]"&&elem("growth").open?elem("growth"):null},
    location:{hash:""},window:new EventTarget(),confirm:()=>true,
    paipuHtml:s=>s.replaceAll("<","&lt;").replaceAll(">","&gt;"),
    MoveDiagnosis:{render:()=>""},CoachRollout:{stop(){}},
    decisionReview:{compare:()=>null,moveName:o=>o.pai},
    SequenceReview:{openEvent:(...args)=>replay.push(["event",...args]),openHand:(...args)=>replay.push(["hand",...args])},
    mountTableStage(){},initHandHoverHighlight(){},renderSharedTable(){},tileHtmlForBoard:()=>"",
    rescaleTableStage(){},freeActionOrder:()=>[],
    fetch:(url,options)=>{
      calls.push([url,options]);
      if(!responses[url])throw Error("unexpected request "+url);
      return responses[url](options);
    }
  });
  const {coach,intake}=vm.runInContext(script("coach")+"\n"+script("intake")+
    "\n;({coach: CoachTraining, intake: ReplayIntake})",context);
  async function click(action,index=0){
    const b={dataset:{act:action,i:String(index)},disabled:false};
    elem("dialog").closest=()=>b;
    elem("dialog").dispatchEvent(new Event("click"));
    await tick();
  }
  const select=ct=>elem("coachDialog").onclick({target:{closest:()=>({dataset:{ct},hasAttribute:()=>false})}});
  async function start(){
    await intake.open();
    await click("practice");
    await click("set",0);
  }
  async function complete(){
    await select("pick-1");await select("next");await select("pick-1");await select("submit");
  }
  return {start,complete,click,select,coach,intake,elem,info,calls,responses,replay,round,location:context.location};
}

test("a practice deep link opens the set menu without starting or answering a question",async()=>{
  for(const hash of ["#intake/practice","#intake/practice/guard","#intake/practice/riichi"]){
    const {intake,location,calls,elem}=fixture();
    location.hash=hash;
    assert.ok(intake.hasTarget());
    await intake.openLink();
    assert.deepEqual(calls.map(([url])=>url),["/api/intake/catalog","/api/practice_sets"]);
    assert.match(elem("#ri-units").innerHTML,/6 个课题/);
    location.hash="#intake/practice/random";
    assert.equal(intake.hasTarget(),null);
  }
});

test("the menu reads all units once on demand and keeps sparse and trained states distinct",async()=>{
  const {intake,click,elem,calls}=fixture();
  await intake.open();
  assert.match(elem("#ri-panel").innerHTML,/实战专项盲练/);
  assert.equal(calls.length,1);
  await click("practice");
  const html=elem("#ri-units").innerHTML;
  assert.deepEqual(calls.map(([url])=>url),["/api/intake/catalog","/api/practice_sets"]);
  assert.equal(html.match(/class="ri-unit"/g).length,6);
  assert.equal(html.match(/data-act="set"/g).length,5);
  assert.match(html,/6 个课题/);
  assert.match(html,/首次就有明显分歧 1 \/ 12 局　整局出现过 2 \/ 12 局/);
  assert.match(html,/缺一个方向的样本/);
  assert.match(html,/已分析 42 场/);
  assert.match(html,/明显分歧 3 \/ 20 次/);
  assert.match(html,/15\.0%/);
  assert.match(html,/已答 5 题 · 妙手 2 · 恶手 1/);
  assert.match(html,/尚未交卷/);
  assert.doesNotMatch(html,/<观察>/);
  await click("back");
  assert.match(elem("#ri-panel").innerHTML,/实战专项盲练/);
});

test("guard uses its own menu key without exposing river notes until submission",async()=>{
  const {intake,click,elem,calls,complete,round,responses}=fixture();
  responses["/api/practice_sets/guard"]=()=>ok({...round,key:"guard",title:"门清对立直",guide:"逐家找出现物"});
  const prior=responses["/api/coach/submit"];
  responses["/api/coach/submit"]=async()=>{
    const data=await prior().json();
    data.results[0].pair.tip="共同现物 1 种（白）。本局第 2 次门清应对立直的舍牌机会。";
    return ok(data);
  };
  await intake.open();await click("practice");await click("set",1);
  assert.equal(calls.at(-1)[0],"/api/practice_sets/guard");
  assert.match(elem("coachTitle").textContent,/门清对立直/);
  assert.match(elem("coachBody").innerHTML,/逐家找出现物/);
  assert.doesNotMatch(elem("coachBody").innerHTML,/共同现物 1 种|本局第 2 次/);
  await complete();
  assert.match(elem("coachBody").innerHTML,/共同现物 1 种（白）/);
});

test("blind play reveals verified source links per tab only after full submission",async()=>{
  const {start,elem,calls,replay,select,info}=fixture();
  await start();
  assert.equal(elem("coachDialog").open,true);
  assert.match(elem("coachTitle").textContent,/无人立直 · 多副露/);
  const body=elem("coachBody");
  assert.match(body.innerHTML,/找出两副露的对手 &lt;先观察&gt;/);
  assert.doesNotMatch(body.innerHTML,/原打 A|原谱重打|source-0|<先观察>/);
  assert.equal(calls.at(-1)[0],"/api/practice_sets/threat");
  assert.equal(calls.at(-1)[1].method,"POST");
  await select("original");
  await select("pick-1");await select("next");await select("submit");
  assert.equal(calls.length,3);
  assert.equal(replay.length,0);
  await select("pick-1");await select("submit");
  assert.deepEqual(JSON.parse(calls.at(-1)[1].body),{token:"set-1",picks:[1,1]});
  assert.match(body.innerHTML,/原打 A/);
  assert.match(body.innerHTML,/实战分歧/);
  assert.match(body.innerHTML,/核对实战退路 &lt;已揭晓&gt;/);
  assert.match(body.innerHTML,/原谱重打此巡/);
  await select("original");
  await select("tab-1");
  assert.match(body.innerHTML,/实战首选/);
  assert.match(body.innerHTML,/原打 B/);
  await select("whole");
  await select("original");
  assert.deepEqual(replay,[["event","source-0",0,0,1,"validated-0"],
    ["hand","source-1",1,1,null,"validated-1"],["event","source-1",1,1,2,"validated-1"]]);
  assert.match(elem("coachFoot").innerHTML,/返回专项/);
  info.topics[0].training={n:2,good:2,bad:0,hands:2};
  await select("close");await tick();
  assert.match(elem("#ri-units").innerHTML,/已答 2 题 · 妙手 2/);
});

test("a failed next set keeps the current result and supports safe retry",async()=>{
  const {start,complete,select,responses,elem,round}=fixture();
  await start();await complete();
  responses["/api/practice_sets/threat"]=()=>error("原谱已更新");
  await select("nextpair");
  assert.equal(elem("ctPairError").textContent,"原谱已更新");
  assert.match(elem("coachBody").innerHTML,/原打 A/);
  responses["/api/practice_sets/threat"]=()=>ok({...round,token:"set-2",guide:"另一道题"});
  await select("nextpair");
  assert.match(elem("coachBody").innerHTML,/另一道题/);
  assert.doesNotMatch(elem("coachBody").innerHTML,/原打 A|原谱重打/);
});

test("duplicate requests and stale responses cannot replace a closed dialog",async()=>{
  const {start,complete,select,responses,elem,calls,round}=fixture();
  await start();await complete();
  let finish;
  responses["/api/practice_sets/threat"]=()=>new Promise(resolve=>finish=resolve);
  const task=select("nextpair");
  await select("nextpair");
  assert.equal(calls.filter(([url])=>url==="/api/practice_sets/threat").length,2);
  await select("close");
  finish(ok(round));await task;
  assert.equal(elem("coachDialog").open,false);
});

test("growth requests use the same sets and closing growth cancels a pending launch",async()=>{
  const {intake,elem,select,responses,calls,round}=fixture();
  elem("growth").showModal();
  await intake.openContrast("call");
  assert.equal(calls[0][0],"/api/practice_sets/call");
  assert.equal(elem("coachDialog").open,true);
  await select("close");
  assert.equal(calls.length,1);
  let finish;
  responses["/api/practice_sets/chase"]=()=>new Promise(resolve=>finish=resolve);
  const pending=intake.openContrast("chase");
  elem("growth").close();
  assert.equal(calls.at(-1)[1].signal.aborted,true);
  finish(ok(round));await pending;
  assert.equal(elem("coachDialog").open,false);
});

test("returning to the catalog prevents a late card from opening over another view",async()=>{
  const {intake,elem,click,responses,round}=fixture();
  await intake.open();await click("practice");
  let finish;
  responses["/api/practice_sets/threat"]=()=>new Promise(resolve=>finish=resolve);
  await click("set",0);
  await click("back");
  finish(ok(round));await tick();
  assert.equal(elem("coachDialog").open,false);
  assert.match(elem("#ri-panel").innerHTML,/实战专项盲练/);
});
