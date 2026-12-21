const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeUi(...names) {
  const selectors = {};
  const messages = [];
  const ctx = vm.createContext({
    document: { addEventListener() {}, getElementById(id) { return selectors[id] ??= {value:"saint"}; } },
    window: { addEventListener() {} }, localStorage: {getItem: () => null},
    console, MIAI_SCORE_VERSION:"miai-c-2612-policy-1", busy: false, clearBotTimer() {}, modelTagStr: "test", showToast: m => messages.push(m),
    gState: {state_token:"abc:4",can_undo:true,pending_round_summary:{}},
    render() {}, messages, selectors,
  });
  for (const name of names) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/js", name + ".js"), "utf8"), ctx);
  }
  ctx.render = () => {};
  ctx.afterStateUpdate = async () => {};
  return ctx;
}

const response = (token,ok=true) => ({ok, json:async () => ok ? {state_token:token} : {detail:"牌面已更新"}});

test("two fast clicks or a takeover cannot race a pending move",async () => {
  const ui = makeUi("play");
  let release;
  const calls = [];
  ui.fetch = (url, opts) => {
    calls.push([url, opts.headers["X-Dojo-State"]]);
    return new Promise(resolve => {release = resolve;});
  };
  const first = ui.nextRound();
  assert.equal(ui.busy,true);
  await ui.nextRound();
  await ui.startNewGame();
  await ui.playRequest("/api/import_game",{});
  assert.deepEqual(calls,[["/api/next_round","abc:4"]]);
  release(response("abc:5"));
  assert.equal(await first,true);
  assert.equal(ui.busy,false);
  assert.equal(ui.gState.state_token,"abc:5");
  assert.equal(ui.selectors.diff1.disabled,false);
});

test("failure or lost response resyncs once without retrying a move",async () => {
  for (const reject of [true,false]) {
    const ui = makeUi("play");
    const calls = [];
    ui.fetch = async url => {
      calls.push(url);
      if (url==="/api/state") return response("abc:7");
      if (reject) throw new Error("disconnected");
      return response(null,false);
    };
    assert.equal(await ui.doAction(2),false);
    assert.deepEqual(calls,["/api/action","/api/state"]);
    assert.equal(ui.gState.state_token,"abc:7");
    assert.equal(ui.busy,false);
    assert.ok(ui.messages.length);
  }
});

test("a delayed hint cannot leak to the next hand",async () => {
  const ui = makeUi("play");
  let release;
  ui.fetch = () => new Promise(resolve => {release=resolve;});
  const hint = ui.askHint();
  ui.gState = {state_token:"abc:6"};
  release({ok:true,json:async () => ({available:true})});
  await hint;
  assert.equal(ui.gState.hint,undefined);
});

test("display paired differences only against the matching reference and sample",() => {
  const ui = makeUi("puzzle");
  const best = {action_idx:41,mean_delta:70,n_rollouts:40,perspective:"public"};
  const row = {...best,action_idx:42,mean_delta:230,paired_income:{
    reference_idx:41,n:40,mean:160,different:17,interval:[-10,330],
  }};
  const show = (r,b=best) => ui.pairedIncomeLine(r,b);
  assert.match(show(row),/\+160 点\/局.*95%.*难分高低/);
  assert.equal(show({...row,paired_income:undefined}),"");
  assert.equal(show({...row,mean_delta:200}),"");
  assert.equal(show(row,{...best,n_rollouts:41}),"");
  assert.equal(show(row,{...best,perspective:"original"}),"");
  assert.equal(show(row,{...best,action_idx:40}),"");
  for (const interval of [[1,0],[2,"<img>"],[200,400],[0,1,2]]) {
    assert.equal(show({...row,paired_income:{...row.paired_income,interval}}),"");
  }
  assert.match(show({...row,paired_income:{...row.paired_income,interval:null}}),/暂不估区间/);
});

test("a refreshed bot turn resumes after a lost move but never spins on a bot failure", async () => {
  const ui = makeUi("play");
  const calls = [];
  let resumed=0;
  ui.afterStateUpdate=async () => {resumed++;};
  ui.fetch=async url=>{
    calls.push(url);
    if(url==="/api/state")return {ok:true,json:async()=>({state_token:"abc:7",waiting_for_bots:true})};
    throw Error("lost");
  };
  assert.equal(await ui.doAction(0),false);
  assert.equal(resumed,1);
  await ui.stepBotOnce();
  assert.equal(resumed,1);
  assert.deepEqual(calls,["/api/action","/api/state","/api/step_bot","/api/state"]);
  assert.equal(vm.runInContext("playBotPaused",ui),true);
});

test("saved paired results round-trip, older full simulations keep the recalculation button",async()=>{
  const ui=vm.createContext({
    window:{addEventListener(){}},document:{addEventListener(){}, getElementById(id){
      return nodes[id] ??= {style:{},addEventListener(){}};
    }},localStorage:{getItem:()=>null,setItem(){}},activeTab:"puzzle",console,
  });
  const nodes={};
  for(const file of ["table","puzzle","paipu_lib","app"]){
    const src=fs.readFileSync(path.join(__dirname,"../static/js",file+".js"),"utf8");
    vm.runInContext(src.split('mountTableStage("playTableWrap"')[0],ui);
  }
  const run=code=>vm.runInContext(code,ui);
  run("renderSharedTable=()=>{}; showToast=()=>{}");
  const n=ui.getDeepRolloutTarget();
  const intent={n_rollouts:n,n_attempted:n,wins:3,deal_ins:1,mean_win_points:2000,mean_delta:50,
      perspective:"public",ruleset:"mjsoul",placement:{counts:[n,0,0,0]}};
  const pair={reference_idx:45,n,different:20,mean:-120,interval:[-260,20]};
  const data={model:"Miai C 2612",mode:"single",turn:4,replay:{seed:123},mortal_options:[
    {action_idx:45,mjai_type:"none",letter:"A",label:"跳过",q:1,intent},
    {action_idx:41,mjai_type:"pon",letter:"B",label:"碰",q:0.96,
      intent:{...intent,mean_delta:-70,paired_income:pair}},
  ]};
  const open=async d=>{
    await ui.applyImportedJson(d,"puzzle");
    run('pzBestPick="B";pzRevealed=true;renderPuzzle()');
    return nodes.pzAnswerPanel.innerHTML;
  };
  assert.match(await open(data),/较首选.*-120 点\/局/);
  assert.equal(nodes.pzDeepBtn.style.display,"none");
  const saved=JSON.parse(JSON.stringify(ui.buildCurrentExportPayload().payload));
  assert.deepEqual(saved.mortal_options[1].intent.paired_income,pair);
  assert.match(await open(saved),/难分高低/);
  delete saved.mortal_options[1].intent.paired_income;
  assert.doesNotMatch(await open(saved),/较首选/);
  assert.equal(nodes.pzDeepBtn.style.display,"inline-flex");
});
