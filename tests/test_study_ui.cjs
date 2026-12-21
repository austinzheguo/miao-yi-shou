// Drive the actual study, puzzle and library handlers with an isolated DOM and local requests.
const test=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm"), fs=require("node:fs"), path=require("node:path");

function element(){
  return {
    style:{},dataset:{},children:[],listeners:{},setAttribute(){},
    appendChild(child){this.children.push(child);},
    get innerHTML(){return this.html||"";},
    set innerHTML(text){this.html=text;this.children=[];},
    querySelector(selector){
      if(!this.innerHTML.includes(selector.slice(1,-1)))return null;
      return {addEventListener:(_,handler)=>this.listeners[selector]=handler};
    }
  };
}
function question(key){
  const options=[{action_idx:41,mjai_type:"pon",label:"碰",q:0,is_best:true},
                 {action_idx:45,mjai_type:"none",label:"过",q:-2,is_actual:true}];
  return {study_token:key,mode:"free",stage:"call",_imported:true,
          all_legal:options,ranked:options,options,hidden_hands:{},
          board:{round_label:"东1局",human_hand:[],riichi_declared:[false,false,false,false]},
          replay:{seed:0,pov_seat:1,steps:[],init_state:{wall:[key]}}};
}
function job(...keys){
  return {study:true,job_id:"study-"+keys[0],originalChoices:4,
          items:keys.map(key=>({entry_id:"game",key,turn:1,label:"东1局"}))};
}
const response=(value,ok=true)=>({ok,json:async()=>value});
const reject=message=>response({detail:message},false);
const accepted=key=>response({changed:true,key,row:{verdict:"ok",streak:1,due:"2026-12-14"}});

function setup(){
  const nodes={modeSeg:{dataset:{idx:"0"}}},calls=[],answers=[],timers=new Map();
  const ui=vm.createContext({
    window:{
      addEventListener(type,handler){this[type]=handler;},
      removeEventListener(type,handler){if(this[type]===handler)delete this[type];}
    },document:{
      getElementById(id){return id==="studyPanel"?(nodes.studyPanel||null):nodes[id]??=element();},
      createElement:element,addEventListener(){}
    },
    localStorage:{getItem(){},setItem(){}},console:{warn(){},error(){}},
    requestAnimationFrame(){},rescaleAllTableStages(){},activeTab:"puzzle",gState:null,
    AbortController,
    setTimeout(f,ms){timers.set(ms,f);return ms;},clearTimeout(id){timers.delete(id);},
    fetch:async(url,req)=>{
      const data=JSON.parse(req.body);
      if(url.endsWith("/load")){
        calls.push(data.key);
        return ui.load(data.key,req.signal);
      }
      assert.equal(url,"/api/study/answer");
      answers.push(data);
      return ui.save(data,req.signal);
    },
    load:key=>response(question(key)),
    save:data=>accepted(data.token),
  });
  const run=s=>vm.runInContext(s,ui);
  for(const name of ["table","puzzle","paipu_lib","study_plan","study","app"]){
    run(fs.readFileSync(path.join(__dirname,"../static/js/"+name+".js"),"utf8")
          .split('mountTableStage("playTableWrap"')[0]);
  }
  ui.readLibrary=ui.refreshPaipuLibrary;
  run("renderSharedTable=()=>{};showToast=()=>{};setPaipuLibFilter=()=>{};refreshPaipuLibrary=()=>{};"+
      "_applyDockModeUi=mode=>document.getElementById('modeSeg').dataset.idx=mode==='paipu'?'2':'0';");
  const button=name=>nodes.msQueueBar.children.flatMap(n=>n.children).find(n=>n.textContent===name);
  const clickStatus=key=>nodes.msQueueBar.children.at(-1).listeners["[data-study-"+key+"]"]();
  return {ui,run,nodes,calls,answers,timers,button,clickStatus};
}

test("a failed original submission survives switching scenario, importing and opening another batch",async()=>{
  const {ui,run,answers,clickStatus}=setup();
  const first=job("first");
  await ui.startMajsoulMistakeJob(first);
  ui.save=()=>reject("磁盘暂不可写");
  ui.answerFreeAction(45);
  await run("pzData._study.work");
  const original=run("pzData");
  ui.setPuzzleStage("defense");
  assert.equal(ui.beginPuzzleImport(),false);
  await ui.startMajsoulMistakeJob(job("next"));
  assert.equal(run("msJob"),first);
  assert.equal(run("pzData"),original);
  assert.equal(run("pzRevealed"),true);
  assert.equal(run("pzHistory.length"),1);
  ui.save=data=>accepted(data.token);
  await clickStatus("retry");
  assert.deepEqual(answers[0],answers[1]);
  assert.equal(answers[1].action_idx,45);
  assert.equal(run("pzData._study.error"),null);
  assert.equal(run("puzzlePractice.length"),0);
  await ui.exitMajsoulQueue();
  assert.equal(first.closed,true);
});

