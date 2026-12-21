const {test}=require("node:test");
const assert=require("node:assert/strict");
const m=require("../static/js/miai.js");
const r={g:{stamp:"abc",seat:2},hand:5,event:7,topic:"call",open:0,best:0,actual:1,bad:true,
  options:[["碰",.999,0,"pon"],["跳过",.001,1.5,"none"]]};
test("first calls and visible errors",()=>{
  assert.ok(m.inTopic(r,"first"));
  assert.ok(!m.inTopic({...r,open:1},"first"));
  assert.ok(m.accepts(r,"low"));
  assert.ok(!m.accepts({...r,delayed:true},"low"));
  assert.ok(m.accepts({...r,delayed:true},"all"));
  assert.notEqual(m.mkKey(r.g,r),m.mkKey({...r.g,seat:3},r));
});
test("actual matches the physical first choice",()=>{
  assert.ok(m.accepts({...r,actual:0},"hit"));
  assert.equal(m.category(r),"恶手");
});
test("near and mid categories are mutually exclusive",()=>{
  for(const [gap,cat] of [[.399,"near"],[.4,"mid"]]){
    const t={...r,options:[r.options[0],["跳过",.3,gap,"none"]]};
    assert.ok(m.accepts(t,cat));
    assert.ok(!m.accepts(t,"hit"));
  }
});
