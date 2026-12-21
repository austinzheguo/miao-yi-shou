const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const placement = require("../static/js/placement.js");
const study = require("../static/js/match_study.js");

test("ron on declaration and ron after acceptance have separate thresholds", () => {
  const board={round_label:"南4局", scores:[18000,21800,32200,28000], oya:1,
    honba:0, kyotaku:0, pending_riichi:1, riichi_declared:[false,true,false,false]};
  const now=placement.situation(board,{pov_seat:2});
  const later=placement.afterDeclaration(now);
  function routes(ctx) {
    return [1,2].map(seat=>placement.minimum(ctx,0,seat,3).points);
  }
  assert.deepEqual(routes(now), [2000,3900]);
  assert.deepEqual(routes(later), [1000,2000]);
  assert.equal(later.pot,1);
  assert.equal(later.scores[1],20800);
  assert.equal(now.scores[1],21800);
  assert.equal(placement.afterDeclaration(later),later);
});

test("extension with a non-leading dealer win can continue above 30000", () => {
  const ctx=placement.situation({round_label:"西2局",scores:[30500,22500,19500,27500],
    oya:1,honba:1,kyotaku:0});
  const result=placement.settle(ctx,1,2,{points:2000});
  assert.deepEqual(result.scores,[30500,24800,17200,27500]);
  assert.equal(result.final,false);
  assert.equal(result.next,"庄家连庄");
  assert.equal(placement.settle(ctx,1,2,{points:12000}).final,true);
  assert.equal(placement.settle(ctx,2,1,{points:3900}).final,true);
});

const options = [{action_idx:4},{action_idx:45}];
function pair() {
  const common={perspective:"public",ruleset:"mjsoul",horizon:"match",n_rollouts:4,n_attempted:5,continued:2};
  const first={...common,action_idx:4,other_idx:45,counts:[1,0,1,2],score_total:87500,
    adjustment_total:-11,pairs:[[3,2,2,-6,20],[0,3,1,25,625],[2,2,1,0,0]]};
  const second={...common,action_idx:45,other_idx:4,counts:[0,0,3,1],score_total:69000,
    adjustment_total:-30,pairs:[[2,3,2,6,20],[3,0,1,-25,625],[2,2,1,0,0]]};
  return {first,second};
}
test("recomputes both mean and paired standard error from individual outcomes", () => {
  const p=pair();
  study.validate({"public-4-45":p},options);
  for(const orbs of [false,true]){
    const table=orbs?[0.5,0.2,-0.2,-0.5]:[125,60,-5,-180];
    const r=study.comparison(p,table,orbs);
    const points=(rank,adj)=>table[rank]+(orbs?0:adj);
    const a=[points(3,-9),points(3,-10),points(0,13),points(2,-5)];
    const b=[points(2,-7),points(2,-6),points(3,-12),points(2,-5)];
    const diffs=a.map((v,i)=>v-b[i]);
    const avg=xs=>xs.reduce((s,x)=>s+x,0)/xs.length;
    assert.ok(Math.abs(r.first-avg(a))<1e-10);
    assert.ok(Math.abs(r.second-avg(b))<1e-10);
    assert.ok(Math.abs(r.delta-avg(diffs))<1e-10);
    assert.ok(Math.abs(r.se-Math.sqrt(avg(diffs.map(x=>(x-avg(diffs))**2))/3))<1e-10);
    assert.equal(r.onlyA,2);
    assert.equal(r.onlyB,1);
  }
});

test("reject asymmetric pairs and mixed score records on restore",()=>{
  for(const change of [
    p=>p.first.n_attempted=3,
    p=>p.first.pairs[0][4]=3,
    p=>p.second.adjustment_total++,
    p=>p.second.ruleset="tenhou",
    p=>p.first.counts=[1,0,2,1],
    p=>p.first.horizon="hand",
    p=>p.first.pairs[0][0]=5,
    p=>p.second.action_idx=7,
    p=>p.first.score_total++,
    p=>p.first.score_total=89100,
    p=>p.second.score_total=66300,
    p=>{p.first.adjustment_total+=100; p.second.adjustment_total+=100;},
    p=>{p.first.pairs[0][4]++; p.second.pairs[0][4]++;},
    p=>{p.first.pairs[1][4]+=2; p.second.pairs[1][4]+=2;},
  ]) {
    const p=pair();
    change(p);
    assert.throws(()=>study.validate({"public-4-45":p},options));
  }
});

