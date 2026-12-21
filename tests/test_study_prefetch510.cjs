// Dispatch the real delayed preparation without a browser or network.
const test=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm"), fs=require("node:fs"), path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../static/js/study.js"),"utf8");

function fixture(){
  const timers=new Map(), calls=[];
  const env={
    StudyPlan:{labels:{}},AbortController,
    msJob:{study:true,items:["first","second","third"].map(key=>({entry_id:"game",key}))},
    msJobIdx:0,pzData:null,pzLoading:false,
    stopPuzzlePoll(){},stopDeepRolloutPoll(){},
    setTimeout(fn,ms){timers.set(ms,fn);return ms;},
    clearTimeout(id){timers.delete(id);},
    async fetch(url,{body,signal}){
      const data=JSON.parse(body);
      calls.push({url,data,signal});
      if(url.endsWith("/prepare"))throw Error("preparation unavailable");
      return {ok:true,json:async()=>({mode:"free",study_token:"ticket-"+data.key})};
    }
  };
  const desk=vm.runInNewContext(source+"\nReviewDesk",env);
  async function show(index){
    env.msJobIdx=index;
    const item=env.msJob.items[index];
    return env.pzData=item.saved=await desk.load(item);
  }
  return {env,desk,show,calls,timers};
}

test("prepare only the very next item and keep the regular load after a failed prefetch",async()=>{
  const {env,calls,show,timers}=fixture();
  const first=await show(0);
  assert.equal(calls.length,1);
  timers.get(250)();
  const prefetched=calls[1];
  assert.equal(prefetched.url,"/api/study/prepare");
  assert.deepEqual(prefetched.data,{entry_id:"game",key:"second"});
  assert.equal(env.msJob.items[1].saved,undefined);
  assert.equal(first._study.token,"ticket-first");
  const second=await show(1);
  assert.equal(calls[2].url,"/api/study/load");
  assert.equal(second._study.token,"ticket-second");
  await show(2);
  assert.equal(timers.has(250),false);
});

test("a closed, replaced or navigated queue cannot launch a stale preparation",async()=>{
  for(const change of [
    env=>env.msJob.closed=true,
    env=>env.msJob={...env.msJob},
    env=>env.msJobIdx=1,
    env=>env.pzData=null,
    env=>env.msJob.items[1].saved={},
  ]){
    const {env,show,calls,timers}=fixture();
    await show(0);
    change(env);
    timers.get(250)();
    assert.equal(calls.length,1);
  }
  const {env,desk,show,calls,timers}=fixture();
  await show(0);
  desk.leave(env.msJob);
  assert.equal(timers.has(250),false);
  assert.equal(calls.length,1);
});
