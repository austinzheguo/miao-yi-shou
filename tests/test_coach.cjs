
const test=require("node:test");
const assert=require("node:assert/strict");
const coach=require("../static/js/coach.js");
global.Q_BEST_MAX=.4;
const cut=(pai,q,action_idx)=>({mjai_type:"dahai",pai,q,action_idx});
const row=(...all_legal)=>({all_legal});

test("group by distinct hands across replays, favor suggested topic and keep every source",()=>{
  const it=(topic,hand,gap)=>({topic,hand,gap,code:topic+"_example",key:String(gap)});
  const groups=coach.groups([
    {entry_id:"A",items:[it("riichi",0,1),it("call",1,9),it("call",1,8),it("pressure",2,2)]},
    {entry_id:"B",items:[it("pressure",2,3)]},
  ],"riichi");
  assert.deepEqual(groups.map(t=>[t.topic,t.hands.size,t.sources.length,t.loss]),
    [["riichi",1,1,1],["pressure",2,2,5],["call",1,2,17]]);
  assert.deepEqual(groups[1].sources.map(x=>x.entry_id),["A","B"]);
});
test("use the original mistake only when the new answer was close to best",()=>{
  const actual={is_actual:true,action_idx:3}, fresh={action_idx:2};
  const p={all_legal:[actual,fresh],diagnoses:{3:{grade:"bad"},2:{grade:"ok"}}};
  assert.equal(coach.sourcePick(p,fresh),actual);
  p.diagnoses[2].grade="mid";
  assert.equal(coach.sourcePick(p,fresh),fresh);
  p.diagnoses={3:{grade:"mid"},2:{grade:"ok"}};
  assert.equal(coach.sourcePick(p,fresh),fresh);
});
test("only the bottom pair in the last hand or overtime has the variation shortcut",()=>{
  const init_state={round_wind:0,oya:3};
  const p={replay:{ruleset:"mjsoul",game_mode:"4p-red-half",init_state},board:{seat_ranks:[3,1,2,4]}};
  assert.equal(coach.canVary(p),false);
  init_state.round_wind=1;
  assert.equal(coach.canVary(p),true);
  init_state.round_wind=2;init_state.oya=1;
  assert.equal(coach.canVary(p),true);
  p.board.seat_ranks=[2,1,3,4];
  assert.equal(coach.canVary(p),false);
  p.replay.game_mode="4p-red-east";init_state.round_wind=0;init_state.oya=3;
  p.board.seat_ranks=[4,1,3,2];
  assert.equal(coach.canVary(p),true);
  p.replay.ruleset="tenhou";
  assert.equal(coach.canVary(p),false);
});
test("use ranks even for a tie and a non-adjacent rival",()=>{
  assert.equal(coach.margin({scores:[12800,45000,29400,12800],seat_ranks:[4,1,2,3]}),"4位 · 同点");
  assert.equal(coach.margin({scores:[11000,45000,14700,29300],seat_ranks:[4,1,3,2]}),"4位 · 落后3,700");
});
test("a change in top move can still leave a common good action",()=>{
  const a=row(cut("5pr",0,1),cut("5p",-.4,3)), b=row(cut("5p",0,1),cut("5pr",-.2,5));
  const c=row(cut("5p",0,8),cut("5pr",-.4,1));
  assert.match(coach.contrast([a,a,a]),/首选相同/);
  assert.match(coach.contrast([a,b,b]),/都算妙手/);
  assert.match(coach.contrast([a,b,c]),/妙手完全不同/);
  assert.deepEqual(coach.across([a,b,c],a.all_legal[0]),[0,.2,.4]);
});
test("compare concrete calls even when the legal IDs and consumed order change",()=>{
  const chi=(a,b,q)=>({mjai_type:"chi",pai:"3m",consumed:[a,b],q});
  const pick=chi("5mr","4m",0);
  const rows=[row(pick),row(chi("4m","5m",0),chi("4m","5mr",-.5)),row(chi("5m","4m",0))];
  assert.deepEqual(coach.across(rows,pick),[0,.5,null]);
});

test("a South hand may be overtime in East games",()=>{
  const board={round_label:"南1局"};
  assert.equal(coach.modeText({board,game_mode:"4p-red-east"}),"东风战延长");
  assert.equal(coach.modeText({board,game_mode:"4p-red-half"}),"半庄");
  board.round_label="西2局";
  assert.equal(coach.modeText({board,game_mode:"4p-red-half"}),"半庄延长");
});

test("compare matched practice and delayed attempts only for the same skill",()=>{
  const unit={mode:"similar",focus:"riichi_decision",label:"是否立直",n:2,good:1};
  const rows=coach.transferRows([unit,{...unit,level:"close"},{...unit,mode:"check",good:0},
    {...unit,mode:"variation"},{...unit,focus:"",label:null},
    {...unit,focus:"call_method"},{...unit,focus:"call_both",mode:"check"}]);
  assert.deepEqual(rows,[{name:"是否立直",similar:{n:4,good:2},check:{n:2,good:0}},
    {name:"多种鸣法与跳过",similar:{n:2,good:1},check:{n:2,good:1}}]);
});
