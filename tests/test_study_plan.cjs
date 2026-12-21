const test=require("node:test");
const assert=require("node:assert/strict");
const plan=require("../static/js/study_plan.js");
const day="2026-12-13";
function game(num,player="练习者"){
  const name=player,id="game"+num;
  const account_key=({"练习者":"1","另一个人":"2","席上客":"3"})[player]?.repeat(24);
  return {
    id,account_key,source:"majsoul",ruleset:"mjsoul",category:"majsoul",pov_seat:2,created_at:num,
    seats:[{seat:0,name:"其他人",by_topic:{call:{decisions:999,bad_count:999}}},
      {seat:2,name,by_topic:{call:{decisions:10,bad_count:1},pressure:{decisions:20,bad_count:1},
        win:{decisions:1,bad_count:1},discard:{decisions:40,bad_count:1}},
        bads:["call","pressure","win","discard"].map((topic,i)=>({
          study_key:id+"-"+i,topic,round_idx:i===3?1:i,avoid_four:i===1,q_loss:i+1
        }))}]
  };
}
const group=xs=>plan.groups(xs)[0].games;
const history=(due,misses=0)=>({last:"2026-12-11",due,misses,attempts:2,good:2-misses,
  streak:misses?0:2,assisted:0,verdict:misses?"bad":"ok"});

test("groups by the selected perspective only and isolates missing players",()=>{
  const rows=[game(1),game(2),game(3,"另一个人"),game(4,""),game(5,""),{...game(6),seat_detected:false},
    {...game(7),ruleset:"tenhou"},{...game(8),source:"dojo"},{...game(9),category:"puzzle"}];
  const groups=plan.groups(rows);
  assert.deepEqual(groups.map(x=>x.games.length),[2,1,1,1,1]);
  const r=plan.summarize(groups[0].games,{},day);
  assert.equal(r.n,142);
  assert.equal(r.bad,8);
  assert.equal(r.fresh,8);
  assert.equal(r.focus,"call"); // 2/20, not 2/2 winning opportunities
  assert.equal(plan.summarize(groups[1].games,{},day).focus,undefined);
});
test("a single game cannot establish a recurring weakness, even with many opportunities",()=>{
  const e=game(1);
  e.seats[1].by_topic={call:{decisions:300,bad_count:30}};
  assert.equal(plan.summarize(group([e]),{},day).focus,undefined);
});
test("due before new, earlier dates before later, no duplicate hand across topics",()=>{
  const rows=[game(2),game(3),game(4)];
  const r=plan.summarize(group(rows),{
    "game3-1":history("2026-12-10"),"game2-0":history(day,2),"game3-2":history("2026-12-15")
  },day);
  assert.equal(r.fresh,9);assert.equal(r.due,2);assert.equal(r.next,"2026-12-15");
  const mixed=plan.plan(r,"all","all",15);
  assert.deepEqual(mixed.slice(0,2).map(x=>x.key),["game3-1","game2-0"]);
  assert.equal(mixed.length,new Set(mixed.map(x=>x.entry_id+"/"+x.round)).size);
  assert.ok(!mixed.some(x=>x.key==="game3-2"));
  assert.equal(plan.plan(r,"late","due",10).length,1);
  assert.equal(plan.plan(r,"call","new",10).length,2);
  assert.equal(plan.plan(r,"pressure","all",2).length,2);
});
test("new cards prioritize the recurring topic and cycle across replays",()=>{
  const r=plan.summarize(group([game(1),game(2),game(3)]),{},day);
  const batch=plan.plan(r,"all","all",5);
  assert.equal(batch.length,5);
  assert.ok(batch.slice(0,3).every(t=>t.topic==="call"));
  assert.equal(new Set(batch.slice(0,3).map(t=>t.entry_id)).size,3);
  assert.equal(plan.plan(r,"late","all",5).length,3);
  assert.equal(plan.plan(r,"all","due",5).length,0);
});
test("only first answers for the current local day appear, assisted work is separate",()=>{
  const p={"game1-1":{...history("2026-12-16"),last:day},
           "game1-2":{...history("2026-12-14"),last:day,verdict:"assisted",assisted:1},
           "game1-3":history(day,1)};
  const r=plan.summarize(group([game(1)]),p,day);
  assert.deepEqual([r.good,r.today,r.helped,r.due,r.fresh],[1,1,1,1,1]);
  const h=plan.history(r.tasks);
  assert.deepEqual([h.attempts,h.good,h.helped],[6,5,1]);
  assert.equal(h.groups.reduce((s,t)=>s+t.streaks,0),2);
});
test("missing annotations and stale keys cannot schedule an unrelated card",()=>{
  const e=game(1);
  e.seats[1].bads.push({...e.seats[1].bads[0]},null,{topic:"not-a-topic",study_key:"other"});
  delete e.seats[1].bads[1].study_key;
  const r=plan.summarize(group([e]),{unknown:history(day)},day);
  assert.equal(r.fresh,3);
  assert.equal(r.due,0);
  assert.equal(plan.plan(r,"late","all",5).length,0);
});

