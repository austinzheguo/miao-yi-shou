const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ctx = vm.createContext({
  window: {addEventListener() {}}, document: {addEventListener() {}},
});
for (const file of ["table.js", "paipu_lib.js", "decision.js"]) {
  const src = fs.readFileSync(path.join(__dirname, "../static/js", file), "utf8");
  vm.runInContext(src, ctx, {filename:file});
}
const review = vm.runInContext("decisionReview",ctx);
const discard = (key, pai, q, extra={}) => ({
  action_idx:key, pai, mjai_type:key>=100 ? "reach" : "dahai", q, ...extra,
});
function make(all, board={}) {
  return {ranked:all.slice(0,2), all_legal:all, board};
}

test("a corrected ordinary mistake compares against the first choice and permits manual overrides", () => {
  const all=[discard(2,"3m",0),discard(1,"2m",-.5),discard(0,"1m",-2)];
  const pz=make(all);
  pz._practiceReview={choiceIdx:0};
  assert.equal(review.compare(pz,null),null);
  const view=review.compare(pz,all[0]);
  assert.equal(view.other,all[2]);
  assert.match(review.detail(view),/首答/);
  assert.equal(review.compare(pz,all[0],1).other,all[1]);
  assert.equal(review.compare(pz,all[1]).other,all[1]);
});

test("the two axes of a riichi decision are controlled independently", () => {
  const all = [discard(102,"3m",2),discard(2,"3m",.5),discard(100,"1m",.75),
               discard(0,"1m",-3,{is_actual:true})];
  const pz=make(all,{riichi_declared:[false,false,true,false]});
  const view=review.compare(pz,all[0]);
  assert.equal(view.chosen,all[0]);
  assert.equal(view.other,all[3]);
  assert.equal(view.topic,"切牌与立直");
  assert.deepEqual(Array.from(view.rows,r=>[r.plain.action_idx,r.reach.action_idx]), [[2,102],[0,100]]);
  assert.match(review.describe(view).join(""),/追立.*切三万都占优/);
  const html=review.detail(view);
  for (const value of ["1.500","1.250","5.000","原局","本次"]) assert.ok(html.includes(value));
  assert.equal(review.compare(pz,all[1],0).other,all[3]);
  assert.equal(pz.ranked.length,2);
});

test("same discard is a pure declaration choice and missing cells are never fabricated", () => {
  const all = [discard(0,"1m",3),discard(100,"1m",2),discard(2,"3m",1)];
  const v=review.compare(make(all),all[1]);
  assert.equal(v.topic,"立直判断");
  assert.match(review.describe(v).join(""),/只在是否立直.*不立直的评价高 1\.000/);
  const w=review.compare(make(all),all[2]);
  assert.equal(w.rows[1].reach,undefined);
  assert.match(review.detail(w),/class="dr-missing">—/);
  assert.doesNotMatch(review.describe(w).join(""),/都立直时/);
});

test("switching preferences, tied values and extremely close actions remain distinct", () => {
  const all=[discard(100,"1m",0),discard(0,"1m",-.3),discard(1,"2m",-.1),discard(101,"2m",-2)];
  const v=review.compare(make(all),all[1],1);
  const notes=review.describe(v).join("");
  assert.match(notes,/切一万，立直.*切二万，不立直/);
  assert.match(notes,/都立直时，切一万.*都不立直时，切二万/);
  const ties=[discard(1,"2m",0), discard(0,"1m",0),discard(3,"4m",-.000002),
              discard(2,"3m",-.3999999),discard(7,"8m",-.4)];
  const w=review.compare(make(ties),ties[1]);
  assert.equal(w.good.length,4);
  assert.match(review.describe(w).join(""), /同值|评价相同/);
  assert.match(review.detail(w), /同值首选/);
  assert.equal(review.gapText(.000002),"<0.001");
  assert.equal(review.gapText(.3999999),"<0.400");
  assert.equal(review.gapText(.4),"0.400");
});

