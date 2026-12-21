// Production puzzle handlers with a mock replay request, browser clock and storage.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const key = "miao_practice_book_v1";
function setup(storage = new Map(), date = "2026-12-17") {
  let today = date;
  class Clock extends Date {
    constructor() { super(today + "T23:59:59"); }
    static now() { return new Clock().getTime(); }
  }
  const nodes = {modeSeg:{dataset:{idx:"0"}}};
  const ui = vm.createContext({
    document:{
      getElementById(id) {return nodes[id] ??= {style:{},classList:{remove(){},add(){}}};},
      addEventListener(){},
    },
    localStorage:{
      getItem:k=>storage.get(k), setItem:(k,v)=>storage.set(k,v), removeItem:k=>storage.delete(k),
    },
    window:{addEventListener(){}}, activeTab:"puzzle", confirm:()=>true, console, Date:Clock,
  });
  const run = s => vm.runInContext(s,ui);
  for (const file of ["table","puzzle","paipu_lib","practice_book","app"]) {
    const source = fs.readFileSync(path.join(__dirname,"../static/js",file+".js"),"utf8");
    run(source.split('mountTableStage("playTableWrap"')[0]);
  }
  run("renderSharedTable=showToast=()=>{}; refreshPaipuLibrary=async()=>{};");
  function make(seed,mode=4) {
    const actions = [0,1,2,3,4,5].map((i)=>({
      action_idx:i, q:-i/2, label:"切 "+(i+1)+"m", letter:"ABCDEF"[i],
      mjai_type:"dahai", pai:(i+1)+"m", is_best:!i,
    }));
    const empty = [[],[],[],[]];
    return {
      puzzle_id:"q"+seed, mode:mode ? "single" : "free", model_tag:"Miai C 2612",
      score_version:"miai-c-2612-policy-1", turn:8, stage:"all", stage_cn:"综合随机",
      replay:{seed,steps:[{"0":3}],pov_seat:0,game_mode:"4p-red-half",ruleset:"mjsoul"},
      requested_num_choices:mode, ranked:actions.slice(0,mode||4), options:actions.slice(0,mode||4),
      all_legal:actions, hidden_hands:[["P"],["E"],["S"],["W"]], ron_tiles:["2m"],
      board:{
        oya:0,scores:[25000,25000,25000,25000],round_label:"南2局",
        seat_winds:["东","南","西","北"],names:["a","b","c","d"],riichi_declared:[false,false,false,false],
        discards:[[{pai:(seed%9+1)+"p"}],[],[],[]], melds:empty, human_hand:["1m","2m","3m","4m","5m","6m"],
        opp_hand_counts:[13,13,13,13],dora_markers:["5s"],live_left:70-seed%65,
      },
    };
  }
  ui.fetch=async(url,req)=>{
    const request = JSON.parse(req.body);
    if (url==="/api/paipu/save") {
      ui.saved=request.payload;
      return {ok:true,json:async()=>({entry:{title:"fixture"}})};
    }
    assert.equal(url,"/api/import_as_puzzle");
    ui.request=request;
    return {ok:true,json:async()=>make(request.seed,request.max_choices)};
  };
  function init(seed=1,mode=4) {
    ui.question=make(seed,mode);
    run("pzData=question;resetPuzzlePicks();pushPuzzleToHistory()");
    return ui.question;
  }
  const read=()=>JSON.parse(storage.get(key)||"[]");
  async function action(type,id) {
    run("PracticeBook.render(true)");
    await nodes.pzBookEntry.onclick({
      stopPropagation(){},
      target:{closest:()=>({dataset:{pb:type},closest:()=>({dataset:{pbId:id}})})},
    });
  }
  return {ui,run,make,init,nodes,storage,read,action,advance:d=>{today=d;}};
}

