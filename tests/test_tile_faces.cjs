const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const root=path.resolve(__dirname,"../static");
const ui=require("../static/js/tile_faces.js");
const faces=[..."mps"].flatMap(s=>[..."123456789"].map(n=>n+s).concat("5"+s+"r")).concat([..."ESWNPFC"]);
test("vector tile packs declare one SVG view per tile and are self contained",()=>{
 for(const file of ["sumi.svg","indigo.svg","riichi.svg"]){
  const svg=fs.readFileSync(path.join(root,"tiles",file),"utf8");
  const views=[...svg.matchAll(/<view id="tile-([^"]+)"/g)].map(m=>m[1]);
  assert.deepEqual(views.sort(),[...faces].sort());
  const ids=[...svg.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(ids.length,new Set(ids).size);
  for(const [,id] of svg.matchAll(/href="#([^"]+)"/g))assert.ok(ids.includes(id),id);
  assert.doesNotMatch(svg,/<script|<image |href="https?:/);
 }
});
test("painted porcelain uses the provided sheet once, with the same glaze, rim and blank dragon",()=>{
 const painted=fs.readFileSync(path.join(root,"tiles","painted-sumi.svg"),"utf8");
 const previous=fs.readFileSync(path.join(root,"tiles","sumi.svg"),"utf8");
 const body=svg=>svg.match(/<linearGradient id="glaze"[\s\S]*?<g id="porcelain">[\s\S]*?<\/g>/)[0];
 assert.equal(body(painted),body(previous));
 const png=fs.readFileSync(path.join(root,"../docs/porcelain-sheet.png"));
 const images=[...painted.matchAll(/<image [^>]*?href="data:image\/png;base64,([^"]+)"/g)];
 assert.equal(images.length,1);
 assert.ok(Buffer.from(images[0][1],"base64").equals(png));
 assert.doesNotMatch(painted,/<script\b|href="(?:https?:|file:|\/)/);
 const tiles=[...painted.matchAll(/<view id="tile-([^"]+)"[^>]*>(.*)/g)];
 assert.deepEqual(tiles.map(t=>t[1]).sort(),[...faces].sort());
 const orders=["1m 2m 3m 4m 5m 5mr 6m 7m 8m 9m","1p 2p 3p 4p 5p 5pr 6p 7p 8p 9p",
               "1s 2s 3s 4s 5s 5sr 6s 7s 8s 9s","E S W N P F C"].map(s=>s.split(" "));
 for(const [,code,markup] of tiles){
  assert.equal(markup.match(/href="#porcelain"/g)?.length,1);
  if(code==="P"){
   // The previous generator wrapped the empty honor in a color group.
   const blank=previous.match(/<view id="tile-P"[^>]*>(.*)/)[1].replace(/<g fill="[^"]+"><\/g>/,"");
   assert.equal(markup,blank);
   continue;
  }
  const row=orders.findIndex(r=>r.includes(code)),col=orders[row].indexOf(code);
  const pos=markup.match(/href="#sheet" x="-([\d.]+)" y="-([\d.]+)"/);
  assert.equal(Number(pos[1]),115+123.75*col,code);
  assert.equal(Number(pos[2]),[119.5,290,461.5,633][row],code);
  assert.equal(markup.includes("url(#glint)"),code.endsWith("r"),code);
 }
});
test("Duobaota uses the original outlines for every rank and honor at the intended size",async()=>{
 const svg=fs.readFileSync(path.join(root,"tiles","sumi.svg"),"utf8");
 const {duobaota}=await import("../scripts/sumi_duobaota.mjs");
 assert.match(svg,/颜体多宝塔/);
 assert.doesNotMatch(svg,/<text\b|@font-face|font-family/);
 const chars="一二三四伍六七八九萬東南西北發中";
 assert.deepEqual(Object.keys(duobaota),[...chars]);
 const tile=code=>svg.split('<view id="tile-'+code+'"')[1].split('<view ')[0];
 const check=(markup,ch,lo,hi)=>{
  const [x,y,r,t,d]=duobaota[ch];
  const match=markup.match(/<path data-glyph="(.)" transform="matrix\(([^)]+)\)" d="([^"]+)"/);
  assert.equal(match?.[1],ch);
  assert.equal(match[3],d,ch);
  const [a,b,c,e,dx,dy]=match[2].split(" ").map(Number);
  assert.ok(a>0&&e<0&&b===0&&c===0);
  assert.ok(Math.abs(a*(x+r)/2+dx-35)<1e-6,ch);
  assert.ok(a*x+dx>=8 && a*r+dx<=62 && e*t+dy>=lo && e*y+dy<=hi,ch);
 };
 check(svg.split('<g id="wan">')[1],"萬",49,94);
 for(const [i,ch] of [...chars.slice(0,9)].entries())check(tile((i+1)+"m"),ch,15,47);
 check(tile("5mr"),"伍",15,47);
 for(const [i,key] of [..."ESWNFC"].entries())check(tile(key),chars[i+10],21,87);
 assert.doesNotMatch(tile("P"),/data-glyph/);
});
test("bamboo suit preserves the short and long rows, mirrored eights and red markings",()=>{
 const svg=fs.readFileSync(path.join(root,"tiles","sumi.svg"),"utf8");
 const tile=code=>svg.split('<view id="tile-'+code+'"')[1].split('<view ')[0];
 const uses=(code,id)=>tile(code).split('href="#'+id+'"').length-1;
 assert.equal(uses("1s","peacock"),1);
 assert.equal(uses("8s","bamboo-arch"),2);
 assert.match(tile("8s"),/scale\(1 -1\)/);
 for(const n of [2,3,4,5,6,7,9]){
  const code=n+"s";
  assert.equal(uses(code,n<7?"bamboo":"bamboo-short"),n,code);
  assert.equal((tile(code).match(/fill="#911d20"/g)||[]).length,({5:1,7:1,9:3})[n]||0,code);
 }
 assert.equal(uses("5sr","bamboo"),5);
 assert.equal(tile("5sr").match(/fill="#dc241a"/g).length,6);
});
test("the Duobaota pack shares one wan baseline and keeps dense pips round and separate",()=>{
 const svg=fs.readFileSync(path.join(root,"tiles","sumi.svg"),"utf8");
 const tile=code=>svg.split('<view id="tile-'+code+'"')[1].split('<view ')[0];
 for(const c of [..."123456789"].map(n=>n+"m").concat("5mr")){
  assert.equal(tile(c).match(/<use href="#wan"\/>/g)?.length,1,c);
  assert.ok(!tile(c).includes("undefined"),c);
 }
 const pips=code=>Array.from(tile(code).matchAll(/href="#roundel" transform="translate\(([\d.]+) ([\d.]+)\) rotate\(0\) scale\(([\d.]+)\)"/g),
   ([,x,y,s])=>({x:+x,y:+y,r:10*Number(s)}));
 const dist=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
 for(const code of ["3p","4p","5p","5pr","6p","7p","8p","9p"]){
  const dots=pips(code);
  assert.equal(dots.length,Number(code[0]),code);
  dots.forEach((a,i)=>{
   const dense=Number(code[0])>=6;
   assert.ok(dense?a.r>=9.5&&a.r<=10:a.r>=12.3&&a.r<=12.7,code);
   assert.ok(a.x-a.r>=5 && a.x+a.r<=65 && a.y-a.r>=14 && a.y+a.r<=93,code);
   for(const b of dots.slice(i+1)) assert.ok(dist(a,b)>=a.r+b.r-1e-6,code);
  });
 }
 assert.deepEqual(pips("5p"),pips("5pr"));
 const six=pips("6p");
 assert.ok(six[2].y-six[0].y>1.55*(six[4].y-six[2].y));
 assert.ok(Math.abs(dist(six[2],six[4])-dist(six[2],six[3]))<1e-6);
 const eight=pips("8p");
 assert.ok(eight[6].y-eight[0].y+2*eight[0].r<=77);
 for(const code of ["6p","8p","9p"]){
  const dots=pips(code);
  const cols=code==="9p"?3:2;
  for(let i=0;i<dots.length;i+=cols){
   assert.equal(dots[i].x+dots[i+cols-1].x,70);
   assert.ok(Math.abs(dist(dots[i],dots[i+1])-2*dots[i].r)<.5);
  }
 }
 const seven=pips("7p");
 const [a,b,c,d,e,f,g]=seven;
 assert.equal((a.x+c.x)/2,35);
 assert.equal((a.y+c.y)/2,b.y);
 assert.equal((d.x+e.x)/2,35);
 assert.equal(d.x,f.x);
 assert.equal(e.x,g.x);
 assert.equal(d.y,e.y);
 assert.equal(f.y,g.y);
 for(const [i,j] of [[1,2],[2,4],[3,4],[3,5],[4,6],[5,6]]){
  assert.ok(Math.abs(dist(seven[i],seven[j])-dist(a,b))<1e-6);
 }
});
test("board and training share face mappings, red fives keep ordinary matching keys",()=>{
 const c=vm.createContext({TileFaces:ui});
 vm.runInContext(fs.readFileSync(path.join(root,"js","table.js"),"utf8"),c);
 for(const f of faces){
  const normal=f.replace(/r$/,"");
  const markup=c.tileHtmlForBoard(f,[normal],"lg","riichi-tile");
  assert.ok(markup.includes('data-tile-key="'+normal+'"'));
  assert.ok(markup.includes('src="'+ui.url(f)+'"'));
  assert.match(markup,/<span class="tile-surface"><img /);
  assert.ok(markup.includes("dora "));
  assert.equal(markup.includes("red5 "),f.endsWith("r"));
  assert.ok(ui.url(f,"sumi").endsWith("#tile-"+f));
  assert.match(ui.url(f,"sumi"),/\/painted-sumi\.svg/);
  assert.match(ui.url(f,"duobaota"),/\/sumi\.svg/);
  assert.match(ui.url(f,"indigo"),/indigo\.svg/);
  assert.match(ui.url(f,"celadon"),/riichi\.svg/);
 }
 for(const bad of ["","1x","0m","__proto__","1z","<img>"]){
  assert.equal(ui.url(bad),"");
  assert.equal(c.tileHtmlForBoard(bad,[]),"");
 }
});
test("import requires all 37 PNG names, accepts an optional back and ignores unrelated files",async()=>{
 const c=vm.createContext({createImageBitmap:async()=>({close(){}})});
 vm.runInContext(fs.readFileSync(path.join(root,"js","tile_faces.js"),"utf8"),c);
 const validate=vm.runInContext("TileFaces.validate",c);
 function file(name,w=70,h=100){
  const bytes=Buffer.alloc(24);
  bytes.writeUInt32BE(0x89504e47,0);bytes.writeUInt32BE(0x0d0a1a0a,4);bytes.write('IHDR',12);
  bytes.writeUInt32BE(w,16);bytes.writeUInt32BE(h,20);
  return Object.assign(new Blob([bytes]),{name});
 }
 const files=[..."mps"].flatMap(s=>[..."1234567890"].map(n=>file(n+s+".PNG"))).concat([..."1234567"].map(n=>file(n+"z.png")));
 assert.equal(Object.keys(await validate(files)).length,37);
 assert.equal(Object.keys(await validate([file("-1.png"),file("ph.png"),...files])).length,38);
 await assert.rejects(validate(files.slice(1)),/缺少 1 张/);
 await assert.rejects(validate(files.concat(file("1m.png"))),/重复/);
 await assert.rejects(validate([file("1m.png",200,70),...files.slice(1)]),/竖版/);
 await assert.rejects(validate([Object.assign(new Blob(["corrupt"]),{name:"1m.png"}),...files.slice(1)]),/有效的 PNG/);
});

test("watercolor v5 uses the porcelain shell and 37 distinct names only when installed",()=>{
 const shell=fs.readFileSync(path.join(root,"tiles","watercolor-shell.svg"),"utf8");
 assert.match(shell,/viewBox="0 0 70 100"/);
 assert.doesNotMatch(shell,/<script\b|<image |href="(?:https?:|file:|\/)/);
 const browser=vm.createContext({document:{querySelector:s=>s==='meta[name="watercolor-v5"]'?{}:null}});
 vm.runInContext(fs.readFileSync(path.join(root,"js","tile_faces.js"),"utf8"),browser);
 const installed=vm.runInContext("TileFaces",browser);
 const codes=[..."mps"].flatMap(s=>[..."1234567890"].map(n=>n+s)).concat([..."1234567"].map(n=>n+"z"));
 assert.equal(new Set(faces.map(f=>ui.url(f,"watercolor"))).size,37);
 faces.forEach((f,i)=>{
  const pathName="tiles/watercolor-v5/"+codes[i]+".png";
  assert.equal(ui.url(f,"watercolor"),"/static/"+pathName);
  assert.equal(installed.url(f),"/static/"+pathName);
  assert.equal(ui.url(f),ui.url(f,"sumi"));
 });
 assert.equal(ui.url("../tile","watercolor"),"");
});
