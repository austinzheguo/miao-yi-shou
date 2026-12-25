const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = f => fs.readFileSync(path.resolve(__dirname, '..', f), 'utf8');

test('fresh library, filtering and expanding all preserve start order even with a legacy API', async () => {
  const list = {};
  const linked = {uuid:'match',start_time:1797078925};
  const entries = [
    {id:'missing',created_at:1797574412},
    {id:'early',start_time:1779280606,created_at:1797532659},
    {id:'mismatch',ms_uuid:'other',converted:true,linked_start:linked},
    {id:'linked',ms_uuid:'match',converted:true,linked_start:linked},
    {id:'later',start_time:1797518487000,created_at:1797529794},
    {id:'latest',start_time:'1797526031',created_at:1797526039},
  ].map(e=>({...e,category:'majsoul',source:'majsoul',pov_seat:0,seats:[{seat:0,bads:[]}]}));
  const ui = vm.createContext({
    window:{addEventListener(){}},document:{getElementById:id=>id==='paipuLibList'?list:null},
    fetch:async()=>({ok:true,json:async()=>({entries})}),
  });
  for(const name of ['table','paipu_lib'])vm.runInContext(read('static/js/'+name+'.js'),ui);
  const ids = () => Array.from(list.innerHTML.matchAll(/data-entry-id="([^"]+)"/g),m=>m[1]);
  const wanted=['latest','later','linked','early','missing','mismatch'];
  await ui.refreshPaipuLibrary();
  assert.deepEqual(ids(), wanted);
  assert.equal(entries[0].id,'missing');
  assert.match(list.innerHTML,/12-18 00:47/);
  assert.equal((list.innerHTML.match(/>开局时间未知</g)||[]).length,2);
  ui.setPaipuLibFilter('majsoul');
  assert.deepEqual(ids(), wanted);
  ui.togglePaipuExpand('linked');
  assert.deepEqual(ids(), wanted);
  assert.match(list.innerHTML,/2026-12-12 20:35/);
  assert.equal(ui.libraryTime({category:'play',created_at:1797518487}),1797518487);
});

test('replay scores stay visible alongside turn counts and follow the selected seat', () => {
  const list = {};
  const ui = vm.createContext({
    window:{addEventListener(){}}, document:{getElementById:id=>id==='paipuLibList'?list:null},
  });
  for(const name of ['table','paipu_lib'])vm.runInContext(read('static/js/'+name+'.js'),ui);
  ui.sample = {
    id:'sample', category:'majsoul', source:'majsoul', model_tag:'Miai C 2612',
    ledger_version:"ledger-v3", score_version:vm.runInContext('MIAI_SCORE_VERSION',ui), pov_seat:3, overall_play:55.1,
    seats:[{seat:0,overall_play:64,overall_luck:87},{seat:3,overall_play:55.1,overall_luck:72}],
    lead:{ref:'123456789abc',hit:133,count:199,bad:30,mid:26,waiting:1},
  };
  const checkPov=()=>{
    assert.match(list.innerHTML,/操作分 <b>55\.1<\/b>[\s\S]*运气分 <b>72/);
    assert.match(list.innerHTML,/首选 133\/199[\s\S]*待核 1 手/);
    assert.match(list.innerHTML,/class="pl-grade pl-low" data-action="lead" data-seat="3" data-filter="low" data-ref="123456789abc"[^>]*>明显分歧 30</);
    assert.match(list.innerHTML,/class="pl-grade pl-mid" data-action="lead" data-seat="3" data-filter="mid" data-ref="123456789abc"[^>]*>可改进 26</);
    assert.equal((list.innerHTML.match(/class="pl-score-pair"/g)||[]).length,1);
    assert.doesNotMatch(list.innerHTML,/Miai C/);
  };
  vm.runInContext('paipuLibEntries=[sample];renderPaipuLibrary()',ui);
  checkPov();
  assert.match(list.innerHTML,/data-action="miai-mistakes"/);
  ui.togglePaipuExpand('sample');
  checkPov();
  assert.match(list.innerHTML,/data-action="lead"/);
  ui.setPaipuSeat('sample',0);
  assert.match(list.innerHTML,/操作分 <b>64\.0<\/b>[\s\S]*运气分 <b>87/);
  assert.doesNotMatch(list.innerHTML,/天选|天谴|好调|平常/);
  assert.doesNotMatch(list.innerHTML,/pl-turn-counts|可改进 26|明显分歧 30/);
  assert.match(list.innerHTML,/可改进 · 未存/);
  ui.togglePaipuExpand('sample');
  checkPov();
  ui.sample.lead=null;
  ui.sample.seats[1].overall_play=0;
  ui.sample.seats[1].overall_luck=null;
  ui.renderPaipuLibrary();
  assert.match(list.innerHTML,/操作分 <b>0\.0<\/b>[\s\S]*运气分 <b>—<\/b>/);
  assert.doesNotMatch(list.innerHTML,/pl-turn-counts|NaN|undefined/);
});

test('the dropdown and filenames use the same UTC+8 game clock', () => {
  const src=read('scripts/konten-dojo.user.js');
  const helpers=src.slice(src.indexOf('  function gameSeconds('),src.indexOf('  function getRoomName('));
  const ui=vm.createContext({});
  vm.runInContext(helpers,ui);
  assert.equal(ui.formatFileDate(1797526031000),'20261218_0047');
  assert.equal(ui.formatFileDate(null),'时间未知');
  const sample=[{}, {head:{startTime:1797078925}}, {head:{start_time:'1797526031000'}}];
  const ordered=ui.replayOrder(sample);
  assert.equal(ordered[0],sample[2]);
  assert.equal(ordered[2],sample[0]);
  assert.ok(!src.includes('Array.from(state.replays.values()).reverse()'));
});