test("missing-seat aliases, including native replay placeholders, never establish a weakness",()=>{
  for(const name of ["席0","席位 3","Player 1","匿名","玩家2","CPU"]){
    const groups=plan.groups([game(1,name),game(2,name)]);
    assert.equal(groups.length,2);
    assert.ok(groups.every(g=>g.unknown && g.games.length===1));
  }
  assert.equal(plan.groups([game(1,"席上客"),game(2,"席上客")]).length,1);
});

test("a native replay and linked reports count once for a given seat",()=>{
  const native={...game(1),ms_uuid:"match1"};
  const linked={...game(2),ms_uuid:"match1",report_key:"report1",converted:true};
  const unlinked={...game(0),ms_uuid:"report1",converted:true};
  const games=group([unlinked,linked,native,native]);
  assert.equal(games.length,1);
  assert.equal(games[0].entry,native);
  assert.equal(plan.summarize(games,{},day).focus,undefined);
  const other={...game(3),pov_seat:1,ms_uuid:"match1"};
  other.seats[1].seat=1;
  other.seats[1].name="对家";
  other.account_key="4".repeat(24);
  assert.equal(plan.groups([native,other]).length,2);
});

test("invalid seat data does not block the other replays or distort topic totals",()=>{
  const damaged=[null,{...game(1),seats:{}},{...game(2),seats:[null]},game(3),game(4),game(5),game(6)];
  damaged[3].seats[1].bads={};
  damaged[4].seats[1].by_topic.call=null;
  damaged[5].seats[1].decisions=900;
  damaged[6].seats[1].bad_count=3;
  const valid=game(7);
  const games=group([...damaged,valid]);
  assert.deepEqual(games.map(x=>x.entry),[valid]);
  const r=plan.summarize(games,{},day);
  assert.deepEqual([r.n,r.bad,r.fresh],[71,4,4]);
});

test("rotation respects due date and failed attempts before interleaving games",()=>{
  const report={tasks:[
    {key:"late",ready:true,row:history(day,2),entry_id:"b",round:2,gap:30},
    {key:"once",ready:true,row:history("2026-12-12",1),entry_id:"a",round:1,gap:10},
    {key:"twice",ready:true,row:history("2026-12-12",2),entry_id:"a",round:2,gap:5},
    {key:"also",ready:true,row:history("2026-12-12"),entry_id:"c",round:1,gap:40}
  ]};
  assert.deepEqual(plan.plan(report,"all","all",4).map(t=>t.key),["twice","once","also","late"]);
});

test("only rotate among equal priorities, excluding duplicate hands before rotation",()=>{
  const make=(id,round,gap,topic="call")=>({entry_id:id,round,gap,topic,ready:true});
  const report={focus:"call",tasks:[make("a",0,10),make("a",0,9),make("a",1,8),
    make("b",0,7),make("c",0,50,"discard"),make("b",1,4)]};
  const batch=plan.plan(report,"all","new",5);
  assert.deepEqual(batch.map(t=>t.gap),[10,7,8,4,50]);
  assert.deepEqual(plan.plan(report,"all","all",3).map(t=>t.gap),[10,7,8]);
});

const epoch=1797509627;
const catalog=()=>({account_key:"1".repeat(24),room_id:12,game_mode:"4p-red-half",as_of:"2026-12-17",
  records:Array.from({length:220},(_,i)=>({uuid:"match-"+i,start_time:epoch-i*1000,seat:2})).reverse()});
const saved=i=>({...game(i),ms_uuid:"match-"+i,room_id:12,game_mode:"4p-red-half",start_time:epoch-i*1000});

test("account identity follows a rename and isolates identical nicknames and unverified seats",()=>{
  const rows=[saved(1),saved(2),saved(3),saved(4),saved(5),saved(6)];
  rows[0].seats[1].name="改名了";
  rows[2].account_key="a".repeat(24);
  rows[3].account_key="";
  delete rows[4].account_key;
  rows[5].seat_detected=false;
  const groups=plan.groups(rows,[catalog()]);
  assert.deepEqual(groups.map(g=>g.games.length),[2,1,1,1,1]);
  assert.equal(groups[0].name,"改名了");
  assert.equal(groups[1].unknown,false);
  assert.ok(groups.slice(2).every(g=>g.unknown));
});