test("score rounding endpoints are valid, unreachable comparisons and mixed rules are rejected",()=>{
  const p=pair();
  p.first.score_total=89000; // no rounding
  p.second.score_total=66400; // four upward adjustments of 900
  study.validate({"public-4-45":p}, options);
  assert.throws(()=>study.validate({"public-45-4":{first:p.second,second:p.first}}, options));
  const other=pair();
  for (const r of [other.first,other.second]) r.perspective="original";
  const results={"public-4-45":p,"original-4-45":other};
  study.validate(results, options);
  for (const r of [other.first,other.second]) r.ruleset="tenhou";
  assert.throws(()=>study.validate(results, options));
});

test("an empty ready response never erases a prior result or marks a new comparison as saved",async()=>{
  const stored=pair(), empty=pair();
  for (const r of [empty.first,empty.second]) Object.assign(r,{
    n_rollouts:0, n_attempted:40, continued:0, score_total:0, adjustment_total:0,
    counts:[0,0,0,0], pairs:[],
  });
  const key="public-4-45";
  const pz={puzzle_id:"example",match_results:{[key]:stored}};
  let next=empty;
  const env={
    pzData:pz, pzRevealed:true, stopPuzzlePoll(){}, renderPuzzle(){},
    document:{querySelector:()=>null}, paipuHtml:String,
    decisionReview:{
      selected:()=>({list:options,best:options[0],other:options[1]}),
      moveName:o=>String(o.action_idx),
    },
    RankPoints:require("../static/js/rank_points.js"),
    fetch:async url=>({ok:true,json:async()=>url==="/api/puzzle_deep_analysis"
      ? {analysis_id:"test",horizon:"match"}
      : {status:"ready",data:{4:next.first,45:next.second}}}),
  };
  const source=fs.readFileSync(require.resolve("../static/js/match_study.js"),"utf8");
  const ui=vm.runInNewContext(source+"\nMatchStudy",env);
  const view=()=>ui.view(pz,{}, {east:false},{level:"雀豪1",room:"玉",all:false},"玉南");
  await ui.start(pz,{});
  assert.equal(ui.running(pz),false);
  assert.equal(pz.match_results[key],stored);
  assert.match(view(),/40 组均未成对完成。已保留上次 4 组/);
  pz._terminalMode="original";
  assert.doesNotMatch(view(),/已保留/);
  for(const r of [empty.first,empty.second]) r.perspective="original";
  await ui.start(pz,{});
  assert.deepEqual(Object.keys(pz.match_results),[key]);
  assert.match(view(),/40 组均未成对完成。请重新推演/);
  assert.doesNotMatch(view(),/已算/);
  pz._terminalMode="public";
  next=pair();
  assert.match(view(), /固定 200 组/);
  for (const r of [next.first,next.second]) {
    r.n_rollouts=200;r.n_attempted=205;r.continued*=50;
    r.score_total*=50;r.adjustment_total*=50;
    r.counts=r.counts.map(n=>n*50);
    r.pairs=r.pairs.map(([a,b,n,d,s])=>[a,b,n*50,d*50,s*50]);
  }
  await ui.start(pz,{});
  assert.equal(pz.match_results[key].first,next.first);
  assert.doesNotMatch(view(),/均未成对完成/);
});

test("late open hands carry a sampling warning only for public resampling",()=>{
  const board={live_left:7,melds:[[],[],[{type:"pon"}],[]]};
  assert.match(study.samplingNote(board,"public"),/听牌/);
  assert.equal(study.samplingNote(board,"original"),"");
  assert.equal(study.samplingNote({...board,live_left:33},"public"),"");
  board.melds[2][0].type="ankan";
  assert.equal(study.samplingNote(board,"public"),"");
});
