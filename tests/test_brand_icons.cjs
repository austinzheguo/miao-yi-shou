const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const read = name => readFileSync(resolve(__dirname, "..", name));

test("Windows, web icons and both userscript badges use the same PNGs", () => {
  const ico = read("static/icon.ico");
  for (const name of ["miao-paw-five", "miao-red-dragon"]) {
    assert.ok(ico.equals(read("static/brand/" + name + ".ico")), name);
  }
  assert.equal(ico.readUInt32LE(0), 65536);
  const frames = new Map();
  for (let i=0; i<ico.readUInt16LE(4); i++) {
    const pos = 6+16*i, n = ico[pos] || 256;
    const start = ico.readUInt32LE(pos+12);
    const data = ico.subarray(start, start+ico.readUInt32LE(pos+8));
    assert.equal(ico[pos+1], ico[pos]);
    assert.equal(data.readUInt32BE(0), 0x89504e47);
    assert.equal(data.readUInt32BE(16), n);
    assert.equal(data.readUInt32BE(20), n);
    assert.equal(data[25], 6); // RGBA
    frames.set(n, data);
  }
  assert.deepEqual([...frames.keys()], [16,20,24,32,40,48,64,80,96,128,180,192,256]);
  for (const n of [16,32,64,180]) {
    assert.ok(frames.get(n).equals(read("static/brand/miao-"+n+".png")));
  }
  const js = read("scripts/konten-dojo.user.js").toString();
  const uri = "data:image/png;base64," + frames.get(48).toString("base64");
  assert.ok(js.match(/^\/\/ @icon\s+(\S+)/m)?.[1] === uri);
  assert.ok(js.match(/<img class="brand-emblem"[^>]+src="([^"]+)"/)?.[1] === uri);
});
