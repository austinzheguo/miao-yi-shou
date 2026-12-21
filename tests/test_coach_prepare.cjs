const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const crypto = require("node:crypto").webcrypto;
const src = fs.readFileSync(path.join(__dirname,"../static/js/coach.js"),"utf8");
const ok = body => ({ok:true,json:async()=>body});
const tick = () => new Promise(resolve=>setImmediate(resolve));

// Use the actual dialog event handlers, including the source rotation bag.
// Stubs stand in only for the surrounding felt, result graphics and network.
async function dialog({expired=false,mode="similar",busy=false}={}) {
  const calls = [], pending = [], nodes = {}, windowEvents = {};
  let wake;
  const card = {game_mode:"4p-red-half",board:{round_label:"南4局",human_hand:["1p"],
    seat_ranks:[3,4,1,2],scores:[20000,19400,31000,29600],kyotaku:0,honba:0},
    turn:2,actions:[{mjai_type:"dahai",pai:"1p"}]};
  const round = {token:"test-token",questions:[card]};
  const item = {code:"shape",topic:"discard",label:"牌效",hand:1};
  const el = name => nodes[name]??=( {
    classList:{toggle(){}}, dataset:{}, setAttribute(){}, hasAttribute(){return false;},
    showModal(){this.open=true;},close(){this.open=false;},querySelector:el,
  });
  const c=vm.createContext({
    crypto,AbortController,setTimeout:(fn,ms)=>{
      if(ms===1500){wake=fn;return;}
      return setTimeout(fn,ms).unref();
    },clearTimeout,Q_BEST_MAX:.4,paipuHtml:String,
    document:{getElementById:el},window:{addEventListener:(name,f)=>windowEvents[name]=f},
    StudyPlan:{labels:{discard:"切牌"}},CoachRollout:{stop(){}},MoveDiagnosis:{render:()=>""},
    decisionReview:{compare:()=>null,moveName:o=>o.pai},
    mountTableStage(){},initHandHoverHighlight(){},renderSharedTable(){},
    tileHtmlForBoard:()=>"",rescaleTableStage(){},freeActionOrder:()=>[],
    fetch:async(url,options)=>{
      const path=url.split("/").at(-1);
      const body=JSON.parse(options.body);
      calls.push({path,body,signal:options.signal});
      if(path==="profile")return ok({stats:[],late:1,late_hands:1,due:[],items:[
        {...item,gap:2,key:"first"}, {...item,gap:1,key:"second"}]});
      if(path==="prepare" && busy){busy=false;return ok({busy:true,ready:false});}
      if(path==="prepare")return new Promise(resolve=>pending.push(resolve));
      if(path==="claim" && expired)return {ok:false,status:410,json:async()=>({detail:"expired"})};
      if(path==="submit")return ok({results:[{grade:"ok",chosen:0,all_legal:[{...card.actions[0],action_idx:0,q:0}]}],
        stats:[],due:[]});
      return ok(round);
    },
  });
  const coach=vm.runInContext(src+"\nCoachTraining",c);
  const click=act=>el("coachDialog").onclick({target:{closest:()=>({dataset:{ct:act},hasAttribute:()=>false})}});
  await coach.open({ids:mode==="similar"?["A"]:["A","B"]});
  await click(mode==="similar"?"train-0":"late");
  await click("pick-0");
  assert.doesNotMatch(el("coachFoot").innerHTML,/prepare/);
  await click("submit");
  assert.match(el("coachFoot").innerHTML,/预备下一组/);
  assert.equal(calls.at(-1).path,"submit");
  const resolve=()=>pending.shift()(ok({ready:true,expires_in:600}));
  return {click,calls,resolve,windowEvents,el,wake:()=>wake()};
}

test("again during preparation waits and reuses the same set without a second start",async()=>{
  const {click,calls,resolve}=await dialog();
  await click("prepare");
  const prep=calls.at(-1);
  assert.equal(prep.path,"prepare");
  assert.equal(prep.body.params.key,"second");
  const starting=click("again");
  assert.equal(calls.at(-1),prep);
  resolve();
  await starting;
  assert.equal(calls.at(-1).path,"claim");
  assert.deepEqual(calls.at(-1).body,prep.body);
  assert.equal(calls.filter(c=>c.path==="start").length,1);
});

test("cancel, stale completion and back navigation never consume a source or fetch its cards",async()=>{
  const {click,calls,resolve,el}=await dialog();
  await click("prepare");
  const first=calls.at(-1);
  await click("prepare");
  assert.ok(first.signal.aborted);
  assert.equal(calls.at(-1).path,"discard");
  await click("prepare");
  assert.deepEqual(calls.at(-1).body.params,first.body.params);
  resolve();
  await tick();
  const button=el('[data-ct="prepare"]');
  assert.equal(button.dataset.status,"pending");
  resolve();
  await tick();
  assert.equal(button.dataset.status,"ready");
  await click("back");
  assert.equal(calls.at(-1).path,"discard");
  assert.ok(!calls.some(c=>c.path==="claim"));
});

test("expired score variations fall back to normal generation for the same next source",async()=>{
  const {click,calls,resolve}=await dialog({expired:true,mode:"variation"});
  await click("prepare");
  assert.equal(calls.at(-1).body.params.entry_id,"B");
  resolve();
  await tick();
  await click("again");
  assert.deepEqual(calls.slice(-2).map(x=>x.path),["claim","start"]);
  assert.deepEqual(calls.at(-1).body,{mode:"variation",entry_id:"B"});
});

test("closing the page while again is waiting cancels without a later claim",async()=>{
  const {click,calls,resolve,windowEvents}=await dialog();
  await click("prepare");
  const starting=click("again");
  windowEvents.pagehide();
  resolve();
  await starting;
  assert.equal(calls.at(-1).path,"discard");
  assert.ok(!calls.some(x=>x.path==="claim"));
});

test("a foreground preview defers preparation without consuming the source or holding up again",async()=>{
  const {click,calls,wake,el}=await dialog({busy:true});
  await click("prepare");
  await tick();
  assert.equal(el('[data-ct="prepare"]').dataset.status,"waiting");
  await click("again");
  wake();
  await tick();
  assert.equal(calls.at(-1).path,"start");
  assert.equal(calls.at(-1).body.key,"second");
  assert.equal(calls.filter(c=>c.path==="prepare").length,1);
});

test("a busy response retries the same preparation once idle, then serves it normally",async()=>{
  const {click,calls,resolve,wake}=await dialog({busy:true});
  await click("prepare");
  await tick();
  const first=calls.at(-1);
  wake();
  await tick();
  assert.equal(calls.at(-1).path,"prepare");
  assert.deepEqual(calls.at(-1).body,first.body);
  resolve();
  await tick();
  await click("again");
  assert.equal(calls.at(-1).path,"claim");
});