test("blind local saves and user exports contain no grades or hands, loading alone is harmless", async()=>{
  const {ui,run,init,read}=setup();
  const original=init();
  await ui.saveCurrentToLibrary();
  for (const data of [ui.saved,ui.buildCurrentExportPayload(true).payload]) {
    assert.ok(data.blind);
    assert.equal(data.replay.seed,1);
    for (const prop of ["hidden_hands","ron_tiles","majsoul_meta","match_results","diagnoses",
      "comparison","mortal_options","user_choice","ranked_keys"]) assert.ok(!(prop in data),prop);
  }
  await ui.applyImportedJson(ui.saved);
  assert.equal(ui.request.max_choices,4);
  ui.prevPuzzle();
  assert.equal(run("pzData"),original);
  ui.answerPuzzle("B");
  assert.equal(run("puzzlePractice.length"),1);
  assert.equal(read().length,1);
  assert.equal(ui.buildCurrentExportPayload(true).payload.user_choice.label,"切 2m");
  assert.ok(ui.buildCurrentExportPayload(true).payload.mortal_options[0].is_best);
});

test("exposed copies disqualify unanswered originals across reload, tabs, navigation and modes",async()=>{
  for(const exposure of ["button","hidden","free","legacy","other tab"]) {
    const {ui,run,init,read,storage}=setup();
    const original=init(9);
    const blind=ui.buildCurrentExportPayload().payload;
    if (exposure==="other tab") {
      const second=setup(storage);
      await second.ui.applyImportedJson(blind);
      second.ui.answerPuzzle("A");
    } else {
      if (exposure==="legacy") {
        run("pzRevealed=true");
        const raw=ui.buildCurrentExportPayload().payload;
        run("pzRevealed=false");
        delete raw.replay;
        await ui.applyImportedJson(raw);
      } else {
        if(exposure==="free")blind.requested_num_choices=0;
        await ui.applyImportedJson(blind);
      }
      if (exposure==="hidden") ui.togglePuzzleHiddenHands();
      else if (exposure==="free") ui.answerFreeAction(1);
      else ui.answerPuzzle("A");
      ui.prevPuzzle();
      assert.equal(run("pzData"),original);
    }
    ui.answerPuzzle("B");
    assert.equal(original.assisted,true,exposure);
    assert.equal(run("puzzlePractice.length"),0);
    assert.equal(read().length,0);
    init(10);
    ui.answerPuzzle("A");
    assert.equal(run("puzzlePractice.length"),1);
  }
});

test("warmups, repeats, hints, imports and uniformly good decisions do not create review cards",()=>{
  const {init,read,ui}=setup();
  init(1,2);ui.answerPuzzle("B");
  init(2);ui.togglePuzzleHiddenHands();ui.answerPuzzle("D");
  init(3)._imported=true;ui.answerPuzzle("C");
  const close=init(4);
  close.options.forEach(a=>a.q=0);
  ui.answerPuzzle("A");
  init(5);ui.answerPuzzle("A");
  init(5);ui.answerPuzzle("D");
  assert.equal(read().length,0);
  init(6,0);ui.answerFreeAction(5);
  assert.equal(read().length,1);
  assert.equal(read()[0].mode,0);
  assert.equal(read()[0].gap,2.5);
});

test("independent first answer survives restart and navigation, reviews are scheduled and graded separately",async()=>{
  const first=setup();
  first.init();first.ui.answerPuzzle("D");
  for(let i=2;i<25;i++)first.init(i);
  assert.equal(first.run("pzHistory.length"),20);
  const {ui,nodes,action,run,read,advance}=setup(first.storage);
  const card=read()[0];
  assert.equal(card.choice,"切 4m");
  assert.equal(card.due,"2026-12-18");
  assert.equal(card.mode,4);
  assert.equal(card.gap,1.5);
  await action("review",card.id);
  assert.equal(ui.request.max_choices,0);
  assert.doesNotMatch(nodes.pzBookStrip.innerHTML,/切 4m|恶手/);
  ui.answerFreeAction(0);
  assert.match(nodes.pzBookStrip.innerHTML,/切 4m.*1.500/);
  assert.deepEqual(read()[0],card,"early reviews do not move the due date");
  advance("2026-12-18");
  await action("review",card.id);
  ui.answerFreeAction(0);
  assert.equal(read()[0].attempts,1);
  assert.equal(read()[0].good,1);
  assert.equal(read()[0].due,"2026-12-21");
  await action("review",card.id);
  ui.answerFreeAction(3);
  assert.equal(read()[0].attempts,1);
  advance("2026-12-21");
  await action("review",card.id);
  ui.togglePuzzleHiddenHands();ui.answerFreeAction(0);
  assert.equal(read()[0].attempts,1);
  assert.equal(read()[0].due,"2026-12-22");
  advance("2026-12-22");
  await action("review",card.id);
  ui.answerFreeAction(4);
  assert.equal(read()[0].streak,0);
  assert.equal(read()[0].attempts,2);
  assert.equal(read()[0].due,"2026-12-23");
  assert.equal(read()[0].choice,card.choice);
  assert.equal(run("puzzlePractice.length"),1);
  assert.equal(run("winPractice.length"),0);
});

