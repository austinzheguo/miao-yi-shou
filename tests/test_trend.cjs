const test=require("node:test");
const assert=require("node:assert/strict");
const S=require("../static/js/trend_stats.js");
S.configure({owner:10001,account:"b".repeat(24)});
const refs=require("../static/data/trend_refs.json");
const {combine}=require("../scripts/build_trend_refs.cjs");
const metric=id=>S.metrics.find(m=>m.id===id);
const base={source:"majsoul",category:"majsoul",ruleset:"mjsoul",seat_detected:true,
  account_key:S.account,room_id:12,game_mode:"4p-red-half",pov_seat:0,
  id:"entry",filename:"a.json",ms_uuid:"match",score:25000,start_time:1750000000,created_at:1};
const round=(tiles=[],doras=["1z"])=>({type:"RecordNewRound",data:{tiles0:tiles,doras}});
const discard=(seat,tile,extra={})=>({type:"RecordDiscardTile",data:{seat,tile,...extra}});
const ri=(...tiles)=>discard(0,"9m",{isLiqi:true,tingpais:tiles.map(tile=>({tile}))});
const draw=tenpai=>({type:"RecordNoTile",data:{players:[{tingpai:tenpai},{},{},{}]}});
const abort={type:"RecordLiuJu",data:{}};
const ron=(delta,...seats)=>({type:"RecordHule",data:{hules:seats.map(seat=>({seat})),deltaScores:[delta]}});
const game=(...actions)=>({
  head:{accountId:S.owner,uuid:base.ms_uuid,startTime:base.start_time,config:{meta:{modeId:12}},
    players:[0,1,2,3].map(seat=>({seat,accountId:seat||S.owner})),
    finalResults:[3,2,1,0].map(seat=>({seat,partPoint1:25000}))},
  actions,rounds:actions.filter(a=>a.type==="RecordNewRound")
});
const summarize=(...actions)=>S.summarize(game(...actions),base);
const row=(n,lost)=>({c:{...Object.fromEntries(S.fields.map(k=>[k,0])),games:1,n,lost}});