test("a failed next question keeps the previous answer, supports retry, skip and backward navigation",async()=>{
  const {ui,run,button,clickStatus,calls}=setup();
  const batch=job("one","two","three");
  ui.load=key=>key==="two"?reject("牌谱已删除"):response(question(key));
  ui.save=()=>reject("磁盘暂不可写");
  await ui.startMajsoulMistakeJob(batch);
  ui.answerFreeAction(41);
  await run("pzData._study.work");
  await ui.loadPuzzle();
  assert.equal(run("msJobIdx"),0);
  assert.equal(run("pzRevealed"),true);
  assert.equal(run("pzData._study.error"),"磁盘暂不可写");
  await button("重新加载").onclick();
  await button("跳过这题").onclick();
  assert.deepEqual(calls,["one","two","two","three"]);
  assert.equal(run("msJobIdx"),2);
  await ui.exitMajsoulQueue();
  assert.equal(run("msJobIdx"),0);
  assert.equal(run("pzBestPick"),41);
  await clickStatus("leave");
  assert.equal(batch.closed,true);
  assert.equal(run("msJob"),null);
});

test("the first item can fail without trapping or consuming the rest of the deck",async()=>{
  const {ui,run,button,calls}=setup();
  ui.load=key=>key==="one"?reject("局面无效"):response(question(key));
  await ui.startMajsoulMistakeJob(job("one","two"));
  assert.equal(run("pzData"),null);
  ui.switchTab("puzzle");
  assert.deepEqual(calls,["one"]);
  await button("跳过这题").onclick();
  assert.equal(run("msJobIdx"),1);
  assert.equal(run("pzData._study.token"),"two");
});

test("replacing an unanswered load cannot let a stale response overwrite the new puzzle",async()=>{
  const {ui,run}=setup();
  let complete;
  ui.load=key=>key==="slow"?new Promise(resolve=>complete=resolve):response(question(key));
  const slow=ui.startMajsoulMistakeJob(job("slow"));
  await ui.startMajsoulMistakeJob(job("fresh"));
  complete(response(question("slow")));
  await slow;
  assert.equal(run("pzData._study.token"),"fresh");
  assert.equal(run("pzHistory.length"),1);
  assert.equal(run("pzLoading"),false);
});

test("a successful library takeover of a queued later item counts as assisted only once",async()=>{
  const {ui,run,answers}=setup();
  await ui.startMajsoulMistakeJob(job("one","two"));
  ui.answerFreeAction(41);
  await run("pzData._study.work");
  run('ReviewDesk.takeover("two")');
  await ui.loadPuzzle();
  await run("pzData._study.work");
  ui.answerFreeAction(45);
  ui.prevPuzzle();
  await ui.loadPuzzle();
  assert.equal(run("pzRevealed"),true);
  assert.equal(answers.length,2);
  assert.deepEqual(answers[1],{entry_id:"game",token:"two",action_idx:null,assisted:true});
  assert.equal(run("puzzlePractice.length"),0);
});

test("closing waits for answers that start during the earlier save and preserves ordinary history",async()=>{
  const {ui,run}=setup();
  const batch=job("one","two"),saves=[];
  ui.normal=question("ordinary");
  run("pzData=normal;pzRevealed=true;pzBestPick=45;pushPuzzleToHistory()");
  const before=run("pzHistory");
  ui.save=()=>new Promise(resolve=>saves.push(resolve));
  await ui.startMajsoulMistakeJob(batch);
  ui.answerFreeAction(41);
  const closing=ui.exitMajsoulQueue();
  await ui.loadPuzzle();
  ui.answerFreeAction(45);
  saves[0](accepted("one"));
  await run("msJob.items[0].saved._study.work");
  assert.equal(run("msJob"),batch);
  saves[1](accepted("two"));
  await closing;
  assert.equal(batch.closed,true);
  assert.equal(run("pzData"),ui.normal);
  assert.equal(run("pzHistory"),before);
  assert.equal(run("pzBestPick"),45);
  assert.equal(run("pzRevealed"),true);
});

