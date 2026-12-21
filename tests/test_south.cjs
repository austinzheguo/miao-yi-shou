const test = require("node:test");
const assert = require("node:assert/strict");
const S = require("../static/js/south.js");
const C = require("../static/js/coach.js");
const P = require("../static/js/placement.js");

function context(scores, seat=0, {dealer=1, honba=0, pot=0, wind="南"}={}) {
  return S.context({scores, label:wind+(dealer+1)+"局", oya:dealer, honba, kyotaku:pot},seat);
}
const prices=rows=>rows.map(r=>r.index<0?null:r.payments[r.index].label);
const threshold=r=>r.settle(r.payments[r.index]);

test("opening transforms the absolute dealer and resolves ties in starting seat order", ()=>{
  for (const dealer of [1,2,3]) for (let i=0;i<4;i++) {
    const c=context([25000,25000,25000,25000],i,{dealer});
    assert.equal(c.rank,i+1);
    assert.equal(c.dealer,(4+dealer-i)%4);
    assert.equal(c.round,5+dealer);
    assert.equal(c.byRank[i],0);
  }
  assert.equal(S.goalName(4,true),"追三");
  assert.equal(S.goalName(3,false),"守三");
  assert.equal(S.goalName(2,false),"保二");
  assert.equal(S.goalName(2,true),"争一");
});

test("equal 2000 deficit needs different child ron and tsumo tiers by seat order", ()=>{
  const ahead=S.cases(context([20000,30000,28000,22000]),true);
  const behind=S.cases(context([22000,30000,28000,20000],3),true);
  assert.deepEqual(prices(ahead),["1000","400/800","2000","2000"]);
  assert.deepEqual(prices(behind),["1300","500/1000","2300","2300"]);
  assert.equal(threshold(ahead[0]).rank,3);
  assert.equal(threshold(ahead[1]).rank,3);
  assert.equal(threshold(ahead[0]).next,"下一局");
  assert.equal(behind[0].settle(behind[0].payments[0]).rank,4);
});

test("honba and kyotaku are counted once, and crossing a different rival qualifies", ()=>{
  const rows=S.cases(context([20000,30000,25400,23600],0,{honba:1,pot:1}),true);
  assert.deepEqual(prices(rows),["1000","500/1000","2300","2000"]);
  assert.deepEqual(threshold(rows[0]).scores,[22300,30000,25400,22300]);
  assert.deepEqual(threshold(rows[1]).scores,[23300,28900,24800,23000]);
  const direct=threshold(rows[3]);
  assert.equal(direct.rank,3);
  assert.deepEqual(direct.scores,[23300,30000,23100,23600]);
});

test("protecting second checks loss of second, including after a riichi deposit", ()=>{
  const ctx=context([30000,34000,26900,9100]);
  const ordinary=S.cases(ctx,false);
  const declared=S.cases(ctx,false,true);
  assert.deepEqual(prices(ordinary),["1600","700/1300","3400","3200"]);
  assert.deepEqual(prices(declared),["1000","300/500","2400","2300"]);
  assert.deepEqual(threshold(ordinary[0]).scores,[28400,34000,28500,9100]);
  assert.deepEqual(threshold(declared[0]).scores,[28000,34000,28900,9100]);
  assert.equal(threshold(declared[0]).rank,3);
  assert.deepEqual(ctx.scores,[30000,34000,26900,9100]);
  const lesson=S.takeaway(ctx,ordinary,false,false);
  assert.equal(lesson,S.takeaway(ctx,declared,false,true));
  assert.match(lesson,/不立直 1600 点.+立直成立后 1000 点/);
  assert.match(S.takeaway(ctx,S.cases(ctx,true),true,false),/直击下家只需 2000 点.+至少需要 4500 点/);
});

test("dealer continuation, draw and overtime are not reported as certain final placement", ()=>{
  const ctx=context([17000,35000,26000,22000],3,{dealer:3,honba:2});
  const r=S.cases(ctx,true);
  assert.equal(prices(r)[1],"1000 全");
  assert.equal(threshold(r[1]).next,"庄家连庄");
  assert.equal(threshold(r[1]).final,false);
  assert.deepEqual(P.drawRanks(ctx,false,true),[]);
  const west=context([25100,25000,25000,24900],0,{dealer:0,wind:"西"});
  assert.equal(threshold(S.cases(west,false)[0]).next,"延长继续");
});

test("a larger child tsumo may restore second because the dealer pays more", ()=>{
  const r=S.cases(context([26000,27100,24300,22600]),false)[1];
  const prices=r.bands.map(([a,b])=>[r.payments[a].label,r.payments[b].label]);
  assert.deepEqual(prices,[["400/700","1000/2000"]]);
  const larger=r.settle(r.payments.find(p=>p.label==="1200/2300"));
  assert.equal(larger.rank,2);
  assert.deepEqual(larger.scores,[24800,24800,29000,21400]);
});

test("choices cover the lowest tier and exact bands capture every outcome", ()=>{
  const boards=[
    [81000,9000,5000,5000], [39000,36000,17000,8000], [25000,25000,25000,25000],
    [24000,32000,25000,19000], [20000,18000,34000,28000], [26000,27100,24300,22600]
  ];
  assert.equal(S.cases(context(boards[0],1,{dealer:2}),true)[0].index,-1);
  for(const scores of boards) for (let seat=0;seat<4;seat++)for (const dealer of [1,2,3]){
    const ctx=context(scores,seat,{dealer});
    for (const chase of [true,false]) {
      if(chase?ctx.rank===1:ctx.rank===4)continue;
      for(const row of S.cases(ctx,chase)) {
        const choices=S.choices(row);
        assert.equal(new Set(choices).size,5);
        assert.ok(choices.includes(row.index));
        assert.ok(choices.every(i=>i===-1||row.payments[i]));
        for(const [i,p] of row.payments.entries()) {
          const a=row.settle(p);
          assert.equal(a.scores.reduce((x,y)=>x+y),100000);
          assert.equal(chase?a.rank<ctx.rank:a.rank>ctx.rank,row.bands.some(([lo,hi])=>i>=lo&&i<=hi));
        }
      }
    }
  }
});

test("training margin follows the nominated seat even when their ranks have moved", ()=>{
  const board={scores:[34800,35600,9800,19800],seat_ranks:[2,1,4,3]};
  assert.equal(C.margin(board,1),"2位 · 落后800");
  assert.equal(C.margin(board,3),"2位 · 领先15,000");
  assert.equal(C.margin({scores:[19800,35600,9800,34800],seat_ranks:[3,1,4,2]}),"3位 · 领先10,000");
});
