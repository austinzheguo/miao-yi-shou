const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

function fixture(mode) {
  let badge = {hidden:true};
  const table = {dataset:{idx:"1"}};
  const document = {addEventListener(){},getElementById(id) {
    return {mrCall:badge,modeSeg:table,matchReplay:{open:false}}[id];
  }};
  const context = vm.createContext({
    document,localStorage:{getItem(k){return k.endsWith("mode") ? mode : "off";}},
    clearTimeout(){},setTimeout(){}
  });
  const js = fs.readFileSync(path.join(__dirname,"../static/js/match_room.js"),"utf8");
  const room = vm.runInContext(js+"\nMatchRoom",context);
  const fire = (token, name) => room.play({state_token:token,table_cues:[{name,seat:1}]});
  return {room,fire,table,badge,document};
}

test("mode is remembered and confirmed events are never repeated on redraw",()=>{
  const {room,fire,badge} = fixture("match");
  assert.equal(room.competitive(),true);
  fire("game:1","tile");
  assert.equal(badge.hidden,true);
  fire("game:2","reach");
  assert.equal(badge.textContent,"下家 · 立直");
  fire("game:2","pon");
  assert.equal(badge.textContent,"下家 · 立直");
  fire("game:3","pon");
  assert.equal(badge.textContent,"下家 · 碰");
});

test("library, background and hidden-tab events stay silent",()=>{
  const {room,fire,table,badge,document} = fixture("study");
  assert.equal(room.competitive(),false);
  table.dataset.idx="2";
  fire("a","chi");
  table.dataset.idx="1";
  document.hidden=true;
  fire("b","kan");
  document.hidden=false;
  fire("b","kan");
  assert.equal(badge.hidden,true);
  fire("c","ron");
  assert.equal(badge.textContent,"下家 · 荣和");
});
