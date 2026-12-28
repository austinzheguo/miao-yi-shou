// Use the production handlers with a local in-memory UI and no backend.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");

function setup() {
  const storage = new Map();
  const nodes = {modeSeg: {dataset:{idx:"0"}}};
  const ui = vm.createContext({
    window:{addEventListener(){}}, activeTab:"puzzle", gState:null, busy:false,
    document:{
      addEventListener(type, cb) { if (type === "keydown") this.key = cb; },
      getElementById(id) { return nodes[id] ??= {style:{}}; },
    },
    localStorage:{
      getItem: k=>storage.get(k), setItem:(k,v)=>storage.set(k,v), removeItem:k=>storage.delete(k),
    },
    confirm:()=>true, showToast() {}, alert() {}, clearBotTimer() {}, afterStateUpdate() {},
    fetch:async()=>({ok:true, json:async()=>({state_token:"mock:1"})}), console,
  });
  const run = s=>vm.runInContext(s,ui);
  for (const file of ["table.js","play.js","puzzle.js","paipu_lib.js","app.js"]) {
    const src=fs.readFileSync(path.join(__dirname,"../static/js",file),"utf8");
    run(src.split('mountTableStage("playTableWrap"')[0]);
  }
  run("render=afterStateUpdate=renderSharedTable=()=>{}; switchTab=tab=>{activeTab=tab}; showToast=()=>{}");
  const init=(types,gaps,seed,extra={})=>{
    const options=types.map((t,i)=>({
      action_idx:i, mjai_type:t, label:t, q:-gaps[i], letter:"ABCD"[i],
    }));
    ui.question={
      replay:{seed}, mode:"single", requested_num_choices:4, stage:"avoid_four",
      ranked:options, options, all_legal:options,
      board:{round_label:"南4局",human_hand:[],riichi_declared:[false,false,false,false]},
      ...extra,
    };
    run("activeTab='puzzle'; pzData=question; resetPuzzlePicks()");
    return ui.question;
  };
  return {ui,init,run,nodes,storage};
}