test("rolling percentages pool opportunities instead of averaging per-game percentages",()=>{
  const records=[row(1,1),row(9,0),row(2,1),row(8,1)];
  const out=S.moving(records,metric("lost"),2);
  assert.deepEqual(out.map(p=>p.avg),[null,1/10,1/11,2/10]);
  assert.equal(S.aggregate(records,metric("lost"),2).avg,.2);
  assert.equal(S.aggregate(records,metric("lost"),2,2).avg,.1);
  assert.equal(S.aggregate(records,metric("lost"),2,3).avg,null);
  assert.throws(()=>S.moving(records,metric("lost"),0));
});
test("missing games break the line, but zero opportunities do not add a fake 0%",()=>{
  const records=[row(5,1),row(7,1),{},row(2,1),row(3,0)];
  assert.deepEqual(S.moving(records,metric("lost"),2).map(p=>p.avg),[null,2/12,null,null,.2]);
  assert.equal(S.aggregate(records,metric("lost"),3).avg,null);
  const samples=[{c:{open:0,ol:0}},{c:{open:0,ol:0}},{c:{open:3,ol:1}}];
  assert.deepEqual(S.moving(samples,metric("ol"),2).map(p=>p.avg),[null,null,1/3]);
});
test("timeline keeps account, seat and score boundaries, de-duplicates and preserves catalog gaps",async()=>{
  const rec=(uuid,t)=>({uuid,start_time:t,seat:0,scores:[25000]});
  const catalog={...base,records:[rec("gap",base.start_time-1),rec("match",base.start_time)]};
  for(const patch of [{account_key:"other"},{room_id:16},{seat_detected:false},{converted:true},
    {pov_seat:4},{game_mode:"4p-red-east"},{source:"tenhou"},{start_time:0}])
    assert.equal(S.eligible({...base,...patch}),false);
  for(const patch of [{score:14000},{pov_seat:1},{start_time:base.start_time-4}])
    assert.ok(!S.timeline([{...base,...patch}],[catalog])[1].entry);
  const latest={...base,id:"new",ms_uuid:"extra",start_time:base.start_time+1,created_at:0};
  const other={...catalog,account_key:"other",records:[rec("bad",base.start_time)]};
  const replacement={...base,id:"replacement",created_at:2};
  const records=S.timeline([latest,replacement,base],[catalog,other]);
  assert.deepEqual(records.map(x=>x.entry?.id),[undefined,"replacement","new"]);
  assert.notEqual(await S.key(base),await S.key(replacement));
  assert.notEqual(await S.key(base),await S.key({...base,filename:"b.json"}));
});
test("only exhaustive draws count and a concealed kan is not a call",()=>{
  const c=summarize(round(),{type:"RecordAnGangAddGang",data:{seat:0,type:3,tiles:"1s"}},draw(true),
    round(),abort,round(),draw(false));
  assert.equal(c.open,0);
  assert.deepEqual([c.n,c.draw,c.tenpai,c.rank,c.top],[3,2,1,1,1]);
  assert.equal(S.value(c,metric("tenpai")),.5);
  assert.ok(!S.valid({...c,tenpai:3}));
  assert.ok(!S.valid({...c,rank:4}));
});
test("riichi waits count unseen tiles at declaration, folding red fives and counting the called tile once",()=>{
  const call={type:"RecordChiPengGang",data:{seat:2,tiles:["4p","0p","6p"],froms:[2,1,2]}};
  const one=(tiles,doras)=>[round(tiles,doras),discard(1,"0p"),call,ri("2p","5p","0p"),draw(true)];
  const c=summarize(...one(["2p"]),...one(["2p"],["5p"]),...one(["2p","2p"]));
  assert.deepEqual([c.ri,c.good,c.multi,c.open],[3,1,3,0]);
});
test("a double ron costs the full payment and counts as one deal-in, declaration timing is retained",()=>{
  const c=summarize(round(),ri("4p"),ron(-6000,2,3),
    round(),ri("4s"),discard(2,"3s"),discard(0,"8m"),ron(-2000,1),
    round(),{type:"RecordChiPengGang",data:{seat:0}},discard(0,"9s"),ron(-12000,1));
  assert.deepEqual([c.lost,c.ol,c.rl,c.rlLate,c.cost,c.rout],[3,1,2,1,20000,9000]);
  assert.equal(S.value(c,metric("shareO")),1/3);
  assert.equal(S.value(c,metric("ol")),1);
});
test("own riichi stick is removed from the riichi win once",()=>{
  const c=summarize(round(),ri("3p"),discard(1,"3p"),ron(9000,0),
    round(),discard(2,"4s"),ron(1300,0));
  assert.deepEqual([c.points,c.rin,c.win,c.dama,c.rw],[9300,8000,2,1,1]);
});
test("incomplete, mismatched and wrong-account native archives are rejected",()=>{
  assert.throws(()=>summarize(round()));
  assert.throws(()=>summarize(round(),ri(),draw(true)));
  assert.throws(()=>summarize(round(),round(),abort));
  const g=game(round(),abort);
  for(const patch of [{accountId:55},{uuid:"other"},{startTime:0},{config:{meta:{modeId:16}}}])
    assert.throws(()=>S.summarize({...g,head:{...g.head,...patch}},base));
  g.head.players[0].accountId=77;
  assert.throws(()=>S.summarize(g,base));
});
test("each metric has two finite baselines and an explanation",()=>{
  assert.equal(new Set(S.metrics.map(m=>m.id)).size,38);
  assert.equal(S.metrics.filter(m=>m.source).length,37);
  assert.ok(refs.all.players>refs.elite.players && refs.elite.players>0);
  for(const m of S.metrics){
    assert.ok(m.tip && m.definition && S.groups[m.group]);
    for(const cohort of [refs.all,refs.elite]) assert.ok(Number.isFinite(cohort.values[m.id]),m.id);
  }
});
test("the throne benchmark weights each conditional metric by its own denominator",()=>{
  function group(open,ol) {
    const extended=Object.fromEntries(S.metrics.filter(m=>m.source).map(m=>[m.source,.2]));
    Object.assign(extended,{count:100,立直和了:5,副露率:open,副露后放铳率:ol});
    return {num_players:1,basic:{count:10,negative_rate:.1,avg_rank:2.5,rank_rates:[.2,.3,.3,.2]},extended};
  }
  const result=combine([group(.1,.3),group(.4,.1)]);
  assert.equal(result.values.ol,7/50);
  assert.equal(result.values.open,.25);
  assert.throws(()=>combine([]));
});
