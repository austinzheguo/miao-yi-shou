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
  assert.equal(m.category(r),"明显分歧");
});
test("near and mid categories are mutually exclusive",()=>{
  for(const [gap,cat] of [[.399,"near"],[.4,"mid"]]){
    const t={...r,options:[r.options[0],["跳过",.3,gap,"none"]]};
    assert.ok(m.accepts(t,cat));
    assert.ok(!m.accepts(t,"hit"));
  }
});

test("raw probabilities do not cross the one percent boundary through formatting",()=>{
  const raw=(p,gap)=>({...r,options:[r.options[0],["跳过",p,gap,"none"]]});
  assert.equal(m.category(raw(.00999999,1.01)),"明显分歧");
  assert.equal(m.category(raw(.01,.98)),"可改进");
  assert.equal(m.category(raw(.4,.3999999)),"近似首选");
  assert.equal(m.category({...r,grade:"mid",delayed:true}),"时点待核");
});

test("two verified decisions and one pending share one denominator",()=>{
  const pending={...r,delayed:true};
  const {strict,counts}=m.summarize([r,{...r,actual:0},pending]);
  assert.equal(strict.length,2);
  assert.equal(counts.low,1);
  assert.equal(m.rate(counts.hit,strict.length),"50.0%");
  assert.equal(m.rate(0,m.summarize([pending]).strict.length),"—");
  assert.equal(m.prob(.00996),"<1%");
  assert.equal(m.prob(.01),"1.0%");
  assert.equal(m.gap(.39999),"<0.40");
  assert.equal(m.gap(.4),"0.40");
});
