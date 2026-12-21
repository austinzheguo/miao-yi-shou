const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"), path=require("node:path"), vm=require("node:vm");
const read=file=>fs.readFileSync(path.join(__dirname,"../static",file),"utf8");
const ok=data=>({ok:true,json:async()=>data});
const tick=()=>new Promise(resolve=>setImmediate(resolve));

// Run the real catalog, dialog, diagnosis and comparison. Stub only the
// surrounding table, network and rollout workers.
function setup(){
  const calls=[],rollouts=[],listeners={},nodes={},routes={};
  const el=id=>nodes[id]??={
    classList:{toggle(){}},querySelector:el,
    addEventListener(name,fn){this[name+"Handler"]=fn;},
    showModal(){this.open=true;},close(){this.open=false;this.closeHandler?.();},
  };
  const location={hash:"#august",pathname:"/",search:"?local"};
  const history={replaceState(_,title,url){this.url=url;location.hash="";}};
  const ui=vm.createContext({
    AbortController,setTimeout,clearTimeout,confirm:()=>true,
    document:{getElementById:el,addEventListener(){}},
    window:{location,history,addEventListener:(name,fn)=>listeners[name]=fn},
    CoachRollout:{stop(){},mount(_,token,i,view){rollouts.push([token,i,view.other.action_idx]);}},
    freeActionOrder:()=>[],fetch:async(url,options)=>{
      assert.equal(options.method,"POST");
      if(url==="/api/growth/report")return {ok:false,status:503};
      const route=url.replace("/api/coach/","");
      const body=JSON.parse(options.body);
      calls.push({route,body,signal:options.signal});
      return routes[route](body);
    },
  });
  const run=js=>vm.runInContext(js,ui);
  for(const name of ["table","paipu_lib","decision","diagnosis","jade","training","coach"])run(read("js/"+name+".js"));
  run("mountTableStage=initHandHoverHighlight=renderSharedTable=rescaleTableStage=()=>{};tileHtmlForBoard=pai=>pai");
  const unit={id:"guard",title:"面对立直",guide:"先数现物",evidence:"统计依据 <b>样本</b>",
    done:1,bad:1,good:0,total:6,available:6};
  const catalog={player:"本机玩家",intro:"实战选题",model:"Miai C 2612",units:[unit,
    {...unit,id:"place",available:0,done:0,bad:0}]};
  const actions=["1p","2p","3p"].map(pai=>({pai,mjai_type:"dahai",label:"切 "+pai}));
  const card={game_mode:"4p-red-half",turn:5,actions,board:{round_label:"东1局",honba:0,
    human_hand:actions.map(a=>a.pai),scores:[25000,25000,25000,25000],seat_ranks:[1,2,3,4]}};
  const legal=[2,1,0].map((idx,i)=>({...actions[idx],q:-2*i,action_idx:idx+9,is_actual:idx===0}));
  const diagnoses=Object.fromEntries(legal.map((o,i)=>[o.action_idx,{
    best_idx:11,gap:2*i,grade:i?"bad":"ok",code:i?"discard_shape":"near",label:i?"牌形":"妙手",
  }]));
  routes.august=()=>ok(catalog);
  routes.jade=()=>({ok:false,status:503,json:async()=>({detail:"固定计划暂不可用"})});
  routes["august/start"]=({review})=>ok({token:"token",mode:"august",title:unit.title,
    guide:unit.guide,questions:review?[card]:[card,card,card]});
  routes.submit=({picks})=>ok({results:picks.map((p,i)=>({
    primary:"Miai C 2612",all_legal:legal,chosen:p+9,diagnoses,grade:diagnoses[p+9].grade,
    lesson:{source:"12-15 23:37",actual:"切 1p",best:"切 3p",feedback:"本次对照",
      explain:"讲解第"+(i+1)+"题 <em>重点</em>",tip:"下次先数现物"},
  }))});
  const dialog=el("coachDialog");
  const click=ct=>dialog.onclick({target:{closest:()=>({dataset:{ct},hasAttribute:()=>false})}});
  return {el,ui,calls,click,dialog,unit,listeners,history,routes,rollouts,run,
    body:()=>el("coachBody").innerHTML,foot:()=>el("coachFoot").innerHTML,coach:run("CoachTraining")};
}

