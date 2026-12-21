const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const path=require("node:path");
const read=name=>fs.readFileSync(path.join(__dirname,"../static/js/"+name+".js"),"utf8");

test("queue separates historical sizes and renders waiting, resampled and failed jobs",async()=>{
  const body={scrollTop:0}, note={classList:{toggle(){}}}, events={};
  const dialog={open:false,showModal(){this.open=true;},addEventListener:(k,f)=>events[k]=f,
    querySelectorAll:()=>[],querySelector:k=>k===".lab-body"?body:k===".lab-note"?note:null};
  const result=(n,attempted)=>({evidence:{metric:"points",n,attempted,checks:[{mean:2,se:7,clear:false}]},
    moves:[0,1].map(()=>({wins:0,deal_ins:1,mean_delta:0}))});
  const jobs=[["waiting"],["waiting",result(175,201)],["failed"],["ready",result(200,201)],["ready",result(68,68)]]
    .map(([state,result],i)=>({state,result,id:"job"+i,info:{limit:200,horizon:"hand",topic:"pressure",at:10}}));
  const ctx=vm.createContext({document:{getElementById:()=>dialog,addEventListener(){}},
    paipuHtml:String,clearTimeout(){},setTimeout(){},fetch:async()=>({ok:true,json:async()=>({jobs})})});
  vm.runInContext(read("precision")+"\n"+read("lab")+'\nStudyLab.open("queue")',ctx);
  await new Promise(r=>setImmediate(r));
  assert.ok(!note.textContent,note.textContent);
  assert.match(body.innerHTML,/0 \/ 200 组有效/);
  assert.match(body.innerHTML,/175 \/ 200 组有效 · 排除 26 组/);
  assert.match(body.innerHTML,/progress value="175" max="200"/);
  assert.match(body.innerHTML,/需重试/);
  assert.match(body.innerHTML,/已完成 · 200 \/ 200 组有效/);
  assert.doesNotMatch(body.innerHTML,/data-job="job4"/);
  events.change({target:{dataset:{},id:"labFilter",value:"history"}});
  assert.match(body.innerHTML,/历史 68 组/);
  assert.doesNotMatch(body.innerHTML,/data-job="job[0-3]"/);
});

test("old smart and time preferences cannot lower the target",()=>{
  const ctx=vm.createContext({localStorage:{getItem:()=>JSON.stringify({smart:true,seconds:30})}});
  const precision=vm.runInContext(read("precision")+"\nPrecision",ctx);
  assert.equal(precision.target,200);
  const status=(n,reason)=>precision.status({smart:{n,attempted:n+1,reason,limit:200}});
  assert.match(status(50,"sampling"),/阶段结果/);
  assert.match(status(50,"clear"),/历史结果/);
  assert.match(status(200,"complete"),/已算满/);
});
