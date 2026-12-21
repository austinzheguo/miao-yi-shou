const test=require("node:test");
const assert=require("node:assert/strict");
const growth=require("../static/js/growth.js");

const tags=["riichi","open","call","guard","chase","place","threat","pressure","discard","all"];
function scene(n=0,bad=0,games=0,bad_games=0){
  const c={taken:0,missed:0,extra:0,variant:0,own_open:0,own_open_bad:0,
    vs_riichi:0,vs_riichi_bad:0,fourth:0,fourth_bad:0,far:0,far_bad:0};
  return {n,bad,games,bad_games,hands:n,bad_hands:bad,...c,
    worst:bad?1:0,repeated_hands:0,first:{n,bad,bad_games,...c},first_bad:{n:bad,bad,...c}};
}
function period(){
  return {ready:4,n:20,status:{ready:4,missing:16},known:20,ranks:[6,4,5,5],oldest:1797210000,newest:1797230000,
    scenes:Object.fromEntries(tags.map(k=>[k,scene()])),
    outcomes:{hands:40,won:8,loss:4,loss_open:3,to_open:2,overlap:1}};
}

function report(){
  const item={id:"private-id",suffix:"abcdef",name:"<x>\n##prefix|",kind:"catalog",room:"玉南"};
  return {scopes:[item],scope:item.id,course:true,training:{},total:period(),earlier:period(),
    latest:period(),periods:[period(),period()],examples:{all:[{entry_id:"secret-game",turn:3,label:"南二",start:1797210000}]},first_examples:{}};
}

test("a high rate only prompts practice on repeated evidence",()=>{
  const total=period();
  total.scenes.threat=scene(19,18,10,9);
  total.scenes.open=scene(20,17,3,1);
  assert.equal(growth.recommendation({total}),"all");
  total.scenes.call=scene(21,4,10,2);
  total.scenes.riichi=scene(20,5,10,3);
  assert.equal(growth.recommendation({total}),"riichi");
  total.scenes.open={...scene(150,80,10,8),first:{n:30,bad:6,bad_games:6}};
  total.scenes.threat={...scene(180,90,9,7),first:{n:19,bad:14,bad_games:7}};
  assert.equal(growth.recommendation({total}),"riichi");
  total.scenes.chase=scene(20,6,10,4);
  assert.equal(growth.recommendation({total}),"chase");
});

test("deltas need enough games and different eligible hands in both halves",()=>{
  const left=scene(20,4,5),right=scene(100,10,6);
  assert.equal(growth.comparison(left,right).label,"−10.0 个百分点");
  assert.equal(growth.comparison(right,left).label,"+10.0 个百分点");
  assert.equal(growth.comparison(left,left).label,"持平");
  for(const sample of [scene(),scene(19,0,9),scene(50,2,4),{...scene(60,19,6),hands:19}]){
    assert.equal(growth.comparison(sample,right).label,"暂不比较");
    assert.equal(growth.comparison(left,sample).label,"暂不比较");
  }
});

test("directional detail separates the selected and missed opportunities",()=>{
  const s={...scene(69,19,11,8),taken:29,missed:9,extra:7,variant:3,diff_cut:9,unknown_cut:1,
    cut:{missed:{same_cut:4},extra:{same_cut:2}}};
  const text=growth.specific("riichi",s);
  for(const token of ["实战不立直、首选立直 9 / 40 · 22.5%（同切 4 次）","实战立直、首选不立直 7 / 29 · 24.1%（同切 2 次）",
    "3 次方向一致","异切 9 次","切牌不可比 1 次","不能把评价差都归因于是否立直"]){
    assert.ok(text.includes(token));
  }
  assert.match(growth.specific("call",{...scene(35,5),taken:5,missed:3,extra:2}),/实战跳过、首选鸣牌 3 \/ 30 · 10.0%/);
  assert.match(growth.guide("riichi",s,"turn"),/先遮住立直/);
  assert.match(growth.specific("call",scene(12)),/实战鸣牌、首选跳过 暂无机会/);
});

