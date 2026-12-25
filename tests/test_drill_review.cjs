const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"),vm=require("node:vm");
global.decisionReview={tileName:t=>t};
const guide=require("../static/js/thinking.js");
const precision=vm.runInNewContext(fs.readFileSync(require.resolve("../static/js/precision.js"),"utf8")+"\nPrecision");
const q={board:{round_label:"南4局",scores:[13000,5600,60000,21400],seat_ranks:[3,4,1,2],
  melds:[[],[],[],[]],riichi_declared:[false,false,false,false]},
  actions:[{mjai_type:"dahai",pai:"5mr"},{mjai_type:"reach",pai:"5mr"}]};
const model=()=>({jade:true,index:0,params:{step:1},round:{questions:[q]},picks:[null]});
test("unseen examination has no cues and step path uses only public facts",()=>{
  const s=model();
  assert.deepEqual(guide.path(q,{}).map(x=>x[0]),["swing","reach","plain","dama","aim"]);
  s.params.step=25;
  assert.equal(guide.head(s,q),"");
  s.params={mode:"august_check"};
  assert.equal(guide.head(s,q),"");
});
test("edit removes dependent answers and final choice, retry is scoped",()=>{
  const s=model();
  for(let i=0;i<5;i++)assert.ok(guide.handle(s,"think","0",0));
  s.picks[0]=1;
  assert.equal(guide.payload(s).thinking[0].reach,1);
  guide.handle(s,"editstep","1",1);
  assert.deepEqual(s.thoughts,[{swing:"ahead"}]);
  assert.equal(s.picks[0],null);
  s.round={questions:[q]};
  assert.deepEqual(guide.payload(s),{});
});
test("changing meld recomputes kuikae cuts, pressure can cover three rivers",()=>{
  const m={mjai_type:"chi",pai:"5m",consumed:["4m","6m"]};
  const call={board:{...q.board,round_label:"东1局"},actions:[m,m,{mjai_type:"none"}],
    post_call:{0:["1m"],1:["5mr"]}};
  assert.equal(guide.path(call,{method:1})[1][3][0][0],"5mr");
  const pressure={board:{...call.board,riichi_declared:[false,true,true,true]},actions:[q.actions[0]]};
  assert.equal(guide.path(pressure,{})[0][3].length,7);
});
test("hand estimates appear on the first pair, never before submission",()=>{
  const live=vm.runInNewContext(fs.readFileSync(require.resolve("../static/js/precision.js"),"utf8")+"\nPrecision",{paipuHtml:String});
  const item={label:"切三万",action_idx:0,ukeire:12,shanten:1,miai_prob:.75};
  const p={board:{live_left:36, human_hand:Array(14),melds:[[{tiles:["a","a","a"]}]],discards:[[{called:true},{}]],dora_markers:["a"]},analysis_status:"computing"};
  assert.equal(live.quick(p,[item],null),"");
  assert.match(live.quick(p,[item],item),/10.3%/); // 12 / (136 - 14 - 3 - 1 - 1)
  assert.doesNotMatch(live.quick(p,[item],item),/data-pairs/);
  p.analysis={0:{perspective:"public",mean_delta:-2000,win_rate:0,deal_in_rate:100,n_rollouts:1}};
  p.analysis_status="partial";
  const first=live.quick(p,[item],item);
  assert.match(first,/首组实测/);
  assert.match(first,/1 \/ 1/);
  assert.match(first,/-2000/);
  assert.doesNotMatch(first,/100%/);
  assert.match(live.hand(1,"metric"),/metric/);
  assert.doesNotMatch(live.hand(0,"metric"),/metric/);
  for (const n of [2, 10, 49, 50, 199, 200]){
    p.analysis[0].n_rollouts=n;
    const table=live.quick(p,[item],item);
    assert.ok(table.includes('data-pairs="'+n+'"'));
    assert.equal(table.includes("小局结果"),n===200);
    assert.match(live.hand(n,"metric"),/metric/);
    assert.doesNotMatch(live.hand(n,"metric"),/<details/);
  }
  p.analysis[0].perspective="original";
  assert.match(live.quick(p,[item],item),/原局视角/);
  p._legacyScores=true;
  assert.equal(live.quick(p,[item],item),"");
  assert.equal(live.delay(false,null,0),450);
  assert.equal(live.delay(true,null,0),90);
  assert.equal(live.delay(true,[2,200],1),450);
});
test("non-interactive comparisons reveal only at 50 and open fully at 200",()=>{
  for(const n of [0,1,49,NaN])assert.doesNotMatch(precision.stage(n,"private"),/private/);
  for(const n of [50,100,199]){
    const html=precision.stage(n,"private");
    assert.match(html,/^<details /);
    assert.doesNotMatch(html,/ open/);
    assert.match(html,/private/);
  }
  assert.equal(precision.stage(200,"done"),"done");
});
test("weak topics use the verified rolling catalog even with missing replays",async()=>{
  const h=require("../static/js/training.js"),ctx=h.session();
  const id="a-12-catalog",scopes=[{room:"玉南",kind:"rolling",id},{room:"玉南",kind:"local",id:"a-12-local"}];
  const scenes=Object.fromEntries(h.skills.map(k=>[k,{first:{n:1}}]));
  global.fetch=async(url,o)=>({ok:true,json:async()=>({course:true,scope:id,scopes,window:JSON.parse(o.body).window,total:{ready:198,scenes}})});
  const d=await h.report(ctx);
  assert.equal(ctx.scope,id);
  assert.equal(d.total.ready,198);
});
