const test=require("node:test"),assert=require("node:assert/strict");
const path=require("node:path"),fs=require("node:fs"),vm=require("node:vm");
const read=name=>fs.readFileSync(path.resolve(__dirname,"..",name),"utf8");
const keypad=read("static/js/pin_pad.js");

test("pairing and settings use the same touch keypad without storing input",()=>{
  const controls=read("static/js/phone_pin.js"),html=read("static/index.html"),pair=read("phone_pair.html");
  assert.match(html,/id="preferences"[\s\S]*?id="fixedPrefs"/);
  assert.match(html,/id="fixedManage"/);
  assert.match(html,/id="fixedInput" type="password" maxlength="12" inputmode="numeric" autocomplete="off"/);
  assert.match(pair,/\/\* PIN_PAD \*\//);
  assert.match(pair,/id="pin" type="password" inputmode="numeric"/);
  assert.doesNotMatch(controls+keypad,/localStorage|sessionStorage|document\.cookie|console\.|location\.|innerHTML|https?:\/\//);
  assert.doesNotMatch(pair,/localStorage|document\.cookie|console\.|location\.(search|hash)|innerHTML/);
  assert.equal((pair.match(/sessionStorage\.setItem\([^)]+\)/g)||[]).join(""),'sessionStorage.setItem("miaoPaired","1")');
  assert.match(controls,/redirect:"error"/);
});

test("keypad handles zero, length limit, clearing and backspace without focus or native keyboard",()=>{
  const pad=[],listeners={},count={};
  const input={value:"",maxLength:12,addEventListener(type,fn){listeners[type]=fn;},
               dispatchEvent(e){listeners[e.type]();}};
  const context=vm.createContext({document:{createElement:()=>({addEventListener(type,fn){this[type]=fn;}})},Event});
  const clear=vm.runInContext(keypad+"\npinPad",context)(input,{append:key=>pad.push(key)},count);
  assert.equal(pad.length,12);
  assert.ok(pad.every(b=>b.type==="button"));
  function tap(key){pad.find(b=>b.textContent===key).click();}
  tap("0");tap("退格");assert.equal(input.value.length,0);
  for(let i=0;i<14;i++)tap(String(i%10));
  assert.equal(input.value.length,12);assert.equal(input.value.charAt(0),"0");
  assert.equal(count.textContent,"已输入 12 位");tap("清空");assert.equal(input.value.length,0);
  input.disabled=true;tap("1");assert.equal(input.value.length,0);
  clear();assert.equal(count.textContent,"已输入 0 位");
});