test("visible launcher and #august open a single local catalog, preserving the query on close",async()=>{
  const {run,calls,body,foot,click,dialog,history,listeners,el}=setup();
  assert.match(read("index.html"),/id="puzzleSideBody"[\s\S]*?onclick="CoachTraining\.training\(\)"/);
  const app=read("js/app.js");
  run(`initMajsoulImportFromUrl=async()=>false;fetchState=()=>{};
    activeTab="puzzle";pzData=null;pzLoading=false;msJob=null;
    loads=0;loadPuzzle=()=>++loads;switchTab=(tab,generate=true)=>{if(generate)loadPuzzle();}`);
  await run(app.slice(app.indexOf("function openAugustLink()")));
  await tick();
  assert.equal(el("coachTitle").textContent,"训练");
  assert.match(body(),/统计依据 &lt;b&gt;/);
  assert.match(body(),/错题重练 · 1/);
  await click("thfocus-place");
  assert.match(body(),/data-ct="unit-1"[^>]*disabled/);
  assert.match(foot(),/Miai C 仅在本机评分/);
  listeners.hashchange();
  assert.equal(calls.length,2);
  assert.equal(calls[1].route,"august");
  assert.deepEqual(calls[1].body,{});
  assert.equal(run("loads"),0);
  click("close");
  assert.equal(dialog.open,false);
  assert.equal(run("loads"),1);
  assert.equal(history.url,"/?local");
});

test("blind picks precede lesson, recorded choice, diagnosis, comparison and per-card rollout",async()=>{
  const {coach,click,calls,rollouts,el,body,foot}=setup();
  await coach.august();
  await click("unit-0");
  assert.deepEqual(calls.at(-1).body,{unit:"guard",review:false});
  assert.match(body(),/先数现物/);
  for(const i of [1,0,2]){
    click("pick-"+i);
    assert.doesNotMatch(body(),/讲解第|实战原选|pd-card|12-15|aug-review/);
    assert.doesNotMatch(el("ctHumanHand").innerHTML,/★/);
    if(i!==2)click("next");
  }
  assert.deepEqual(rollouts,[]);
  await click("submit");
  assert.deepEqual(calls.at(-1).body,{token:"token",picks:[1,0,2]});
  assert.match(body(),/我的选择[\s\S]*切二筒[\s\S]*Miai C 首选[\s\S]*切三筒[\s\S]*实战原选[\s\S]*切一筒/);
  assert.match(body(),/本次对照[\s\S]*按当巡牌面解读[\s\S]*讲解第1题 &lt;em&gt;[\s\S]*下次先数现物/);
  assert.match(body(),/pd-card/);
  assert.match(el("ctEvidence").innerHTML,/首选对比/);
  assert.doesNotMatch(foot()+body(),/prepare|点差变式|隔日盲测/);
  assert.deepEqual(rollouts,[["token",0,10]]);
  click("tab-2");
  assert.match(body(),/讲解第3题/);
  assert.deepEqual(rollouts.at(-1),["token",2,9]);
  await click("again");
  assert.doesNotMatch(body(),/讲解第/);
  assert.deepEqual(calls.map(c=>c.route),["jade","august","august/start","submit","august/start"]);
});

