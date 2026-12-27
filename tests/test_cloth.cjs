const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const table = fs.readFileSync(path.resolve(__dirname,"../static/js/table.js"),"utf8");
test("desktop and phone use plain green without overwriting an existing cloth selection", () => {
  for (const phone of [false,true]) {
    for (const saved of [null,"sakura","plain","indigo","invalid"]) {
      const key = "konten_dojo_table_cloth_v1";
      const writes = new Map();
      const dataset = phone ? {phone:"true"} : {};
      const ctx = vm.createContext({
        document:{body:{dataset},querySelectorAll:()=>[]},
        localStorage:{getItem:k=>k===key?saved:null,setItem:(k,v)=>writes.set(k,v)}
      });
      vm.runInContext(table,ctx);
      ctx.initTileBack();
      assert.equal(dataset.cloth,["sakura","indigo"].includes(saved)?saved:"plain");
      assert.equal(writes.has(key),false);
      ctx.setTableCloth("indigo");
      assert.equal(writes.get(key),"indigo");
    }
  }
});
