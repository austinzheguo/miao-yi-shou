const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"), test=require("node:test");
const html=fs.readFileSync(path.join(__dirname,"../static/index.html"),"utf8");
const js=fs.readFileSync(path.join(__dirname,"../static/js/paipu_lib.js"),"utf8");
test("Only local and official share link paths are offered, historical report import remains",()=>{
  assert.doesNotMatch(html+js,/ninklang|studio_status|plProvider|牌谱工房/);
  assert.match(html,/经典检讨报告 HTML/);
  assert.match(js,/report \? "report" : "local"/);
  assert.match(js,/data.web_url/);
  assert.match(html,/本机脚本更新/);
});
test("Ordinary questions do not offer a two-button mode",()=>{
  const sel=html.split('id="pzChoiceSel"')[1].split("</select>")[0];
  assert.doesNotMatch(sel,/value="2"/);
  assert.match(sel,/自由切/);assert.match(sel,/4选1/);
});
