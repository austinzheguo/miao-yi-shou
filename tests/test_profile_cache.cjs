const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const src = fs.readFileSync(path.join(__dirname,"../static/js/coach.js"),"utf8");
const tick = () => new Promise(resolve=>setImmediate(resolve));
const ok = data=>({ok:true,json:async()=>data});
const failure = {ok:false,status:409,json:async()=>({detail:"原局已变更"})};
const summary = entry_id=>({entry_id,stats:[],due:[],late:0,late_hands:0,
  items:[{hand:0,code:"shape",label:"牌型",topic:"discard",key:entry_id,gap:1}]});

function setup(handle){
  const calls=[],nodes={};
  const el=name=>nodes[name]??={
    classList:{toggle(){}},showModal(){this.open=true;},close(){this.open=false;},querySelector:el
  };
  const scope=vm.createContext({
    AbortController,setTimeout:(fn,n)=>setTimeout(fn,n).unref(),clearTimeout,paipuHtml:String,
    document:{getElementById:el},window:{addEventListener(){}},
    CoachRollout:{stop(){}},StudyPlan:{labels:{discard:"切牌"}},
    mountTableStage(){},initHandHoverHighlight(){},
    fetch:async (url,options)=>{
      const request={path:url.split("/").at(-1),data:JSON.parse(options.body),signal:options.signal};
      calls.push(request);
      return handle(request);
    }
  });
  const coach=vm.runInContext(src+"\nCoachTraining",scope);
  const click=ct=>el("coachDialog").onclick({target:{closest:()=>({dataset:{ct},hasAttribute:()=>false})}});
  return {calls,coach,click,el,body:el("coachBody"),foot:el("coachFoot")};
}

test("a fixed batch of 200 warm replays opens in one read, without duplicates",async()=>{
  const ids=Array.from({length:200},(_,i)=>String(i));
  const {calls,coach,body}=setup(({data})=>ok({profiles:data.entry_ids.slice().reverse().map(summary)}));
  await coach.open({ids:[...ids,ids.at(-1)]});
  assert.equal(calls.length,1);
  assert.equal(calls[0].path,"profiles");
  assert.deepEqual(calls[0].data.entry_ids,ids);
  assert.match(body.innerHTML,/200 场 · 200 次恶手/);
  assert.match(body.innerHTML,/复用 200 场本机诊断/);
});

test("read a partial diagnosis and resume only the missing games after a late response",async()=>{
  let resolve, cached=["B"];
  const {calls,coach,click,body,foot}=setup(({path,data})=>{
    if(path==="profiles")return ok({profiles:cached.map(summary)});
    if(data.entry_id==="A")return new Promise(r=>{resolve=r;});
    return ok(summary(data.entry_id));
  });
  const pending=coach.open({ids:["A","B","C"]});
  await tick();
  assert.match(foot.innerHTML,/先看已完成/);
  click("partial");
  assert.equal(calls.at(-1).signal.aborted,true);
  assert.match(body.innerHTML,/1 场 · 1 次恶手/);
  assert.match(foot.innerHTML,/继续分析/);
  const initial=body.innerHTML;
  resolve(ok(summary("A")));
  await pending;
  assert.equal(body.innerHTML,initial);
  cached=["A","B"];
  await click("refresh");
  assert.deepEqual(calls.filter(c=>c.path==="profile").map(c=>c.data.entry_id),["A","C"]);
  assert.match(body.innerHTML,/3 场 · 3 次恶手/);
  assert.match(body.innerHTML,/复用 2 场本机诊断/);
});

test("batch failure falls back to isolated reads, with a bounded list of errors",async()=>{
  const {coach,calls,body,foot}=setup(({data})=>data.entry_id==="last"?ok(summary("last")):failure);
  await coach.open({ids:["A","B","C","D","last"]});
  assert.equal(calls.length,6);
  assert.match(body.innerHTML,/1 场 · 1 次恶手/);
  assert.match(body.innerHTML,/共 4 场未能核对/);
  assert.equal(body.innerHTML.match(/原局已变更/g).length,3);
  assert.match(foot.innerHTML,/重试未完成场次/);
});

test("closing during a warm page read never schedules cold work",async()=>{
  let resolve;
  const {coach,calls,click,el}=setup(()=>new Promise(r=>{resolve=r;}));
  const pending=coach.open({ids:["A","B"]});
  click("close");
  assert.equal(calls.at(-1).signal.aborted,true);
  resolve(ok({profiles:[]}));
  await pending;
  assert.equal(calls.length,1);
  assert.equal(el("coachDialog").open,false);
});
