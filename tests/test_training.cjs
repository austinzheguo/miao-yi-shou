const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"),vm=require("node:vm");
global.paipuHtml=x=>String(x);
global.JadeTraining=require("../static/js/jade.js");
const hub=require("../static/js/training.js");
function data(size=200){
  const scenes=Object.fromEntries(hub.skills.map(k=>[k,{hands:50,bad_hands:4,bad_games:3,first:{n:50,bad:3,bad_games:3}}]));
  scenes.guard={hands:80,bad_hands:42,bad_games:20,first:{n:80,bad:6,bad_games:5}};
  scenes.riichi={hands:46,bad_hands:11,bad_games:9,first:{n:46,bad:10,bad_games:8}};
  scenes.call={hands:19,bad_hands:19,bad_games:18,first:{n:19,bad:19,bad_games:18}};
  scenes.place={hands:50,bad_hands:24,bad_games:1,first:{n:50,bad:22,bad_games:1}};
  const item={stamp:"sha",entry_id:"replay",start:1797518487,label:"东1局",hand:1,event:7};
  return {scope:"correct-12-local",course:true,window:size,total:{n:size,ready:size,scenes,newest:item.start},
    first_examples:{guard:[{...item,turn:3}]},examples:{guard:[{...item,turn:16,event:99}]}};
}
function state(){
  const score={n:1,good:1,bad:0,marked:0};
  const context=hub.session();
  context.reports.set(200,data());
  return {view:1,context,day:1,course:{pending:0},units:hub.skills.map(id=>({
    id,title:id,guide:"guide",evidence:"source",done:0,good:0,bad:0,total:6,available:6,progress:{first:score}
  })),menu:{days_done:0,completed:4,ready:200,total:200,due:0,review:1,
    days:Array.from({length:14},(_,i)=>({day:i+1,title:"标题",guide:"提示",steps:[{step:i*2+1,count:4,ready:true,done:false}]})),
    topics:["A","B","C"].map(code=>({code,title:code,pool:40,left:40,guide:code,first:score})),
    first:score,repeat:score,exam:score}};
}
test("a single launcher and the current and legacy links reach the same training screen",()=>{
 const index=fs.readFileSync(require.resolve("../static/index.html"),"utf8");
 const launcher=index.slice(index.indexOf('id="puzzleSideBody"'),index.indexOf('id="pzCardTitle"'));
 assert.equal((launcher.match(/aria-controls="coachDialog"/g)||[]).length,1);
 assert.match(launcher,/id="trainingLaunch"[\s\S]*?aria-label="训练"/);
 assert.doesNotMatch(index,/id="(?:august|jade)Launch"/);
 const app=fs.readFileSync(require.resolve("../static/js/app.js"),"utf8");
 for(const [hash,want] of [["#training",0],["#august",1],["#jade14",0]]){
  const values=[];
  vm.runInNewContext(app.slice(app.indexOf("function openAugustLink"),app.indexOf('window.addEventListener("hashchange", openAugustLink)'))+"\nopenAugustLink();",
   {window:{location:{hash}},document:{getElementById:()=>({open:false})},CoachTraining:{training:view=>values.push(view)}});
  assert.deepEqual(values,[want]);
 }
});
test("ranking has a minimum opportunity and independent-game threshold and changes by metric",()=>{
 const s=state();
 assert.equal(hub.data(s).top.k,"riichi");
 assert.equal(hub.data(s).focus.k,"riichi");
 s.context.metric="hand";
 assert.equal(hub.data(s).top.k,"guard");
 const rows=hub.data(s).rows;
 assert.equal(rows.length,6);
 assert.ok(rows.filter(r=>!r.eligible).every(r=>["call","place"].includes(r.k)));
 s.view=0;
 assert.equal(hub.data(s).top.k,"riichi");
});
test("the hand/replay paths use different real events and retain the original course data",()=>{
 const s=state();s.context.selected="guard";
 const first=hub.render(s);
 assert.match(first,/加练 4 题/);
 assert.match(first,/原题精练/);
 assert.match(first,/36 局到第 2 次/);
 assert.match(first,/未练 40 \/ 40 题 · 计划与加练首答妙手 1 \/ 1/);
 assert.equal(hub.data(s).cases[0].event,7);
 s.context.metric="hand";
 assert.equal(hub.data(s).cases[0].event,99);
 assert.match(hub.render(s),/42 \/ 80/);
 s.context.selected="open";
 assert.doesNotMatch(hub.render(s),/data-ct="jextra-/);
});
test("all six independent routes survive merging, prioritizing due checks then unresolved attempts",()=>{
 const s=state();
 assert.equal(hub.exercise(s,"guard")[0],"jextra-A");
 assert.equal(hub.exercise(s,"riichi")[0],"jextra-B");
 assert.equal(hub.exercise(s,"threat")[0],"jextra-C");
 for(const key of ["open","place","call"])
  assert.equal(hub.exercise(s,key)[0],"unit-"+s.units.findIndex(u=>u.id===key));
 const u=s.units[1];
 u.bad=4;
 assert.deepEqual(hub.exercise(s,"guard"),["redo-1","错题重练 · 3 题"]);
 u.progress.status="due";s.course.pending=1;
 assert.equal(hub.exercise(s,"guard")[0],"blind");
 assert.match(hub.render(s),/开始隔日盲测/);
 u.available=0;
 assert.equal(hub.exercise(s,"guard")[0],"jextra-A");
});
test("a queue of four original mistakes starts a three-question pack from either tab",()=>{
 const s=state();
 s.context.selected="guard";
 Object.assign(s.units[1],{bad:4,done:6,good:2});
 for(const view of [1,2]){
  s.view=view;
  const html=hub.render(s);
  assert.match(html,/待重练 4 题/);
  assert.match(html,/错题重练 · 3 题/);
  assert.doesNotMatch(html,/错题重练 · 4 题/);
 }
});
test("exam days have no hints or additional drills, and older progress isn’t counted as plan completion",()=>{
 const s=state();
 s.view=0;s.day=13;
 const html=hub.render(s);
 assert.doesNotMatch(html,/th-priority|th-instruction|实战加练 ·/);
 assert.match(html,/4 \/ 108/);
 assert.match(html,/独立盲测/);
 s.view=2;
 assert.match(hub.render(s),/两周计划与实战加练/);
 assert.match(hub.render(s),/六项原题与隔日盲测/);
});
test("missing data never creates a fake weakness or a misleading recommendation",()=>{
 const s=state();
 s.context.reports.clear();s.context.failed=true;
 const text=hub.render(s);
 assert.match(text,/仍可选课练习/);
 assert.doesNotMatch(text,/NaN|undefined|<em>优先/);
 assert.equal(hub.data(s).top,undefined);
 assert.match(text,/开始原题/);
 s.units=[];s.courseError='invalid <script>';
 assert.doesNotMatch(hub.render(s),/<script>/);
 assert.match(hub.render(s),/jextra-B/);
});
test("diagnosis uses the verified owner and local rolling matches, never someone sharing a nickname",async()=>{
 const text=fs.readFileSync(require.resolve("../static/js/training.js"),"utf8");
 const calls=[];
 let course=true;
 const fetch=async(path,req)=>{
  const payload=JSON.parse(req.body);calls.push(payload);
  assert.equal(path,"/api/growth/report");
  return {ok:true,json:async()=>payload.scope_id?data(payload.window):{
    course,scope:"correct-12-catalog",scopes:[{id:"other-12-local",room:"玉南",kind:"local"},
      {id:"correct-12-local",room:"玉南",kind:"local"}]}};
 };
 const lib=vm.runInNewContext(text+"\nTrainingHub",{fetch});
 const ctx=lib.session();
 await lib.report(ctx);
 ctx.size=50;await lib.report(ctx);
 assert.deepEqual(calls,[{window:30},{scope_id:"correct-12-local",window:200},{scope_id:"correct-12-local",window:50}]);
 course=false;
 await assert.rejects(lib.report(lib.session()),/没有可核对/);
 assert.equal(calls.length,4);
});
