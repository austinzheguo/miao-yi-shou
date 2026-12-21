const test=require("node:test");
const assert=require("node:assert/strict");
global.paipuHtml=String;
global.JadeTraining=require("../static/js/jade.js");
global.tileHtmlForBoard=t=>{assert.ok(t);return "["+t+"]";};
global.decisionReview={moveName:o=>o.label,gapText:n=>String(n)};
const hub=require("../static/js/training.js");

function state(){
 const stats={n:4,good:3,bad:1,marked:0};
 const days=Array.from({length:14},(_,i)=>({
  day:i+1,short:i>=12?"盲测":"立直取舍",guide:"独立判断",steps:[1,2].map(k=>({
   step:i*2+k,ready:true,count:i>=12?3:4,done:i===0&&k===1,first:stats,last:stats,
   ...(i>=12?{}:{skill:"riichi",label:"立直取舍",emphasis:"首次判断"})}))
 }));
 return {units:[],day:1,view:0,context:hub.session(),menu:{days,days_done:0,completed:4,
   topics:[],adaptive:{window:200,ready:200,scores:{riichi:{first:666,bad:170,later:435,later_bad:82,practiced:4,unresolved:1}}}}};
}
test("the rolling plan shows real counts, mastery and the unlocked next pack",()=>{
 const s=state();
 const page=hub.render(s);
 assert.match(page,/排课依据/);
 assert.match(page,/170 \/ 666（25.5%）/);
 assert.match(page,/82 \/ 435（18.9%）/);
 assert.match(page,/近期练过 4 题 · 待巩固 1 题/);
 assert.match(page,/首次判断/);
 assert.doesNotMatch(page,/80 道计划题|报告末尾|undefined|NaN/);
 assert.equal(JadeTraining.mainAction(s)[0],"jplan-2");
 s.menu.days[0].steps[1].locked=true;
 assert.match(hub.render(s),/已开组，原题保留/);
});
test("a blind day never prints the dynamic topic or rate for its packs",()=>{
 const s=state();s.day=14;
 const page=hub.render(s);
 assert.match(page,/独立盲测/);
 assert.doesNotMatch(page,/首次分歧|th-signal|排课依据|6 道原题|170 \/ 666/);
});
test("jump to the actual day of the skill, not a fixed week",()=>{
 const s=state();s.view=1;s.context.selected="riichi";
 s.menu.days[0].steps[1].done=true;
 assert.match(hub.render(s),/data-ct="thday-2"/);
 s.context.selected="guard";
 assert.doesNotMatch(hub.render(s),/data-ct="thday-/);
});
test("a pass in a calling question never becomes a missing tile or an invented wait",()=>{
 const pass={label:"跳过",mjai_type:"none",is_actual:true,q_diff:0};
 const jade={source:"2026-12-01",index:31337123,lines:[],extra:[],ron:[],turn:4,tip:"",heading:"",feedback:"",timeline:"",result:"",topic:"第一声鸣牌"};
 const text=JadeTraining.lesson({jade,all_legal:[pass],grade:"ok"},pass);
 assert.match(text,/2026-12-01/);
 assert.doesNotMatch(text,/听牌|31337123|undefined|NaN/);
});