test("red fives, visible counts, discard furiten and seat-specific genbutsu", () => {
  const all=[discard(13,"5p",0,{shanten:0,ukeire:0,effective_tiles:[],genbutsu_vs:[1]}),
             discard(35,"5pr",-1,{shanten:0,ukeire:0,discard_furiten:true,genbutsu_vs:[1]})];
  const pz=make(all,{riichi_declared:[false,true,true,false]});
  const v=review.compare(pz,all[1]);
  assert.equal(v.topic,"赤五取舍");
  const facts=review.visibleFacts(v).join("");
  assert.match(facts,/保留赤宝牌/);
  assert.match(facts,/赤五筒.*振听/);
  assert.match(facts,/五筒和赤五筒都是下家的现物/);
  assert.doesNotMatch(facts,/对家.*现物/);
  const html=review.detail(v);
  assert.match(html,/0 枚未见/);
  assert.doesNotMatch(html,/一定安全|必定|绝对安全/);
  pz.hidden_hands=[["4s"]];pz.ron_tiles=["5p"];pz.analysis={13:{mean_delta:8000}};
  assert.equal(review.detail(review.compare(pz,all[1])),html);
});

test("calls keep exact consumed tiles and do not assume an already open hand is closed", () => {
  const all=[{action_idx:45,mjai_type:"none",q:3},
    {action_idx:38,mjai_type:"chi",q:1,pai:"3p",consumed:["4p","5pr"]},
    {action_idx:200,mjai_type:"chi",q:.8,pai:"3p",consumed:["4p","5p"]}];
  const pz=make(all,{melds:[[{type:"ankan"}]]});
  const v=review.compare(pz,all[2]);
  assert.match(review.detail(v),/四筒、赤五筒/);
  assert.match(review.detail(v),/四筒、五筒/);
  assert.match(review.visibleFacts(v).join(""),/保留门清/);
  pz.board.melds[0].push({type:"pon"});
  assert.doesNotMatch(review.visibleFacts(v).join(""),/保留门清/);
});

test("unanswered and legacy puzzles are excluded; partial archives and labels are handled safely", () => {
  const all=[discard(0,"1m",2),{action_idx:42,q:1,mjai_type:"ankan",label:'<img src=x onerror="alert(1)">'}];
  const pz=make(all);
  assert.equal(review.compare(pz,null),null);
  assert.equal(review.compare({...pz,_legacyScores:true},all[1]),null);
  const html=review.detail(review.compare({...pz,comparison_partial:true},all[1]));
  assert.match(html,/仅比较存档/);
  assert.doesNotMatch(html,/<img src=x|0 枚未见/);
  assert.match(html,/&lt;img/);
});

test("a connection only advances the hand when listed as effective",()=>{
  const hand="1m 1m 3m 8m 9m 2p 9p 1s 2s 3s 5s 6s 9s S".split(" ");
  const board={human_hand:hand,round_label:"东1局",seat_winds:["东","南","西","北"],
    dora_markers:["7s"],melds:[[],[],[],[]],discards:[[],[{pai:"S"}],[],[]]};
  const a=discard(28,"S",0,{shanten:3,effective_tiles:[{pai:"7s",rem:3}]});
  const b=discard(26,"9s",-.2,{shanten:3,effective_tiles:[]});
  const facts=()=>review.connections(review.compare(make([a,b],board),b)).join("");
  assert.match(facts(),/未见7枚.*仅七索降向听.*客风.*河见1、未见2.*配对不降向听/);
  board.hidden_hands={opponent:["S","S"]};
  board.round_label="南1局";
  assert.match(facts(),/场风.*未见2.*刻子可作役牌/);
  assert.doesNotMatch(facts(),/安全/);
  board.seat_winds[0]="南";
  assert.match(facts(),/自风兼场风/);
});
test("open tenpai does not assert a legal win",()=>{
  const a=discard(2,"3m",0,{shanten:0,ukeire:3});
  const b=discard(1,"2m",-.1,{shanten:0,ukeire:3});
  const v=review.compare(make([a,b],{melds:[[{type:"chi"}],[],[],[]]}),b);
  assert.match(review.brief(v),/牌形听牌.*逐张核对役与振听/);
  a.ordinary_ron_yaku=[];
  b.ordinary_ron_yaku=["1p"];
  assert.match(review.brief(v),/未见待牌均无普通荣和役.*普通荣和有役：一筒.*另查振听/);
});
