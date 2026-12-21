const test=require("node:test");
const assert=require("node:assert/strict");
global.paipuHtml=s=>s.replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
global.tileHtmlForBoard=t=>t;
const vm=require("node:vm"), fs=require("node:fs");
const src=fs.readFileSync(require.resolve("../static/js/decision.js"),"utf8");
const gapText=vm.runInNewContext(src+"\ndecisionReview.gapText",{Q_BEST_MAX:0.40,Q_BAD_MIN:1.00});
global.decisionReview={tileName:t=>t,moveName:o=>o.label,gapText};
const ui=global.JadeTraining=require("../static/js/jade.js");
const hub=require("../static/js/training.js");
const render=s=>hub.render({units:[],context:hub.session(),...s});
const stats={n:0,good:0,bad:0,marked:0};
const menu={ready:200,total:200,days_done:0,completed:0,
 days:Array.from({length:14},(_,i)=>({day:i+1,title:"第"+i,guide:"举例",steps:[0,1].map(g=>({
   step:2*i+g+1,count:i>=12?3:4,ready:true,done:false,first:stats,last:stats}))})),
 topics:["A","B","C"].map(code=>({code,first:stats,title:code,guide:"练习",pool:40,left:40})),
 first:stats,repeat:stats,exam:stats,due:0,review:0};
test("plan only reveals read after a full submission; test packs have six cards",()=>{
 const page=()=>render({menu,view:0,day:14});
 assert.match(page(),/6 题/);
 assert.equal((page().match(/data-ct="jday-/g)||[]).length,14);
 assert.doesNotMatch(page(),/jread-/);
 menu.days[13].steps[0].done=true;
 assert.match(page(),/data-ct="jread-27"/);
 assert.match(render({menu,view:1,context:hub.session("threat")}),/jextra-C/);
 assert.match(render({menu,view:2}),/盲测首答/);
});
test("hesitation and text are per hand and escaped",()=>{
 const a={notes:['"><img src=x>',"二位"],marks:[true,false],index:0};
 assert.match(ui.reason(a),/checked/);
 assert.doesNotMatch(ui.reason(a),/<img/);
 a.index=1;assert.doesNotMatch(ui.reason(a),/checked/);
 assert.match(ui.reason(a),/二位/);
});
test("case explanation, outcome and routes stay separate and escape notes",()=>{
 const o={pai:"5m",is_actual:true,label:"切五万",q_diff:0,shanten:1,ukeire:10};
 const jade={index:3,heading:"牌形",timeline:"上巡",lines:["对照"],tip:"退路",extra:[],ron:[],
 result:"测试结算",routes:{rows:[{tile:"5m",covers:["下家"],sh:1,left:10,gap:0}],guide:"核对"},
 previous:{reason:'<img>',gap:1,move:"切五万"}};
 const page=ui.lesson({jade,all_legal:[o],grade:"ok",reason:"<script>"},o);
 assert.match(page,/下家/);
 assert.match(page,/<summary>看实战结算<\/summary>/);
 assert.doesNotMatch(page,/<img|<script/);
});
test("the primary action follows the active tab and the selected day",()=>{
 const s={menu:structuredClone(menu),view:0,day:7};
 assert.equal(ui.mainAction(s)[0],"jplan-13");
 s.menu.days[6].steps[1].done=true;
 s.params={kind:"plan",step:14};
 assert.equal(ui.afterPack(s)[0],"jplan-13");
 s.menu.days[6].steps[0].done=true;
 assert.equal(ui.mainAction(s)[0],"jday-1");
 assert.equal(ui.afterPack(s)[0],"jfinish");
 s.view=1;
 assert.equal(ui.mainAction(s)[0],"jview-0");
 assert.equal(ui.backLabel(s),"返回薄弱项");
 s.params={kind:"extra",topic:"B"};
 s.menu.topics[1].left=1;
 assert.match(ui.afterPack(s)[1],/1 题/);
 s.menu.topics[1].left=0;
 assert.match(ui.afterPack(s)[1],/随机重练/);
 s.view=2;
 assert.equal(ui.mainAction(s)[0],"jview-0");
 s.menu.review=5;
 assert.deepEqual(ui.mainAction(s),["jreview","复练 4 题"]);
 assert.equal(ui.backLabel(s),"返回记录");
});
test("a riichi declaration on the same tile is not an ordinary discard",()=>{
 const d={mjai_type:"dahai"},r={mjai_type:"reach"};
 assert.match(ui.actionTag(r,d),/★切.*我立/);
 assert.match(ui.actionTag(d,r),/★立.*我切/);
 assert.doesNotMatch(ui.actionTag(r,null),/★/);
 assert.match(ui.actionTag(r,r),/★我立/);
});
test("keep tiny and borderline gaps distinct, flag dead waits and label alternate cuts",()=>{
 const m={pai:"5p",label:"切五筒",is_actual:true,q_diff:0.00028,shanten:0,ukeire:0,discard_furiten:true};
 const best={pai:"9p",label:"切九筒",q_diff:0,shanten:1,ukeire:13};
 const jade={index:28,lines:[],extra:[],ron:[{cut:"7p",waits:[]}],previous:{gap:.9999}};
 const page=ui.lesson({jade,all_legal:[best,m],grade:"ok"},m);
 assert.match(page,/已无未见待牌 · 舍牌振听/);
 assert.match(page,/其他听牌候选/);
 assert.match(page,/差 &lt;0.001/);
 assert.match(page,/差 &lt;1.000/);
});
