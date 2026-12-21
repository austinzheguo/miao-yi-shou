// Run with node --test tests/test_candidate_rating.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const library = {};
const ui = vm.createContext({
  window: { addEventListener() {} },
  document: { getElementById: id => id === "paipuLibList" ? library : null },
});
for (const file of ["table.js", "paipu_lib.js"]) {
  const src = fs.readFileSync(path.join(__dirname, "../static/js", file), "utf8");
  vm.runInContext(src, ui, { filename: file });
}

test("Miai ratings display one decimal but preserve the full bar width", () => {
  const rating = ui.candidateRating(2, 0.51);
  assert.equal(rating.text, "40.2 / 100");
  assert.equal(rating.width, 100 / (1 + (2 - 0.51)));
  assert.match(rating.tip, /单手分.*不代表胜率.*评价差 1\.49.*训练差 1\.49/);
  assert.equal(ui.candidateRating(-3, -3).text, "100.0 / 100");
  assert.equal(ui.candidateRating(0, -1).text, "50.0 / 100");
  assert.match(ui.candidateRating(0, -0.3999).tip, /差 < 0\.40/);
  assert.match(ui.candidateRating(0, -1.0001).tip, /差 > 1\.00/);
  assert.deepEqual(ui.candidateRating(0, -1, true), ui.actionGap(0, -1, true));
});

test("weights use the same candidate group and the model's display temperature", () => {
  for (const [legacy, temperature] of [[false, 0.4], [true, 0.85]]) {
    const weights = ui.candidateWeights([{ q: 0 }, { q: temperature }, { q: 0 }], legacy);
    assert.ok(Math.abs(weights[0] - 100 / (Math.E + 2)) < 1e-12);
    assert.equal(weights[0], weights[2]);
    assert.ok(Math.abs(weights.reduce((sum, p) => sum + p) - 100) < 1e-12);
  }
  assert.deepEqual(Array.from(ui.candidateWeights([{ q: 1000 }, { q: 1000 }])), [50, 50]);
  assert.deepEqual(Array.from(ui.candidateWeights([{ q: -2 }])), [100]);
  assert.deepEqual(Array.from(ui.candidateWeights([])), []);
});

test("invalid values cannot produce a rating or a misleading partial distribution", () => {
  for (const q of [undefined, null, "", false, NaN, Infinity, -Infinity]) {
    assert.equal(ui.candidateRating(0, q).text, "—");
    assert.equal(ui.candidateRating(q, 0, true).text, "—");
    assert.deepEqual(Array.from(ui.candidateWeights([{ q: 0 }, { q }])), [null, null]);
  }
  assert.equal(ui.candidateRating(0, 1).text, "—");
});

function renderArchive(model_tag, score_version, q_loss) {
  const seat = {
    seat: 0, rank: 2, bad_count: 1,
    bads: [{ label: "东一", turn: 4, actual: "5s", best: "8s", q_loss }],
  };
  ui.entry = { id: "example", category: "majsoul", model_tag, score_version, pov_seat: 0, seats: [seat] };
  vm.runInContext("paipuLibEntries = [entry]; paipuLibExpandedId = entry.id; renderPaipuLibrary()", ui);
  return library.innerHTML;
}

test("archived gaps convert only for an explicit Miai 2612 tag", () => {
  for (const version of ["miai-c-2612-policy-1"]) {
    const html = renderArchive("Miai C 2612", version, 1.5);
    assert.match(html, /单手分 40\.0 \/ 100/);
    assert.match(html, /title="[^"]*评价差 1\.50[^"]*训练差 1\.50/);
  }
  for (const tag of [undefined, "", "Mortal-S42"]) {
    const html = renderArchive(tag, "miai-c-2612-policy-1", 1.5);
    assert.match(html, />差 1\.50<\/span>/);
    assert.doesNotMatch(html, /单手分/);
  }
  assert.match(renderArchive("Miai C 2612", "miai-c-2612-policy-1", null), /单手分 —/);
});