test("the snapshot is truncated before the local intersection, even for out-of-order imports",()=>{
  const rows=[0,49,50,99,100,199,200,201,219,-1].map(saved);
  const c=catalog();
  c.records.push({...c.records.at(-1)});
  const g=plan.groups(rows,[c])[0];
  const get=range=>plan.scope(g,"all","all",range);
  const ids=s=>s.games.map(x=>x.entry.id);
  assert.deepEqual(ids(get("recent")),["game219","game201","game200","game199","game100"]);
  assert.deepEqual(ids(get("local-50")),["game-1","game0","game49","game50","game99",
    "game100","game199","game200","game201","game219"]);
  assert.deepEqual(ids(get("snap-12-50")),["game0","game49"]);
  assert.deepEqual(ids(get("snap-12-100")),["game0","game49","game50","game99"]);
  assert.deepEqual(ids(get("snap-12-200")),["game0","game49","game50","game99","game100","game199"]);
  assert.equal(get("snap-12-200").coverage[0].newer,1);
  assert.deepEqual(ids(get("game219")),["game219"]);
  assert.equal(plan.clock(epoch),"2026-12-17 20:13");
  assert.equal(plan.clock(null),"");
});

test("converted reports need an exact UUID, confirmed matching seat, room and length",()=>{
  const convert=i=>({...saved(i),account_key:"",start_time:null,room_id:null,
    room:"玉之间 · 半庄",converted:true,seat_detected:true});
  const entries=Array.from({length:7},(_,i)=>convert(i));
  entries[1].seat_detected=false;
  entries[2].pov_seat=0;
  entries[2].seats=[{...entries[2].seats[1],seat:0}];
  entries[3].room="金之间 · 半庄";
  entries[4].game_mode="4p-red-east";
  entries[5].ms_uuid="unknown";
  entries[6].start_time=epoch;
  const groups=plan.groups(entries,[catalog()]);
  const g=groups[0];
  assert.equal(g.games.length,1);
  assert.equal(g.games[0].start,epoch);
  assert.equal(g.games[0].entry.start_time,null);
  assert.equal(plan.scope(g,"玉之间","4p-red-half","snap-12-50").games.length,1);
  assert.ok(groups.slice(1).every(g=>g.unknown));
  assert.equal(groups.length,7);
});

test("room and length filter both practice and catalog, unknown dates stay local",()=>{
  const rows=Array.from({length:54},(_,i)=>saved(i));
  rows[0].room_id=9;
  delete rows[0].game_mode;
  rows[1].room_id=11;
  rows[1].game_mode="4p-red-east";
  rows[2].start_time=null;
  rows[2].ms_uuid="not-in-sample";
  rows[3].room="玉の間 · 半荘";
  delete rows[3].room_id;
  delete rows[3].game_mode;
  const g=plan.groups(rows,[catalog()])[0];
  const get=(room,length,range)=>plan.scope(g,room,length,range);
  assert.equal(get("金之间","all","all").coverage.length,0);
  assert.deepEqual(get("金之间","all","all").lengths,["4p-red-half"]);
  assert.equal(get("玉之间","4p-red-east","all").games.length,1);
  assert.equal(get("玉之间","4p-red-half","all").games.length,52);
  assert.equal(get("玉之间","4p-red-half","local-50").games.length,50);
  assert.equal(get("玉之间","4p-red-half","local-100").games.length,51);
  assert.equal(get("玉之间","4p-red-half","local-100").missing,1);
  assert.equal(get("玉之间","4p-red-half","snap-12-50").games.length,47);
  assert.equal(get("玉之间","4p-red-half","game1").range,"all");
});

test("deduplication resolves linked report chains independently of import order",()=>{
  const native=saved(1);
  const report={...saved(10),ms_uuid:"alias",converted:true};
  const link={...saved(0),ms_uuid:native.ms_uuid,report_key:"alias",converted:true};
  for(const sequence of [[link,report,native],[native,report,link],[report,link,native]]){
    const [g]=plan.groups(sequence,[catalog()]);
    assert.deepEqual(g.games.map(x=>x.entry.id),[native.id]);
    assert.equal(plan.scope(g,"all","all","snap-12-50").games[0].entry,native);
  }
});
