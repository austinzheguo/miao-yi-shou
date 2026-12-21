const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"), path=require("node:path"), vm=require("node:vm");
const ctx=vm.createContext({Z_CN:{},Q_BEST_MAX:.40,Q_BAD_MIN:1,
  verdictFromQLoss:g=>g<.4?"ok":g<1?"mid":"bad"});
for(const mod of ["decision","diagnosis"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/js/"+mod+".js"),"utf8"),ctx);
}
const {render}=vm.runInContext("MoveDiagnosis",ctx);
function example(){
  const base={best_idx:100,topic:"riichi"};
  const legal=[
    {action_idx:100,mjai_type:"reach",pai:"1m",q:0},
    {action_idx:1,mjai_type:"dahai",pai:"2m",q:-.2},
    {action_idx:2,mjai_type:"dahai",pai:"3m",q:-2.2,is_actual:true},
    {action_idx:104,mjai_type:"reach",pai:"5m",q:-1},
  ];
  return {
    all_legal:legal.slice().reverse(),ranked:[legal[0],legal[3]],diagnoses:{
      100:{...base,gap:0,grade:"ok",code:"near",label:"妙手"},
      1:{...base,gap:.2,grade:"ok",code:"near",label:"妙手"},
      2:{...base,gap:2.2,grade:"bad",code:"riichi_discard",label:"立直机会下的切牌",
         branch:"dahai",branch_best:1,branch_gap:.2,choice_gap:2},
      104:{...base,gap:1,grade:"bad",code:"riichi_discard",label:"立直机会下的切牌",
           branch:"reach",branch_best:100,branch_gap:0,choice_gap:1},
    }
  };
}
const pick=action_idx=>({action_idx});

test("corrected answer highlights the recorded error and its family pivot from all legal moves",()=>{
  const p=example();
  const html=render(p,pick(100));
  assert.match(html,/原局/);
  assert.match(html,/切二万/);
  assert.match(html,/本次立直切一万达到妙手/);
  assert.match(html,/0.200.*2.000/);
  assert.match(html,/只计分一次/);
  assert.equal(p.all_legal[0].action_idx,104);
  assert.match(render(p,pick(1)),/本次切二万达到妙手/);
});

test("a repeated error is presented once, two different errors keep separate diagnoses",()=>{
  const p=example();
  const same=render(p,pick(2));
  assert.match(same,/原局与本次/);
  assert.doesNotMatch(same,/<details>/);
  const other=render(p,pick(104));
  assert.match(other,/本次/);
  assert.match(other,/<details><summary>原局/);
  assert.match(other,/立直切一万/);
  delete p.all_legal[1].is_actual;
  const ok=render(p,pick(100));
  assert.match(ok,/不立直.*切二万/);
});

test("no diagnosis is leaked before the answer or inferred from incomplete, duplicate or stale data",()=>{
  const p=example();
  assert.equal(render(p,null),"");
  assert.equal(render(p,pick(900)),"");
  assert.equal(render({...p,_legacyScores:true},pick(2)),"");
  assert.match(render({...p,comparison_partial:true},pick(2)),/缺少完整候选/);
  for(const corrupt of [
    q=>q.diagnoses[2].branch_best=100,
    q=>q.diagnoses[2].gap=5,
    q=>q.diagnoses[2].choice_gap=0,
    q=>q.diagnoses[2].grade="ok",
    q=>q.all_legal.push(q.all_legal[1]),
    q=>q.all_legal[1].q=NaN,
    q=>q.all_legal[1].consumed=[42],
  ]){
    const invalid=example();
    corrupt(invalid);
    assert.equal(render(invalid,pick(2)),"");
  }
});

test("untrusted imported labels and evidence are escaped, bad subclasses cannot inject headings",()=>{
  const p=example();
  p.diagnoses[2].label='<img src=x onerror="bad">';
  const html=render(p,pick(2));
  assert.doesNotMatch(html,/<img/);
  assert.match(html,/&lt;img/);
  p.diagnoses[2]={best_idx:100,code:"discard_shape",grade:"bad",gap:2.2,
    label:"牌形",fact:"</section><script>attack"};
  assert.doesNotMatch(render(p,pick(2)),/<script/);
  p.diagnoses[2].code="toString";
  assert.equal(render(p,pick(2)),"");
});