test("wrong card or version, local storage failure and clear cancellation preserve existing progress",async()=>{
  const {init,make,read,action,ui,run,storage,nodes}=setup();
  init(8);ui.answerPuzzle("D");
  const card=read()[0];
  ui.card=card;
  ui.other=make(9,0);
  assert.throws(()=>run("PracticeBook.attach(other,card)"),/评分版本/);
  ui.other=make(8,0);ui.other.score_version="old";
  assert.throws(()=>run("PracticeBook.attach(other,card)"),/评分版本/);
  const setter=ui.localStorage.setItem;
  ui.localStorage.setItem=(k,v)=>{if(k===key)throw Error("full");setter(k,v);};
  init(10);ui.answerPuzzle("D");
  assert.match(nodes.pzBookStrip.innerHTML,/未能保存/);
  assert.deepEqual(read(),[card]);
  ui.localStorage.setItem=setter;
  init(11);ui.answerPuzzle("D");
  ui.confirm=()=>false;
  await action("clear");
  assert.equal(read().length,2);
  ui.confirm=()=>true;
  await action("delete",card.id);
  assert.equal(read().length,1);
  await action("clear");
  assert.equal(storage.has(key),false);
  assert.equal(run("puzzlePractice.length"),3);
});

test("viewing an imported solution before a due review counts as help for that day only",async()=>{
  const {ui,init,read,action,advance}=setup();
  init(1);
  const copy=ui.buildCurrentExportPayload().payload;
  ui.answerPuzzle("C");
  const card=read()[0];
  advance("2026-12-18");
  await ui.applyImportedJson(copy);
  ui.answerPuzzle("A");
  await action("review",card.id);
  ui.answerFreeAction(0);
  assert.equal(read()[0].attempts,0);
  assert.equal(read()[0].grade,"helped");
  assert.equal(read()[0].due,"2026-12-19");
  advance("2026-12-19");
  await action("review",card.id);
  ui.answerFreeAction(0);
  assert.equal(read()[0].attempts,1);
  assert.equal(read()[0].good,1);
});

test("downloads stay blind even on second-generation copies and explicit walls require an answer",async()=>{
  const {ui,init,run}=setup();
  const original=init(55);
  const first=ui.buildCurrentExportPayload().payload;
  await ui.applyImportedJson(first);
  const copy=ui.buildCurrentExportPayload().payload;
  assert.equal(copy.blind,true);
  assert.equal(copy.hidden_hands,undefined);
  ui.prevPuzzle();
  assert.equal(run("pzData"),original);
  original.replay.init_state={wall:[1,2,3]};
  assert.equal(ui.buildCurrentExportPayload(true),null);
  ui.answerPuzzle("A");
  assert.equal(ui.buildCurrentExportPayload(true).payload.replay.init_state.wall.length,3);
});

test("a four-button replay retains extra post-answer rollouts across repeated exports",async()=>{
  const {init,ui,run}=setup();
  const q=init();
  q.ranked=q.all_legal;
  q.options=[q.ranked[0],q.ranked[1],q.ranked[3],q.ranked[5]];
  q.options.forEach((opt,i)=>opt.letter="ABCD"[i]);
  q.ranked[5].is_actual=true;
  for(let i=0;i<2;i++){
    ui.answerPuzzle("C");
    const data=ui.buildCurrentExportPayload(true).payload;
    assert.equal(data.mortal_options.length,4);
    assert.equal(data.comparison.extra_options.length,2);
    await ui.applyImportedJson(JSON.parse(JSON.stringify(data)));
    assert.deepEqual(Array.from(run("pzData.options"),c=>c.action_idx),[0,1,3,5]);
    assert.deepEqual(Array.from(run("pzData.ranked"),c=>c.action_idx),[0,1,2,3,4,5]);
    assert.equal(run("pzData.ranked[5].is_actual"),true);
  }
});
