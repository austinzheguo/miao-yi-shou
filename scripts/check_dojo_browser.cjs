// Optional Playwright regression. All requests are fulfilled locally, no listener or model.
const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const root=path.resolve(__dirname,"../static");
const hand="1m 2m 3m 5mr 6m 7m 3p 4p 5p 5s 6s 7s E 9s".split(" ");
const board={
  human_hand:hand,has_drawn_gap:true,round_label:"东二局",honba:1,kyotaku:1,live_left:38,
  dora_tiles:["5p"],dora_markers:["4p"],scores:[24800,32200,22000,20000],oya:1,
  riichi_declared:[false,false,true,false],seat_winds:["北","东","南","西"],
  names:["自家","下家","对家","上家"],melds:[[],[],[],[]],discards:[[],[],[],[]],
  opp_hand_counts:[14,13,13,13]
};
const legal=hand.map((pai,i)=>({
  mjai_type:"dahai",pai,action_idx:i,label:"切 "+pai,q:i*.23,letter:"ABCD"[i%4]
}));
const options=[legal[4],legal[13],legal[10],legal[3]];
const puzzle={board,options,ranked:[...options].sort((a,b)=>b.q-a.q),all_legal:legal,shanten:0,waits:["E"]};

async function check(browser,width,height){
  const mobile=width<940;
  const page=await browser.newPage({viewport:{width,height},isMobile:mobile,hasTouch:mobile});
  const errors=[];
  page.on("pageerror",e=>errors.push(e.message));
  page.setDefaultTimeout(4000);
  await page.route("**/*",route=>{
    const url=new URL(route.request().url());
    const key=url.pathname;
    if(url.origin!=="http://dojo.invalid")return route.abort();
    if(key==="/"){
      let body=fs.readFileSync(path.join(root,"index.html"),"utf8");
      if(mobile)body=body.replace("<html ",'<html data-phone="true" ');
      return route.fulfill({body,contentType:"text/html"});
    }
    if(key.startsWith("/static/")){
      const file=path.resolve(root,key.slice(8));
      if(file.startsWith(root+path.sep)&&fs.existsSync(file))return route.fulfill({path:file});
      return route.abort();
    }
    if(key==="/api/state")return route.fulfill({body:"null",contentType:"application/json"});
    if(key==="/api/puzzle"){
      const mode=route.request().postDataJSON().num_choices?"choice":"free";
      return route.fulfill({json:{...puzzle,mode}});
    }
    return route.fulfill({json:{minutes:100,enabled:false,entries:[]}});
  });
  await page.goto("http://dojo.invalid/");
  await page.waitForSelector("button.pz-card");
  const unobstructed=selector=>page.locator(selector).evaluateAll(nodes=>nodes.length>0&&nodes.every(node=>{
    const r=node.getBoundingClientRect();
    return [r.top+2,r.bottom-2].every(y=>node.contains(document.elementFromPoint(r.left+r.width/2,y)));
  }));
  assert.ok(await unobstructed(".pz-card"),"choice clipping at "+width);
  assert.ok(await unobstructed("#modeSeg button"),"navigation clipping at "+width);
  assert.equal(await page.isVisible("#pzDecisionReview"),false);
  await page.keyboard.press("1");
  await page.waitForSelector("#pzDecisionReview");
  await page.click(".lx-launch");
  await page.waitForSelector("#lensDialog .lx-hand");
  await page.keyboard.press("Escape");
  await page.selectOption("#pzChoiceSel","0");
  if(mobile){
    await page.waitForSelector(".ph-hand button");
    assert.ok(await unobstructed(".ph-hand button"),"hand clipping at "+width);
    await page.locator(".ph-hand button").first().click();
    await page.waitForSelector("#pzDecisionReview");
  }
  await page.click("[data-mode=paipu]");
  assert.equal(await page.isVisible("#plSyncStart"),!mobile);
  await page.click("[data-mode=play]");
  await page.click("#fabPlay .fab-primary");
  await page.waitForSelector("#matchSetup[open]");
  await page.click("#mrCancel");
  assert.equal(await page.isVisible("#matchSetup"),false);
  assert.deepEqual(errors,[]);
  await page.close();
}

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH});
  try{
    for(const size of [[320,568],[390,844],[844,390],[1366,768],[1440,900]])await check(browser,...size);
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
