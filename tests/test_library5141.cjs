const test=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");

function ui(){
  const nodes={paipuLibList:{},plSections:{},plPages:{},paipuSideBody:{dataset:{}}};
  const ctx=vm.createContext({window:{addEventListener(){}},document:{getElementById:id=>nodes[id]}});
  for(const f of ["table","paipu_lib"]){
    vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/js/"+f+".js"),"utf8"),ctx);
  }
  return {nodes,ctx,run:code=>vm.runInContext(code,ctx)};
}
const sample={category:"majsoul",source:"majsoul",ledger_version:"ledger-v2",id:"foreign",
  pov_seat:0,seats:[{seat:0,bad_count:1,bads:[{label:"东1",round_idx:1,ev_idx:2,actual:"x",best:"y",turn:1}]}]};

test("separate sources, page, expanded hand, clean state and empty state",()=>{
 const {ctx,nodes,run}=ui(),list=nodes.paipuLibList;
 ctx.rows=[...Array.from({length:28},(_,i)=>({...sample,id:"online"+i})),
   {...sample,id:"local",source:"dojo"},{...sample,id:"legacy",source:null,ms_uuid:"dojo_a"},
   {...sample,id:"saved",category:"play"},{...sample,id:"drill",category:"puzzle"},
   {...sample,id:"other",source:"tenhou"}];
 run("paipuLibEntries=rows;renderPaipuLibrary()");
 assert.equal(run("paipuLibFilter"),"majsoul");
 assert.doesNotMatch(nodes.plSections.innerHTML,/全部|何切/);
 assert.doesNotMatch(list.innerHTML,/data-entry-id="(?:local|saved|legacy|drill|other)"/);
 assert.equal((list.innerHTML.match(/data-entry-id=/g)||[]).length,25);
 run('libraryGoto(1);togglePaipuExpand("online26");togglePaipuCleanMode();setPaipuLibFilter("play")');
 assert.equal(run("paipuCleanMode"),false);
 assert.equal((list.innerHTML.match(/data-entry-id=/g)||[]).length,3);
 assert.match(list.innerHTML,/整场回放/);
 assert.match(list.innerHTML,/续局/);
 assert.doesNotMatch(list.innerHTML,/online|drill/);
 run('setPaipuLibFilter("tenhou")');
 assert.equal((list.innerHTML.match(/data-entry-id=/g)||[]).length,1);
 run('setPaipuLibFilter("majsoul")');
 assert.equal(run("libraryPage"),1);
 assert.equal(run("paipuLibExpandedId"),"online26");
 assert.match(list.innerHTML,/历史恶手（明显分歧） 1/);
 assert.match(list.innerHTML,/grade-explain/);
 assert.match(list.innerHTML,/grade-puzzle/);
 assert.match(list.innerHTML,/连练历史恶手/);
 run('paipuLibEntries=rows.filter(e=>e.source==="dojo");renderPaipuLibrary()');
 assert.match(list.innerHTML,/还没有雀魂牌谱/);
});

test("absent historical details are not silently converted to zero",()=>{
 const {ctx,nodes,run}=ui();
 ctx.row={...sample,seats:[{seat:0}]};
 run("paipuLibEntries=[row];togglePaipuExpand(row.id)");
 assert.match(nodes.paipuLibList.innerHTML,/未存/);
 assert.doesNotMatch(nodes.paipuLibList.innerHTML,/本场无明显分歧|grade-puzzle|恶手（明显分歧） 0/);
});

test("trend data does not change with snapshots, local AI, invalid POV or other records",()=>{
 const stats=require("../static/js/trend_stats.js");
 if(typeof stats.configure==="function")stats.configure({owner:10001,account:"a".repeat(24)});
 const match={...sample,account_key:stats.account,room_id:12,ruleset:"mjsoul",game_mode:"4p-red-half",
   seat_detected:true,ms_uuid:"synthetic",start_time:1797500000,score:25000};
 const extra=[{source:"dojo"},{category:"play"},{category:"puzzle"},{source:"tenhou"},
   {seat_detected:false},{seat_detected:null},{section:"play"},{personal_match:false},
   {account_key:"e".repeat(24)}].map((v,i)=>({...match,id:"other"+i,ms_uuid:"extra"+i,...v}));
 assert.equal(stats.timeline([match]).length,1);
 assert.deepEqual(stats.timeline(extra),[]);
 assert.deepEqual(stats.timeline([...extra,match,...extra]),stats.timeline([match]));
});