test("review only requests errors, refreshes the catalog and preserves picks across retry",async()=>{
  const {coach,click,calls,ui,routes,unit,body,foot,el}=setup();
  await coach.august();
  await click("redo-0");
  assert.deepEqual(calls.at(-1).body,{unit:"guard",review:true});
  assert.match(el("coachTitle").textContent,/错题重练/);
  click("pick-2");
  ui.confirm=()=>false;
  await click("catalog");
  assert.equal(calls.length,3);
  const submit=routes.submit;
  routes.submit=()=>({ok:false,status:503,json:async()=>({detail:"写入失败"})});
  await click("submit");
  assert.match(foot(),/重试原答案/);
  click("pick-0");
  routes.submit=submit;
  await click("submit");
  assert.deepEqual(calls.at(-1).body,{token:"token",picks:[2]});
  Object.assign(unit,{bad:0,good:1});
  await click("catalog");
  assert.doesNotMatch(body(),/data-ct="redo-/);
  assert.match(body(),/首选或近优 1/);
});

test("missing questions lead back to catalog and a closed request cannot reopen it",async()=>{
  const {coach,click,routes,calls,dialog,body,foot}=setup();
  await coach.august();
  routes["august/start"]=()=>({ok:false,status:409,json:async()=>({detail:"原谱已移除"})});
  await click("unit-0");
  assert.match(body(),/原谱已移除/);
  assert.match(foot(),/返回薄弱项/);
  await click("catalog");
  let resolve;
  routes["august/start"]=()=>new Promise(r=>{resolve=r;});
  const pending=click("unit-0");
  click("close");
  assert.ok(calls.at(-1).signal.aborted);
  resolve(ok({questions:[]}));
  await pending;
  assert.equal(dialog.open,false);
  assert.doesNotMatch(body(),/本组暂时无题/);
});

function transferSetup(){
  const api=setup();
  const {routes,unit}=api;
  unit.id="threat";
  unit.progress={first:{good:1,n:3},repeat:{good:1,n:1},fresh:{good:0,n:2},check:{good:0,n:0},status:"due"};
  const catalog=routes.august;
  routes.august=async()=>ok({...await catalog().json(),pending:1});
  routes["august/transfer"]=async({check})=>{
    const original=await routes["august/start"]({}).json();
    return ok({mode:check?"august_check":"august_fresh",token:"fresh",questions:original.questions.slice(0,2)});
  };
  const submit=routes.submit;
  routes.submit=async data=>{
    const response=await submit(data).json();
    if(data.token==="fresh")for(const row of response.results){
      delete row.lesson;
      row.transfer={unit:"threat",title:"没听到立直",facts:"公开信息 <b>",guide:"重新逐家核对"};
    }
    return ok(response);
  };
  return api;
}

test("course totals stay separate, original → fresh → hidden delayed check → feedback",async()=>{
  const {coach,click,body,foot,el,calls}=transferSetup();
  await coach.august();
  assert.match(body(),/开始隔日盲测/);
  assert.match(body(),/原题首答[\s\S]+1 \/ 3[\s\S]+原题重练[\s\S]+1 \/ 1[\s\S]+同类新题[\s\S]+0 \/ 2[\s\S]+隔日盲测/);
  await click("redo-0");
  click("pick-1");
  await click("submit");
  assert.match(foot(),/练同类新题/);
  await click("more");
  assert.deepEqual(calls.at(-1).body,{unit:"threat"});
  assert.equal(el("coachTitle").textContent,"同类新题");
  click("pick-0");click("next");click("pick-1");await click("submit");
  assert.match(body(),/本课次日起可盲测/);
  await click("catalog");await click("blind");
  assert.deepEqual(calls.at(-1).body,{check:true});
  assert.equal(el("coachTitle").textContent,"隔日盲测");
  assert.doesNotMatch(body()+foot(),/先数现物|没听到立直|讲解第|重新逐家核对|实战原选|threat/);
  click("pick-0");click("next");click("pick-1");await click("submit");
  assert.match(body(),/没听到立直[\s\S]+公开信息 &lt;b&gt;[\s\S]+重新逐家核对[\s\S]+本次盲测已单独记录/);
  assert.doesNotMatch(body()+foot(),/原点差|实战原选|预备下一组/);
  await click("more");
  assert.deepEqual(calls.at(-1).body,{unit:"threat"});
});

test("replay shortcut and catalog both protect a due check, even if the day changes",async()=>{
  const {coach,click,calls,body,ui,routes}=transferSetup();
  const transfer=routes["august/transfer"],send=routes.submit;
  const alert=()=>({ok:false,status:428,json:async()=>({detail:"顺延至次日"})});
  routes["august/transfer"]=d=>d.postpone?transfer(d):alert();
  let prompts=0;
  ui.confirm=text=>{prompts++;assert.match(text,/顺延至次日/);return false;};
  await coach.augustFresh("threat");
  assert.equal(prompts,1);
  assert.match(body(),/开始隔日盲测/);
  ui.confirm=()=>true;
  await click("fresh-0");
  assert.deepEqual(calls.at(-1).body,{unit:"threat",postpone:true});
  click("pick-0");click("next");click("pick-1");await click("submit");
  assert.deepEqual(calls.at(-1).body,{token:"fresh",picks:[0,1],postpone:true});
  routes["august/transfer"]=transfer;
  routes.submit=d=>d.postpone?send(d):alert();
  await click("more");
  click("pick-1");click("next");click("pick-0");
  ui.confirm=()=>false;
  await click("submit");
  assert.doesNotMatch(body(),/本课次日起可盲测/);
  ui.confirm=()=>true;
  await click("submit");
  assert.deepEqual(calls.at(-1).body,{token:"fresh",picks:[1,0],postpone:true});
  assert.match(body(),/本课次日起可盲测/);
});