test("original policy weights replace four discard letters after answering", () => {
  const {run,init,ui,nodes}=setup();
  run(fs.readFileSync(path.join(__dirname,"../static/js/teacher.js"),"utf8"));
  const puzzle=init(Array(7).fill("dahai"),[0,.5,1,2,3,4,5],9);
  puzzle.board.human_hand=["2m","2m","5pr","5p","7s","2p","9s","2m"];
  puzzle.board.has_drawn_gap=true;
  const tiles=["2m","7s","5pr","5p","2p","9s","2m"];
  const probs=[.6,.2,.00998,.00002,.09,null,.1];
  puzzle.all_legal.forEach((o,i)=>Object.assign(o,{
    pai:tiles[i],label:"切"+tiles[i],miai_prob:probs[i],is_actual:i===4,
  }));
  puzzle.all_legal[6].mjai_type="reach";
  puzzle.options=puzzle.all_legal.slice(0,4).map(o=>({...o}));
  puzzle.options[0].miai_prob=undefined;
  const hand=()=>nodes.pzHumanHand.innerHTML;
  ui.renderPuzzle();
  assert.doesNotMatch(hand(),/pz-choice-weight|60%/);
  ui.answerPuzzle("B");
  assert.equal(hand().match(/pz-choice-weight/g).length,4);
  assert.match(hand(),/lead">60%/);
  assert.match(hand(),/20%<\/span>[^<]*<[^>]*hint-pick/);
  assert.equal(hand().match(/hint-pick/g).length,1);
  assert.match(hand(),/&lt;1%.*&lt;1%/s);
  assert.doesNotMatch(hand(),/tile-opt-tag|★|≈|mine|raised|<b>/);
  assert.doesNotMatch(hand(),/>9%|>10%/);
  assert.doesNotMatch(nodes.pzActionBar.innerHTML,/权重|百分点/);
  run("resetPuzzlePicks(); renderPuzzle()");
  assert.doesNotMatch(hand(),/pz-choice-weight/);
  for (const letter of "ABCD") assert.ok(hand().includes('class="tile-opt-tag">'+letter+'</span>'));
  ui.answerPuzzle("A");
  assert.match(hand(),/lead">60%<\/span>[^<]*<[^>]*hint-pick/);
  run("resetPuzzlePicks(); renderPuzzle()");
  const labels=()=>Array.from(hand().matchAll(/class="pz-choice-weight[^"]*">([^<]+)/g),m=>m[1]);
  for (const [probs,expected] of [
    [[.943,.016,.039,0],["94%","4%","&lt;1%","2%"]],
    [[1,.00996,.01,.015],["100%","1%","2%","&lt;1%"]],
    [[null,undefined,NaN,-1],[]],
  ]) {
    probs.forEach((p,i)=>puzzle.all_legal[i].miai_prob=p);
    ui.answerPuzzle("B");
    assert.deepEqual(labels(),expected);
    assert.match(hand(),/hint-pick pz-choice-picked/);
    run("resetPuzzlePicks(); renderPuzzle()");
  }
  probs.forEach((p,i)=>puzzle.all_legal[i].miai_prob=p);
  puzzle.options[2]={...puzzle.all_legal[6],letter:"C"};
  puzzle.options[3]={...puzzle.all_legal[5],letter:"D"};
  ui.answerPuzzle("C");
  assert.equal(hand().match(/pz-choice-weight/g).length,2);
  assert.doesNotMatch(hand(),/tile-opt-tag|hint-pick|>10%/);
  run("resetPuzzlePicks(); pzData.mode='free'; renderPuzzle()");
  ui.answerFreeAction(0);
  assert.doesNotMatch(hand(),/pz-choice-weight|60%/);
});

test("practice separately tracks win decisions and ignores warmups, repeats and uniformly good choices", () => {
  const {run,init,ui,nodes}=setup();
  init(["none","pon"],[0,.32],1);
  ui.answerPuzzle("B");
  assert.equal(run("puzzlePractice.length"),0);
  assert.match(nodes.pzAnswerPanel.innerHTML,/所有可选动作/);
  init(["none","pon"],[0,1],2);
  ui.answerPuzzle("B");
  assert.equal(run("summarizePractice(puzzlePractice).score"),50);
  init(["hora","none"],[0,104],2);
  ui.answerPuzzle("B");
  assert.match(nodes.pzAnswerPanel.innerHTML,/同局已计分/);
  init(["none","hora"],[0,100],3);
  ui.renderPuzzle();
  assert.match(nodes.pzAnswerPanel.innerHTML,/和牌取舍 · 单列统计/);
  ui.answerPuzzle("B");
  assert.match(nodes.pzAnswerPanel.innerHTML,/独立统计/);
  assert.equal(run("summarizePractice(winPractice).score"),1);
  assert.equal(run("summarizePractice(puzzlePractice).score"),50);
  init(["none","hora"],[0,82],4,{requested_num_choices:2});
  ui.answerPuzzle("A");
  assert.equal(run("loadPuzzleHistory(PZ_WIN_STATS_KEY).length"),1);
  assert.equal(run("loadPuzzleHistory().length"),1);
  ui.resetPuzzleStats();
  assert.equal(run("loadPuzzleHistory(PZ_WIN_STATS_KEY).length + loadPuzzleHistory().length"),0);
});

test("the last fifty ordinary questions and the last fifty win choices roll independently", () => {
  const {run,init,ui}=setup();
  for (let i=0;i<52;i++) {
    init(["dahai","dahai"],[0,1],2*i);
    ui.recordPuzzleAnswer(.3);
    init(["none","hora"],[0,100],2*i+1);
    ui.recordPuzzleAnswer(100);
  }
  assert.equal(run("loadPuzzleHistory().length"),50);
  assert.equal(run("loadPuzzleHistory(PZ_WIN_STATS_KEY).length"),50);
  assert.equal(run("puzzlePractice[0].hand"),4);
  assert.equal(run("winPractice[0].hand"),5);
  ui.confirm=()=>false;
  ui.resetPuzzleStats();
  assert.equal(run("puzzlePractice.length+winPractice.length"),100);
});

test("practice includes free-only choices and preserves older records without inventing classifications", () => {
  const {run,init,ui,nodes}=setup();
  run("puzzlePractice=[{modeN:4,qLoss:0.1}]");
  const q=init(["dahai","dahai","reach"],[0,.15,1.7],35,{mode:"free"});
  q.options=q.ranked=q.all_legal.slice(0,2);
  ui.answerFreeAction(2);
  assert.equal(run("puzzlePractice.length"),2);
  assert.equal(run("puzzlePractice[1].topic"),"riichi");
  assert.equal(run("puzzlePractice[1].multiple && puzzlePractice[1].hasBad"),true);
  assert.match(nodes.pzStageStats.innerHTML,/立直判断/);
  assert.match(nodes.pzStageStats.innerHTML,/多种妙手/);
  assert.match(nodes.pzStageStats.innerHTML,/旧题缺少分组信息/);
  assert.match(nodes.pzStageStats.innerHTML,/自由切/);
  const pressure=init(["dahai","dahai"],[0,.7],36);
  pressure.board.riichi_declared[3]=true;
  ui.answerPuzzle("A");
  assert.equal(run("puzzlePractice[2].topic"),"pressure");
  assert.equal(run("puzzlePractice[2].hasBad"),false);
});

test("a successful pre-answer takeover disqualifies that question, not failed or later takeovers", async () => {
  const {run,init,ui,nodes}=setup();
  const target=init(["none","pon"],[0,1],6);
  await ui.takeOverPuzzleInPlay();
  assert.equal(target.assisted,true);
  run("activeTab='puzzle'");
  ui.answerPuzzle("A");
  assert.match(nodes.pzAnswerPanel.innerHTML,/已接管/);
  assert.equal(run("puzzlePractice.length"),0);
  const next=init(["none","pon"],[0,1],7);
  ui.answerPuzzle("A");
  await ui.takeOverPuzzleInPlay();
  assert.ok(!next.assisted);
  assert.equal(run("puzzlePractice.length"),1);
  const failed=init(["none","pon"],[0,1],8);
  ui.fetch=async()=>({ok:false,text:async()=>"offline"});
  ui.console={error(){}};
  await ui.takeOverPuzzleInPlay();
  assert.ok(!failed.assisted);
  ui.answerPuzzle("B");
  assert.equal(run("puzzlePractice.length"),2);
});

test("loading a matching save into play protects unanswered history without touching other hands", async () => {
  const {run,init,ui}=setup();
  const previous=init(["none","pon"],[0,1],40);
  run("pzHistory.push({data:pzData, revealed:false})");
  const current=init(["none","pon"],[0,1],41);
  await ui.applyImportedJson({replay:{seed:40}},"play");
  assert.equal(previous.assisted,true);
  assert.ok(!current.assisted);
  run("activeTab='puzzle'");
  ui.answerPuzzle("A");
  assert.equal(run("puzzlePractice.length"),1);
});

test("replay conversion locks the old answer, then treats the converted position as imported", async () => {
  const {run,init,ui,nodes}=setup();
  const old=init(["none","chi"],[0,1],5);
  run("pushPuzzleToHistory()");
  let release;
  ui.fetch=()=>new Promise(resolve=>{release=resolve;});
  const pending=ui.applyImportedJson({replay:{seed:6}},"puzzle");
  assert.equal(run("pzLoading"),true);
  for (const id of ["genPuzzleBtn","prevPzBtn","takeOverPzBtn"]) assert.equal(nodes[id].disabled,true);
  ui.document.key({key:"1",preventDefault(){}});
  ui.answerPuzzle("B");
  assert.equal(run("pzRevealed"),false);
  assert.equal(run("puzzlePractice.length"),0);
  release({ok:true,json:async()=>({...old,replay:{seed:6}})});
  await pending;
  assert.equal(run("pzLoading"),false);
  assert.equal(run("pzData._imported"),true);
  for (const id of ["genPuzzleBtn","prevPzBtn","takeOverPzBtn"]) assert.equal(nodes[id].disabled,false);
  ui.answerPuzzle("A");
  assert.equal(run("puzzlePractice.length"),0);
  ui.prevPuzzle();
  assert.equal(run("pzData"),old);
  assert.equal(run("pzRevealed"),false);
  ui.answerPuzzle("A");
  assert.equal(run("puzzlePractice.length"),1);
});

test("failed replay conversion restores the old queue and stale failures leave the new request alone", async () => {
  const {run,init,ui,nodes}=setup();
  const old=init(["none","chi"],[0,1],11,{_imported:true});
  run('msJob={job_id:"first",items:[{},{}]}; msJobIdx=1; pushPuzzleToHistory(msJob,1)');
  ui.fetch=async()=>({ok:false,text:async()=>"bad replay"});
  await assert.rejects(ui.applyImportedJson({replay:{seed:12}},"puzzle"),/bad replay/);
  assert.equal(run("pzLoading"),false);
  assert.equal(run("pzData"),old);
  assert.equal(run("msJob.job_id"),"first");
  assert.equal(run("msJobIdx"),1);
  assert.match(nodes.msQueueBar.innerHTML,/2\/2/);
  const requests=[];
  ui.fetch=()=>new Promise(resolve=>requests.push(resolve));
  const slow=ui.applyImportedJson({replay:{seed:13}},"puzzle");
  const latest=ui.applyImportedJson({replay:{seed:14}},"puzzle");
  requests[0]({ok:false,text:async()=>"late error"});
  await slow;
  assert.equal(run("pzLoading"),true);
  assert.equal(nodes.genPuzzleBtn.disabled,true);
  requests[1]({ok:true,json:async()=>({...old,replay:{seed:14}})});
  await latest;
  assert.equal(run("pzData.replay.seed"),14);
  assert.equal(run("pzLoading"),false);
  assert.equal(run("pzHistory.length"),2);
});

test("only the newest saved entry may start a queue, including mixed file and replay opens", async () => {
  for (const fileFirst of [false,true]) {
    const {run,init,ui}=setup();
    const old=init(["none","chi"],[0,1],20);
    run("_applyDockModeUi=()=>{}; requestAnimationFrame=()=>{}; pushPuzzleToHistory()");
    let release;
    const slow=new Promise(resolve=>{release=resolve;});
    const response=json=>({ok:true,json:async()=>json});
    const opened=[];
    ui.fetch=async(url,opts)=>{
      if (url==="/api/paipu/file/old") return slow;
      if (url==="/api/paipu/open_majsoul") {
        const id=JSON.parse(opts.body).entry_id;
        return id==="old" ? slow : response({job_id:id,items:[{}]});
      }
      if (url==="/api/majsoul_load_turn") {
        const id=JSON.parse(opts.body).job_id;
        opened.push(id);
        return response({...old,majsoul_meta:{job_id:id},_imported:true});
      }
      throw new Error("unexpected request "+url);
    };
    const pending=fileFirst ? ui.openSavedDojoEntry("old","play") : ui.openSavedMajsoulEntry("old","mistakes");
    await ui.openSavedMajsoulEntry("new","mistakes");
    assert.equal(run("msJob.job_id"),"new");
    release(response(fileFirst ? {payload:{replay:{seed:10}}} : {job_id:"old",items:[{}]}));
    await pending;
    assert.equal(run("activeTab"),"puzzle");
    assert.equal(run("msJob.job_id"),"new");
    assert.deepEqual(opened,["new"]);
  }
});

test("saved open tickets expire after navigation or another puzzle generation", () => {
  const {run,init,ui}=setup();
  init(["none","chi"],[0,1],21);
  run("pushPuzzleToHistory()");
  for (const navigate of [()=>ui.onMainModeChange("play"),()=>ui.restorePuzzleFromHistory(0),()=>ui.exitMajsoulQueue(true)]) {
    const ticket=ui.beginSavedPuzzleOpen();
    assert.equal(ui.savedPuzzleOpenCurrent(ticket),true);
    navigate();
    assert.equal(ui.savedPuzzleOpenCurrent(ticket),false);
  }
});

test("background puzzle or live play cannot consume library keys", () => {
  const {run,init,ui,nodes}=setup();
  init(["none","pon"],[0,1],10);
  const key=(key,extra={})=>ui.document.key({
    key, preventDefault(){ assert.fail("intercepted "+key); }, ...extra,
  });
  nodes.modeSeg.dataset.idx="2";
  key("1"); key("a");
  ui.answerPuzzle("A");
  run("pzData.mode='free'");
  ui.answerFreeAction(0);
  run("pzData.mode='single'");
  assert.equal(run("pzRevealed"),false);
  run("pzRevealed=true");
  key("Enter"); key(" ");
  run("activeTab='play'; gState={legal_actions:[{kind:'pass',idx:0}]}");
  key("Escape");
  run("activeTab='puzzle'; pzRevealed=false");
  nodes.modeSeg.dataset.idx="0";
  key("A",{ctrlKey:true});
  key("1",{repeat:true});
  key("b",{isComposing:true});
  ui.document.querySelector=()=>({className:"play-cfg-pop show"});
  key("1");
  ui.document.querySelector=()=>null;
  ui.document.key({key:"1",preventDefault(){}});
  assert.equal(run("puzzlePractice.length"),1);
});

test("lost takeover response counts as assistance only for a confirmed replacement", async () => {
  for (const confirmed of [true, false]) {
    const {run,init,ui}=setup();
    const target=init(["none","pon"],[0,1],6);
    run('gState={state_token:"old:4",replay:{seed:100}}');
    const calls=[];
    ui.fetch=async url=>{
      calls.push(url);
      if (url==="/api/import_game") throw new Error("lost");
      return {ok:true,json:async()=>({state_token:"new:0",replay:{seed:6,steps:confirmed?[]:[{"0":2}]}})};
    };
    await ui.takeOverPuzzleInPlay();
    assert.equal(!!target.assisted,confirmed);
    assert.deepEqual(calls,["/api/import_game","/api/state"]);
    run("activeTab='puzzle'");
    ui.answerPuzzle("B");
    assert.equal(run("puzzlePractice.length"),confirmed ? 0 : 1);
  }
});