test("a timed-out submission can be retried using the immutable original payload",async()=>{
  const {ui,run,timers,answers,clickStatus}=setup();
  ui.save=(_,signal)=>new Promise((_,reject)=>signal.addEventListener("abort",()=>reject(Error("timeout"))));
  await ui.startMajsoulMistakeJob(job("one"));
  ui.togglePuzzleHiddenHands();
  const work=run("pzData._study.work");
  assert.equal(ui.exitMajsoulQueue(true),false);
  timers.get(30000)();
  await work;
  assert.match(run("pzData._study.error"),/超时/);
  ui.save=data=>accepted(data.token);
  await clickStatus("retry");
  assert.equal(answers[0].assisted,true);
  assert.deepEqual(answers[0],answers[1]);
  assert.equal(timers.size,0);
});
test("reduced game count and a newly empty topic reset filters, and completed recommendations show no queue",()=>{
  const {ui,run,nodes}=setup();
  const panel=nodes.studyPanel=element();
  panel.parentElement={classList:{toggle(){}}};
  panel.querySelector=()=>null;
  const select=(name,value)=>panel.onchange({target:{value,dataset:{sdFilter:name}}});
  const games=ui.games=Array.from({length:6},(_,i)=>({
    id:"game"+i,account_key:"a".repeat(24),source:"majsoul",category:"majsoul",ruleset:"mjsoul",pov_seat:0,
    created_at:i,model_tag:"Miai C 2612",score_version:run("MIAI_SCORE_VERSION"),
    ledger_version:"ledger-v2",seats:[{seat:0,name:"练习者",rank:1,
      by_topic:{call:{decisions:10,bad_count:1},discard:{decisions:30,bad_count:1}},
      bads:["call","discard"].map((topic,r)=>({topic,study_key:i+topic,round_idx:r+1,q_loss:2}))}]
  }));
  run('paipuLibEntries=games;ReviewDesk.sync({study_day:"2026-12-13"},0);ReviewDesk.refresh()');
  panel.onclick({target:{closest:()=>({dataset:{sd:"toggle"}})}});
  assert.match(panel.innerHTML,/建议先练鸣牌取舍/);
  select("range","recent");
  select("topic","call");
  games.pop();
  for(const g of games){
    g.seats[0].by_topic.call.bad_count=0;
    g.seats[0].bads.shift();
  }
  run("ReviewDesk.render()");
  assert.doesNotMatch(panel.innerHTML,/最近入库/);
  assert.match(panel.innerHTML,/value="all" selected>全部 5 场/);
  assert.match(panel.innerHTML,/value="all" selected>全部错题/);
  assert.match(panel.innerHTML,/开始自由切 · 5 题/);
  const done={last:"2026-12-13",due:"2026-12-14",verdict:"ok",attempts:1,good:1,assisted:0,streak:1};
  ui.progress=Object.fromEntries(games.map((_,i)=>[i+"discard",done]));
  run('ReviewDesk.sync({study_day:"2026-12-13",study_rows:progress},0);ReviewDesk.render()');
  assert.match(panel.innerHTML,/常规切牌已练完/);
  assert.match(panel.innerHTML,/本范围暂无到期题/);
  assert.doesNotMatch(panel.innerHTML,/建议先练/);
});

