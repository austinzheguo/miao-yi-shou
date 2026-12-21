const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ctx = vm.createContext({
  window:{addEventListener(){}}, document:{addEventListener(){}},
  AbortController, setTimeout, clearTimeout,
});
for (const file of ["table.js","paipu_lib.js","shape_review.js","decision.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/js",file),"utf8"),ctx,{filename:file});
}
const shape = vm.runInContext("ShapeReview",ctx);
const review = vm.runInContext("decisionReview",ctx);

function question() {
  const ranked = ["8p","3s"].map((pai,i) => ({action_idx:i,pai,q:-i,mjai_type:"dahai",shanten:1}));
  const pz = {ranked, board:{
    human_hand:"1m 2m 3m 4m 5mr 6m 7m 8p 3s 4s 5s".split(" "),
    melds:[[{type:"chi",tiles:["1p","2p","3p"],extra:"secret"}], [], [], []],
    discards:[[{pai:"4s",called:false,tag:"secret"}], [], [], []],
    dora_markers:["F"], scores:[1,2,3,4], opp_hands:["secret"], wall:"secret",
  }};
  return {pz,pick:ranked[1],view:review.compare(pz,ranked[1])};
}

const strong = {cuts:["5mr"],tiles:[{pai:"4p",rem:3}],unseen:3,clean:3};
const weak = {cuts:["4m"],tiles:[{pai:"4s",rem:0,source:"river"},{pai:"1s",rem:4}],
  unseen:4,furiten:true,clean:0};
const data = {
  sides:["8p","3s"].map(cut => ({cut,shanten:1,only:[],unseen:7})),
  shared:[{pai:"3m",rem:3},{pai:"9m",rem:4}],
  draws:[{pai:"3m",choices:[[strong],[strong]]},{pai:"9m",choices:[[strong,weak],[weak]]}],
};

test("only distinct revealed discards with complete visible facts enable the panel", () => {
  const {pz,pick,view} = question();
  assert.equal(review.compare(pz,null),null);
  assert.match(review.detail(view), /dr-shape/);
  assert.equal(shape.panel(null),"");
  assert.equal(shape.panel({...view,rows:view.rows.slice(0,1)}),"");
  const body = shape.payload(view);
  assert.deepEqual(Object.keys(body).sort(),["dora_markers","first","hand","melds","rivers","second"]);
  assert.doesNotMatch(JSON.stringify(body),/secret|ranked|scores|wall/);
  pz.board.discards = [];
  assert.doesNotMatch(review.detail(review.compare(pz,pick)), /dr-shape/);
});

test("selects a revealing draw, names red cuts, exhausted waits and furiten explicitly", () => {
  const {view} = question();
  const html = shape.comparison(data,view);
  assert.match(html,/同摸九万/);
  assert.match(html,/3 对 0/);
  assert.match(html,/牌河有四索.*舍牌振听/);
  assert.match(html,/再切赤五万/);
  assert.match(html,/已副露/);
  assert.match(html,/×0/);
  assert.match(html,/另有 1 种切法/);
  assert.match(shape.forecast(data,data.draws[0]),/3 对 3/);
  view.board.live_left = 0;
  assert.doesNotMatch(shape.comparison(data,view),/sr-draw/);
});

function dom() {
  const listeners = {};
  const body = {innerHTML:""};
  const root = {isConnected:true,open:false,querySelector:()=>body,
    addEventListener:(evt,fn)=>listeners[evt]=fn};
  return {host:{querySelector:()=>root},body,root,listeners};
}
const tick = () => new Promise(resolve=>setImmediate(resolve));

test("opening is lazy, switching away or closing cannot populate stale details", async () => {
  const {view} = question();
  const {root,body,host,listeners} = dom();
  const calls = [];
  ctx.fetch = (url,opts) => new Promise(resolve => calls.push({url,opts,resolve}));
  shape.mount(host,view,false);
  assert.equal(calls.length,0);
  root.open = true;
  listeners.toggle();
  listeners.toggle();
  assert.equal(calls.length,1);
  assert.equal(calls[0].url,"/api/shape_review");
  assert.doesNotMatch(calls[0].opts.body,/secret/);
  root.open = false;
  listeners.toggle();
  assert.ok(calls[0].opts.signal.aborted);
  root.open = true;
  listeners.toggle();
  const response = {ok:true,json:async()=>data};
  calls[0].resolve(response);
  await tick();
  assert.doesNotMatch(body.innerHTML,/同摸九万/);
  root.isConnected = false;
  calls[1].resolve(response);
  await tick();
  assert.doesNotMatch(body.innerHTML,/同摸九万/);
  const next = dom();
  shape.mount(next.host,view,true);
  next.listeners.toggle();
  calls[2].resolve(response);
  await tick();
  assert.match(next.body.innerHTML,/同摸九万/);
  const again = dom();
  shape.mount(again.host,view,true);
  again.listeners.toggle();
  assert.match(again.body.innerHTML,/同摸九万/);
  assert.equal(calls.length,3);
});
