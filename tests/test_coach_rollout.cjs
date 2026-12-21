const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"), path=require("node:path"), vm=require("node:vm");
const MatchStudy=require("../static/js/match_study.js");

const view={best:{action_idx:4,label:"切五万"},other:{action_idx:45,label:"跳过"}};
const ticket=(id="deep_first",n=200)=>({analysis_id:id,n_rollouts:n,perspective:"public",horizon:"match"});
const response=(data,ok=true)=>({ok,json:async()=>data});
function data(){
  const rows=sample();
  for(const r of Object.values(rows)){
    r.n_rollouts=200;r.n_attempted=201;r.continued*=50;
    r.score_total*=50;r.adjustment_total*=50;
    r.counts=r.counts.map(n=>n*50);
    r.pairs=r.pairs.map(([a,b,n,d,s])=>[a,b,n*50,d*50,s*50]);
  }
  return rows;
}
function sample(){
  const common={perspective:"public",ruleset:"mjsoul",horizon:"match",n_rollouts:4,n_attempted:5,continued:2};
  return {
    4:{...common,action_idx:4,other_idx:45,counts:[1,0,1,2],score_total:87500,
       adjustment_total:-11,pairs:[[3,2,2,-6,20],[0,3,1,25,625],[2,2,1,0,0]]},
    45:{...common,action_idx:45,other_idx:4,counts:[0,0,3,1],score_total:69000,
        adjustment_total:-30,pairs:[[2,3,2,6,20],[3,0,1,-25,625],[2,2,1,0,0]]}
  };
}
function setup(){
  const requests=[],timers=new Set();
  const ctx=vm.createContext({
    MatchStudy,AbortSignal,decisionReview:{moveName:o=>o.label},
    paipuHtml:s=>s.replaceAll("<","&lt;"),
    start:()=>response(ticket()),
    poll:()=>response({status:"ready",data:data()}),
    fetch:async(url,opts)=>{
      requests.push({url,body:opts?.body && JSON.parse(opts.body)});
      if(url==="/api/coach/rollout")return ctx.start();
      if(url.startsWith("/api/puzzle_analysis/"))return ctx.poll();
      assert.match(url,/puzzle_cancel_analysis\?analysis_id=deep_/);
      return response({ok:true});
    },
    setTimeout:cb=>{timers.add(cb);return cb;},clearTimeout:cb=>timers.delete(cb)
  });
  const src=fs.readFileSync(path.join(__dirname,"../static/js/coach_rollout.js"),"utf8");
  const ui=vm.runInContext(src+"\nCoachRollout",ctx);
  const mount=(token="batch",position=0,v=view)=>{
    const nodes={},host={querySelector(key){
      const id=key.match(/data-cr="(\w+)"/)?.[1] || (key==="progress" ? key : "status");
      return nodes[id]??={classList:{add(){},remove(){},toggle(){}},value:"10"};
    }};
    ui.mount(host,token,position,v);
    if(nodes.run)assert.match(host.innerHTML,/固定 200 组/);
    return {nodes,host};
  };
  const tick=async()=>{const cb=timers.values().next().value;timers.delete(cb);await cb();};
  return {ctx,ui,mount,requests,timers,tick};
}

test("requires explicit submission, uses only the other action and shows paired uncertainty",async()=>{
  const {mount,requests}=setup();
  const {nodes}=mount("batch",1);
  assert.equal(requests.length,0);
  await nodes.run.onclick();
  assert.deepEqual(requests[0],{url:"/api/coach/rollout",body:{token:"batch",position:1,second:45,n:200}});
  assert.equal(requests[1].url,"/api/puzzle_analysis/deep_first");
  assert.match(nodes.result.innerHTML,/有效配对 200 组 · 排除 1 组/);
  assert.match(nodes.result.innerHTML,/50.0%.*25.0%/);
  assert.match(nodes.result.innerHTML,/首选减对照 <b>\+25.0 个百分点/);
  // 50 repeats of 100, 100, -100 and 0 percentage points.
  assert.match(nodes.result.innerHTML,/配对标准误 5.9 个百分点/);
  assert.doesNotMatch(nodes.result.innerHTML,/请勿据此断定优劣/);
  assert.equal(nodes.run.disabled,false);
  assert.equal(nodes.stop.hidden,true);
});