test("three denominators and two distinct direction cohorts remain separate",()=>{
  const s={...scene(80,20,7,5),hands:25,bad_hands:10,
    first:{n:25,bad:6,bad_games:3,taken:5,missed:2,extra:3,variant:1},
    first_bad:{n:10,bad:10,taken:3,missed:6,extra:3,variant:1}};
  for(const [mode,n,bad] of [["first",25,6],["hand",25,10],["turn",80,20]]){
    const item=growth.project(s,mode);
    assert.deepEqual([item.n,item.bad],[n,bad]);
  }
  const eligible=scene(20,4,5,3);
  assert.equal(growth.comparison(s,eligible,"turn").label,"−5.0 个百分点");
  assert.equal(growth.comparison(s,eligible,"first").label,"−4.0 个百分点");
  assert.equal(growth.comparison(s,eligible,"hand").label,"−20.0 个百分点");
  const detail=growth.specific("call",s,"first");
  assert.match(detail,/首选鸣牌 2 \/ 20 · 10.0%/);
  assert.match(detail,/首选跳过 3 \/ 5 · 60.0%/);
  const conditional=growth.specific("call",s,"hand");
  assert.match(conditional,/首选鸣牌 6 局/);
  assert.match(conditional,/首选跳过 3 局/);
  assert.doesNotMatch(conditional,/%|\//);
});

test("pressure and public meld context use the selected cohort",()=>{
  const s={...scene(89,18,12,9),hands:31,bad_hands:13,own_open:30,own_open_bad:8,
    first:{n:31,bad:4,bad_games:3,own_open:5,own_open_bad:1},
    first_bad:{n:13,bad:13,vs_riichi:8,vs_riichi_bad:8}};
  assert.match(growth.specific("threat",s,"turn"),/自己已副露时分歧 8 \/ 30，自己门清时 10 \/ 59/);
  assert.match(growth.specific("threat",s,"first"),/自己已副露时分歧 1 \/ 5，自己门清时 3 \/ 26/);
  assert.match(growth.specific("open",s,"hand"),/有对手立直时分歧 8 局，仅多副露压力时 5 局/);
});

test("follow-up details separate later opportunities and pressure shape",()=>{
  const d=report();
  d.total.scenes.call={...scene(40,10,8,5),taken:9,missed:7,extra:3,hands:20,bad_hands:8,
    first:{n:20,bad:4,taken:5,missed:3,extra:1,variant:0}};
  const panel=growth.focusPanel(d,"call","first");
  assert.match(panel,/同局第二次及以后 · 分歧 6 \/ 20 次/);
  assert.match(panel,/首选鸣牌 4 \/ 16/);
  assert.match(panel,/首选跳过 2 \/ 4/);
  d.total.scenes.open={...scene(20,5,9,4),tenpai:7,tenpai_bad:2,one_away:5,one_away_bad:2,
    two_plus:6,two_plus_bad:1};
  assert.match(growth.focusPanel(d,"open","turn"),/听牌形 2 \/ 7，一向听 2 \/ 5，两向听以上 1 \/ 6，未分类 2 次/);
});

test("south windows show third, fourth and distant fourth separately",()=>{
  const s={...scene(42,9),fourth:20,fourth_bad:4,far:12,far_bad:3};
  for(const k of ["chase","place"]){
    const text=growth.specific(k,s);
    for(const count of ["5 / 22","4 / 20","3 / 12"])assert.ok(text.includes(count));
  }
  assert.match(growth.transfer("chase"),/南二南三/);
});

test("training before and after reports a missing period without inventing a rate",()=>{
  const t={start:"2026-12-18",before:{...scene(48,3,10),ready:10,coverage:30},
    after:{...scene(),ready:0,coverage:0}};
  const text=growth.transfer("call",t);
  assert.match(text,/练前覆盖 10 \/ 30 场/);
  assert.match(text,/练后在所选范围没有对局/);
  assert.match(text,/暂不比较/);
  assert.doesNotMatch(text,/0 \/ 0|NaN/);
});

test("first and whole hand display and course events use the same denominator",()=>{
  const d=report();
  const before={...scene(60,10,7,5),hands:30,bad_hands:7,first:{n:30,bad:3,bad_games:3},
    coverage:10,ready:9,repeated_hands:2};
  const after={...scene(51,6,6,4),hands:25,bad_hands:5,first:{n:25,bad:1,bad_games:1},
    coverage:10,ready:9,repeated_hands:1};
  d.total.scenes.all=before;
  d.earlier.scenes.all=before;
  d.latest.scenes.all=after;
  const t={start:"2026-12-18",before,after};
  for(const [metric,change] of [["first","−6.0 个百分点"],["turn","−4.9 个百分点"],["hand","−3.3 个百分点"]]){
    const panel=growth.focusPanel(d,"all",metric);
    for(const token of ["7 场 30 局","6 场 25 局","后来才有分歧 <b>4 局","单局 ≥ 2 次分歧 <b>2 局",change]){
      assert.ok(panel.includes(token),token);
    }
    assert.ok(growth.transfer("call",t,metric).includes(change));
    assert.ok(growth.markdown(d,metric).includes(change));
    assert.match(growth.modes(metric),new RegExp('metric-'+metric+'" aria-pressed="true"'));
  }
});

test("all six blind contrasts and event review use the selected cohort",async()=>{
  const fs=require("node:fs");
  const vm=require("node:vm");
  const d=report(),sent=[],listeners={},parts={};
  const item=(label,event)=>({label,event,entry_id:"hidden-id",seat:2,hand:7,stamp:"digest",turn:6,start:1797210000});
  d.total.scenes.riichi=scene(30,7,10,4);
  d.first_examples.riichi=[item("初次<局>",0)];
  d.examples.riichi=[item("后续",11)];
  const node={setAttribute(){},querySelector(selector){return parts[selector]??={...node};},
    addEventListener(event,callback){listeners[event]=callback;},querySelectorAll(){return [];},
    getBoundingClientRect(){return {bottom:0};},showModal(){this.open=true;}};
  const main={...node};
  const env={module:{exports:{}},AbortController,document:{createElement:()=>main,body:{appendChild(){}}},
    fetch:async()=>({ok:true,json:async()=>d}),ReplayIntake:{openContrast:async k=>sent.push(k)},
    SequenceReview:{openEvent:async(...args)=>sent.push(args)}};
  vm.runInNewContext(fs.readFileSync(require.resolve("../static/js/growth.js"),"utf8"),env);
  await env.module.exports.open();
  const click=async grow=>listeners.click({target:{closest:()=>({dataset:{grow},isConnected:true})}});
  assert.match(parts[".gr-body"].innerHTML,/初次&lt;局&gt;/);
  assert.doesNotMatch(parts[".gr-body"].innerHTML,/hidden-id|digest|后续 · 第/);
  await click("event-0");
  assert.deepEqual(sent.pop(),["hidden-id",2,7,0,"digest"]);
  await click("metric-hand");
  assert.match(parts[".gr-practice"].outerHTML,/后续 · 第/);
  await click("event-0");
  assert.deepEqual(sent.pop(),["hidden-id",2,7,11,"digest"]);
  for(const key of ["riichi","call","threat","open","chase","guard"]){
    await click("scene-"+key);
    assert.match(parts[".gr-practice"].outerHTML,/对照盲练/);
    await click("contrast");
    assert.equal(sent.pop(),key);
    assert.doesNotMatch(growth.examples({...d,course:false},key,"first"),/对照盲练/);
  }
  assert.doesNotMatch(growth.examples(d,"discard","turn"),/对照盲练/);
  assert.equal(growth.examples(d,"riichi","first").includes("重打此手"),true);
});

test("empty opportunities do not produce rates, inaccessible samples or invalid text",()=>{
  const d=report();
  d.total.scenes.chase={...scene(39,6,4,3),hands:6,bad_hands:4,first:scene(6,0,4,0)};
  d.examples.chase=[{label:"南三",entry_id:"hidden",seat:2,hand:7,event:14,stamp:"digest",turn:6,start:1797210000}];
  assert.match(growth.examples(d,"chase","first"),/切换到「整局有无」/);
  assert.doesNotMatch(growth.examples(d,"chase","first"),/重打此手/);
  assert.match(growth.examples(d,"chase","hand"),/重打此手/);
  for(const metric of ["turn","first","hand"]){
    const rows=growth.sceneRows(d,"chase","all",metric);
    const east=growth.sceneRows({...d,scopes:[{...d.scopes[0],room:"玉东"}]},"call","all",metric);
    assert.doesNotMatch(east,/scene-chase|scene-place/);
    for(const k of tags)assert.doesNotMatch(rows+growth.focusPanel(d,k,metric)+growth.examples(d,k,metric),/NaN|undefined|Infinity|0 \/ 0/);
  }
});

test("markdown exports observations without identifiers, names as markup or concealed answers",()=>{
  const d=report();
  d.total.scenes.all={...scene(100,5,4,3),hands:30,bad_hands:4,repeated_hands:1,first:{n:30,bad:2,bad_games:2}};
  d.earlier.scenes.all=scene(20,3,4,2);
  const md=growth.markdown(d);
  assert.match(md,/均顺 2.45/);
  assert.match(md,/明显分歧 5 \/ 100 · 5.0%/);
  assert.match(md,/2 \/ 30 · 6.7%\|4 \/ 30 · 13.3%\|1/);
  assert.match(md,/缺谱不回填/);
  assert.match(md,/按开局时间分段/);
  assert.match(md,/前后段趋势 · 每局首次/);
  assert.match(md,/3 \/ 20 · 15.0%（4 场 20 局）/);
  assert.match(md,/不能据此推断因果/);
  assert.doesNotMatch(md,/secret-game|private-id|<x>|##prefix|NaN|undefined|Infinity/);
  assert.doesNotMatch(growth.markdown({...d,course:false}),/本机专项对照/);
});
