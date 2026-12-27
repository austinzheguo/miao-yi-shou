const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = name => fs.readFileSync(path.join(__dirname,"../static",name),"utf8");

test("desktop status loss clears stale sharing indicators and retry only reads state",async()=>{
  const nodes = {};
  const el = id => nodes[id] ??= {
    dataset:{}, hidden:true, addEventListener(){},
    showModal(){this.open=true;}, replaceChildren(){}, removeAttribute(k){delete this[k];}
  };
  let failed=false, poll;
  const calls=[];
  async function fetch(url){
    calls.push(url);
    if(failed)throw new TypeError("Failed to fetch");
    return {ok:true,json:async()=>url.endsWith("/qr")?{url:"local",image:"image"}:
      {enabled:true,url:"local",devices:[],remaining:40}};
  }
  vm.runInNewContext(read("js/phone.js"),{
    window:{fetch},document:{documentElement:{dataset:{}},getElementById:el},
    MutationObserver:class{observe(){}},AbortController,
    setTimeout(fn,ms){if(ms!==8000)poll=fn;},clearTimeout(){}
  });
  await el("phoneOpen").onclick();
  assert.equal(el("phState").dataset.active,"true");
  assert.equal(el("phQR").src,"image");
  failed=true;
  await poll();
  assert.equal(el("phState").dataset.active,"false");
  assert.equal(el("phoneOpen").dataset.active,"false");
  assert.equal(el("phQR").src,undefined);
  assert.equal(el("phRunning").hidden,true);
  assert.equal(el("phRetry").hidden,false);
  assert.doesNotMatch(el("phError").textContent,/Failed to fetch/);
  assert.match(el("phError").textContent,/电脑服务/);
  failed=false;
  calls.length=0;
  await el("phRetry").onclick();
  assert.deepEqual(calls,["/api/phone/status","/api/phone/qr"]);
  assert.equal(el("phState").dataset.active,"true");
  assert.equal(el("phRetry").hidden,true);
  assert.equal(el("phError").hidden,true);
});

test("four navigation targets, one answer scroll area and versioned offline assets",()=>{
  const html=read("index.html");
  assert.equal((html.match(/class="mode-seg-btn/g)||[]).length,4);
  assert.match(html,/viewport-fit=cover/);
  assert.match(html,/dojo\.css\?v=5\.15\.0/);
  assert.match(html,/id="pzOptions"[\s\S]*id="pzDecisionReview"[\s\S]*id="todayActions"[\s\S]*id="fabPuzzle"/);
  assert.match(read("css/dojo.css"),/#pzOptions\s*\{max-height:none;overflow:visible/);
  assert.doesNotMatch(read("css/dojo.css"),/https?:\/\//);
});