test("card switch before start returns cancels only the late ID",async()=>{
  const {ctx,mount,requests}=setup();
  const first=mount();
  let resolve;
  ctx.start=()=>new Promise(r=>resolve=r);
  const load=first.nodes.run.onclick();
  await first.nodes.run.onclick();
  assert.equal(requests.length,1);
  const next=mount("batch",1);
  resolve(response(ticket()));
  await load;
  assert.equal(requests.length,2);
  assert.equal(requests[1].url,"/api/puzzle_cancel_analysis?analysis_id=deep_first");
  assert.equal(next.nodes.status.textContent,"");
});

test("stopping a partial estimate restores the last complete result for exactly this pair",async()=>{
  const {ctx,mount,requests,timers,ui}=setup();
  const {nodes}=mount();
  await nodes.run.onclick();
  const saved=nodes.result.innerHTML;
  ctx.start=()=>response(ticket("deep_second",200));
  ctx.poll=()=>response({status:"partial",progress:[4,200],data:sample()});
  await nodes.run.onclick();
  assert.equal(nodes.progress.value,4);
  assert.match(nodes.result.innerHTML,/请勿据此断定优劣/);
  assert.equal(timers.size,1);
  nodes.stop.onclick();
  assert.equal(timers.size,0);
  assert.equal(requests.at(-1).url,"/api/puzzle_cancel_analysis?analysis_id=deep_second");
  assert.equal(nodes.result.innerHTML,saved);
  assert.equal(mount("batch",1).nodes.result.innerHTML,"");
  assert.equal(mount().nodes.result.innerHTML,saved);
  assert.equal(mount("fresh").nodes.result.innerHTML,"");
  ui.stop();
  assert.equal(requests.filter(r=>r.url.includes("cancel")).length,1);
});

test("retries a failed poll, ignores stale responses and never renders hidden or unpaired estimates",async()=>{
  const {ctx,mount,tick,ui,timers}=setup();
  const {nodes}=mount();
  ctx.poll=()=>response({},false);
  await nodes.run.onclick();
  ctx.poll=()=>response({status:"computing",progress:[0,10]});
  await tick();
  assert.match(nodes.status.textContent,/推演中/);
  let resolve;
  ctx.poll=()=>new Promise(r=>resolve=r);
  const delayed=tick();
  ui.stop();
  resolve(response({status:"ready",data:data()}));
  await delayed;
  assert.equal(nodes.result.innerHTML,"");
  assert.equal(timers.size,0);
  for(const change of [
    pair=>pair[4].counts[3]++,
    pair=>pair[45].other_idx=0,
    pair=>pair[4].perspective=pair[45].perspective="original",
    pair=>pair[4].n_attempted=pair[45].n_attempted=40
  ]) {
    const pair=data();
    change(pair);
    const next=mount().nodes;
    ctx.poll=()=>response({status:"ready",data:pair});
    await next.run.onclick();
    assert.equal(next.result.innerHTML,"");
    assert.match(next.status.textContent,/不完整/);
  }
});

test("a missing ID never triggers a broad cancel, and response details use textContent",async()=>{
  const {ctx,mount,requests}=setup();
  const {nodes}=mount();
  ctx.start=()=>response({detail:"<img>已过期"},false);
  await nodes.run.onclick();
  assert.equal(requests.length,1);
  assert.equal(nodes.status.textContent,"<img>已过期");
  assert.equal(nodes.run.disabled,false);
  assert.equal(nodes.result.innerHTML,"");
});