test("review scope reports opportunity denominators, applies snapshots to coaching and handles empty windows",()=>{
  const {ui,run,nodes}=setup();
  const panel=nodes.studyPanel=element();
  panel.parentElement={classList:{toggle(){}}};
  panel.querySelector=()=>null;
  const press=dataset=>panel.onclick({target:{closest:()=>({dataset})}});
  const key="b".repeat(24),epoch=1797509627;
  let scope=[];
  ui.CoachTraining={scope:games=>{scope=Array.from(games,g=>g.entry.id)}};
  ui.catalog={room_id:12,game_mode:"4p-red-half",account_key:key,as_of:"2026-12-17",
    records:Array.from({length:200},(_,n)=>({uuid:"match-"+n,start_time:epoch-n*2000,seat:1}))};
  ui.games=Array.from({length:10},(_,i)=>({
    id:"game"+i,ms_uuid:"match-"+(90+i),source:"majsoul",category:"majsoul",ruleset:"mjsoul",
    account_key:key,room_id:12,game_mode:"4p-red-half",pov_seat:1,created_at:epoch+i,
    model_tag:"Miai C 2612",score_version:run("MIAI_SCORE_VERSION"),ledger_version:"ledger-v2",
    seats:[{seat:1,name:"复习者",rank:1,by_topic:{call:{decisions:10,bad_count:i<2?1:0}},
      bads:i<2?[{topic:"call",study_key:i+"call",round_idx:1,q_loss:2}]:[]}]}));
  run('paipuLibEntries=games; ReviewDesk.sync({study_day:"2026-12-17",study_catalogs:[catalog]},0);ReviewDesk.refresh()');
  press({sd:"toggle"});
  assert.match(panel.innerHTML,/10 场共 100 次机会，2 场出现 2 次恶手/);
  assert.match(panel.innerHTML,/10 \/ 200 场可分析/);
  press({sdSnap:"snap-12-50"});
  assert.deepEqual(scope,[]);
  assert.match(panel.innerHTML,/本机暂无匹配牌谱/);
  assert.match(panel.innerHTML,/data-sd="coach" disabled/);
  press({sdSnap:"snap-12-100"});
  assert.equal(scope.length,10);
  assert.match(panel.innerHTML,/10 \/ 100 场可分析/);
  panel.onchange({target:{value:"game1",dataset:{sdFilter:"range"}}});
  assert.deepEqual(scope,["game1"]);
  run('ReviewDesk.sync({study_day:"2026-12-17",study_catalog_error:"目录读取失败"},0); ReviewDesk.render()');
  assert.match(panel.innerHTML,/目录读取失败/);
  assert.doesNotMatch(panel.innerHTML,/场可分析/);
  assert.deepEqual(scope,["game1"]);
});

test("returning to a previously unavailable question preserves the later recorded answer",async()=>{
  const {ui,run,button,calls,answers}=setup();
  const batch=job("one","two","three");
  ui.load=key=>key==="two"?reject("暂不可用"):response(question(key));
  await ui.startMajsoulMistakeJob(batch);
  await ui.loadPuzzle();
  await button("跳过这题").onclick();
  ui.answerFreeAction(45);
  await run("pzData._study.work");
  ui.prevPuzzle();
  assert.equal(run("msJobIdx"),0);
  ui.load=key=>response(question(key));
  await ui.loadPuzzle();
  assert.equal(run("msJobIdx"),1);
  await ui.loadPuzzle();
  assert.equal(run("msJobIdx"),2);
  assert.equal(run("pzRevealed"),true);
  assert.equal(run("pzBestPick"),45);
  ui.answerFreeAction(41);
  assert.deepEqual(calls,["one","two","three","two"]);
  assert.equal(answers.length,1);
});

test("an unsaved answer protects page reload until saved or explicitly discarded",async()=>{
  const {ui,run,clickStatus}=setup();
  await ui.startMajsoulMistakeJob(job("one","two"));
  assert.equal(ui.window.beforeunload,undefined);
  ui.save=()=>reject("未保存");
  const blocked=()=>{
    let stopped=false;
    ui.window.beforeunload({preventDefault(){stopped=true;}});
    assert.equal(stopped,true);
  };
  ui.answerFreeAction(45);
  blocked();
  await run("pzData._study.work");
  blocked();
  ui.save=data=>accepted(data.token);
  await clickStatus("retry");
  assert.equal(ui.window.beforeunload,undefined);
  await ui.loadPuzzle();
  ui.save=()=>reject("未保存");
  ui.answerFreeAction(41);
  await run("pzData._study.work");
  blocked();
  await clickStatus("leave");
  assert.equal(ui.window.beforeunload,undefined);
});

test("a failed index read keeps the library, pauses practice and recovers on retry",async()=>{
  const {ui,run,nodes}=setup();
  const panel=nodes.studyPanel=element();
  panel.parentElement={classList:{toggle(){}}};
  nodes.plFilterSel={options:[]};
  ui.fetch=()=>response({entries:[null,{id:"game",category:"majsoul",seats:{}}],study_day:"2026-12-13"});
  await ui.readLibrary();
  const before=run("paipuLibEntries");
  assert.equal(before.length,1);
  assert.equal(run("currentReplayLedger(paipuLibEntries[0])"),false);
  ui.fetch=()=>reject("模拟索引损坏");
  await ui.readLibrary();
  panel.onclick({target:{closest:()=>({dataset:{sd:"toggle"}})}});
  assert.match(panel.innerHTML,/模拟索引损坏/);
  assert.match(panel.innerHTML,/重新读取/);
  assert.equal(run("paipuLibEntries"),before);
  ui.fetch=()=>response({entries:[],study_day:"2026-12-13"});
  await ui.readLibrary();
  assert.doesNotMatch(panel.innerHTML,/模拟索引损坏/);
  assert.match(panel.innerHTML,/暂无可练牌谱/);
});
