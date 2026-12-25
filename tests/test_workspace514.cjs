const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const read = file => require("node:fs").readFileSync(require("node:path").join(__dirname,"../static",file),"utf8");

function workspace(saved) {
  const nodes = {}, reports = [], details = [{open:false},{open:false}];
  const el = key => nodes[key] ??= {
    dataset:{},setAttribute(){},hidden:true,addEventListener(){},querySelectorAll:()=>[]
  };
  const ctx = vm.createContext({
    document:{
      body:el("body"),getElementById:el,
      querySelectorAll:key=>key.includes("details")?details:[],
      addEventListener:(_,fn)=>ctx.init=fn
    },
    requestAnimationFrame(){},rescaleAllTableStages(){},clearBotTimer(){},
    showToast:msg=>ctx.toast=msg, resumeMatchBots(){}, busy:false,gState:null,
    PracticeBook:{daily:()=>({due:0})},msJob:null,
    localStorage:{getItem:()=>saved,setItem:(key,value)=>ctx.pref=[key,value]},
    GrowthReport:{open:()=>reports.push("growth")},
    TrendView:{open:()=>reports.push("trends")},
    StudyLab:{open:key=>reports.push(key)}
  });
  vm.runInContext(read("js/workspace.js")+"\nthis.ws=Workspace;",ctx);
  return {ctx,el,details,reports};
}

test("remember display level and change disclosures without regenerating or grading",()=>{
  const {ctx,el,details}=workspace("pro");
  ctx.init();
  assert.equal(el("body").dataset.detail,"pro");
  assert.ok(details.every(d=>d.open));
  ctx.ws.level("simple");
  assert.deepEqual(ctx.pref,["myi.display.detail","simple"]);
  assert.ok(details.every(d=>!d.open));
});

test("invalid preferences and blocked storage safely fall back to simple",()=>{
  for(const value of [null,"obsolete"]){
    const {ctx,el}=workspace(value);
    ctx.init();
    assert.equal(el("body").dataset.detail,"simple");
  }
  const {ctx,el}=workspace();
  Object.defineProperty(ctx,"localStorage",{get(){throw Error("blocked")}});
  ctx.init();
  ctx.ws.level("pro");
  assert.equal(el("body").dataset.detail,"pro");
  assert.match(ctx.toast,/本次/);
});

test("progress loads only the active report and retains the previous view",()=>{
  const {ctx,reports}=workspace();
  ctx.ws.page("progress");
  assert.deepEqual(reports,["growth"]);
  ctx.ws.progress("trends");
  ctx.ws.progress("transfer");
  ctx.ws.page("paipu");
  ctx.ws.page("progress");
  assert.deepEqual(reports,["growth","trends","transfer","transfer"]);
});

test("show local due count only outside an active review queue",()=>{
  const {ctx,el}=workspace();
  ctx.init();
  assert.equal(el("localDue").hidden,true);
  ctx.PracticeBook.daily=()=>({due:2});
  ctx.ws.review();
  assert.match(el("localDue").textContent,/2 题/);
  ctx.msJob={items:[1]};
  ctx.ws.review();
  assert.equal(el("localDue").hidden,true);
});

test("match navigation deduplicates reads, allows retry, never starts a game",async()=>{
  const {ctx,el}=workspace();
  const urls=[];
  ctx.fetch=async url=>{ urls.push(url);return {ok:false}; };
  await Promise.all([ctx.ws.checkMatch(),ctx.ws.checkMatch()]);
  assert.deepEqual(urls,["/api/state?existing=true"]);
  assert.equal(el("resumeCheck").hidden,false);
  ctx.updatePlayCfgSummary=()=>{};
  ctx.document.body.classList={toggle(){}};
  ctx.fetch=async()=>({ok:true,json:async()=>null});
  await ctx.ws.checkMatch();
  assert.equal(el("resumeCheck").hidden,true);
  assert.equal(el("emptyMatch").hidden,false);
  ctx.applyPlayState=s=>ctx.gState=s;
  ctx.fetch=async()=>({ok:true,json:async()=>({state_token:"saved:1"})});
  await ctx.ws.checkMatch();
  assert.equal(ctx.gState.state_token,"saved:1");
  assert.equal(el("emptyMatch").hidden,true);
});

test("brief sticks to submitted move during a different trial and never guesses missing metrics",()=>{
  const ctx=vm.createContext({Z_CN:{},paipuHtml:String,Q_BEST_MAX:0.4,Q_BAD_MIN:1,
    deakaPai:p=>p,verdictFromQLoss:()=>"ok"});
  const d=vm.runInContext(read("js/decision.js")+"\ndecisionReview",ctx);
  const options=["3m","8p","6s"].map((pai,i)=>({pai,action_idx:i,mjai_type:"dahai",q:-i,miai_prob:.5}));
  const p={all_legal:options,board:{}};
  assert.equal(d.compare(p,null),null);
  const v=d.compare(p,options[1],2);
  const html=d.brief(v);
  assert.match(html,/你的选择.*切八筒.*Miai C 首选.*切三万/);
  assert.doesNotMatch(html,/切六索|NaN|undefined|枚进张|组推演|点收支/);
  Object.assign(options[1],{shanten:1,ukeire:12});
  Object.assign(options[0],{shanten:0,ukeire:3});
  assert.match(d.brief(v),/12 枚进张.*听牌.*3 枚进张.*少 1 向听/);
});

test("four navigation targets, one setup form and one preferences drawer",()=>{
  const html=read("index.html");
  assert.deepEqual([...html.matchAll(/data-mode="([^"]+)"/g)].map(m=>m[1]),["puzzle","paipu","play","progress"]);
  const page=html+read("js/match_room.js");
  for(const key of ["modeSel","mrMode","mrStart","preferences","soundSettings","syncOpen","faceCompact"]){
    assert.equal(page.split('id="'+key+'"').length,2,key);
  }
  assert.doesNotMatch(page,/id="playCfgPop"/);
  assert.match(html,/ReplayFiles\.trash\(\)/);
});
