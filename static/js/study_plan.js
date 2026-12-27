// A review deck is made from the saved POV only. Switching the seat in a
// replay's detail view is deliberately independent of the player's scope.
const StudyPlan = (() => {
  const labels = Object.freeze({
    pressure:"受压切牌", riichi:"立直取舍", call:"鸣牌取舍", discard:"常规切牌",
    kan:"杠牌取舍", win:"和牌取舍", special:"九种九牌"
  });

  const validStats=t=>Number.isSafeInteger(t?.decisions) && t.decisions>0 &&
    Number.isSafeInteger(t.bad_count) && t.bad_count>=0 && t.bad_count<=t.decisions;

  function hasLedger(seat) {
    if (!seat?.by_topic || typeof seat.by_topic!=="object" || Array.isArray(seat.by_topic) ||
        !Array.isArray(seat.bads)) return false;
    let decisions=0,bad=0;
    for(const [id,t] of Object.entries(seat.by_topic)){
      if(!Object.hasOwn(labels,id) || !validStats(t)) return false;
      decisions+=t.decisions; bad+=t.bad_count;
    }
    // Check complete archived ledgers. Partial previews may lack aggregate counts.
    if (seat.decisions!==undefined && decisions!==seat.decisions) return false;
    if (seat.bad_count!==undefined) {
      if (seat.bad_count!==bad || bad!==seat.bads.length) return false;
      const left=new Map(Object.entries(seat.by_topic).map(([key,t])=>[key,t.bad_count]));
      for(const b of seat.bads) {
        if(!b || !left.get(b.topic) || !Number.isInteger(b.round_idx) || b.round_idx<0 ||
            !Number.isFinite(b.q_loss) || !b.actual || !b.best) return false;
        left.set(b.topic,left.get(b.topic)-1);
      }
    }
    return true;
  }

  const roomIds=new Map([
    [2,"铜之间"],[3,"铜之间"],[5,"银之间"],[6,"银之间"],[8,"金之间"],[9,"金之间"],
    [11,"玉之间"],[12,"玉之间"],[15,"王座之间"],[16,"王座之间"]
  ]);
  const modes=new Map([["4p-red-east","东风"],["4p-red-half","半庄"]]);
  const span=[50,100,200];
  const account=k=>typeof k==="string" && /^[0-9a-f]{24}$/.test(k)?k:"";
  const seconds=s=>Number.isSafeInteger(s) && s>=1483228800 && s<4102444800?s:0;
  const stamp=e=>Number.isSafeInteger(e.created_at)?e.created_at:0;
  const alias=(id,seat)=>typeof id==="string" && id.trim()?seat+"#"+id.trim().toLowerCase():"";
  const byStart=(a,b)=>b.start-a.start || stamp(b.entry)-stamp(a.entry);
  function clock(value){
    if(!seconds(value))return "";
    return new Date((value+8*3600)*1000).toISOString().slice(0,16).replace("T"," ");
  }
  function roomName(e){
    const label=String(e.room||"").replace("銀","银").replace("銅","铜").replace("の間","之间");
    return roomIds.get(e.room_id) || /(?:王座|玉|金|银|铜)之间|友人场|比赛场|活动场/.exec(label)?.[0] || "";
  }
  function tableMode(e){
    if(modes.has(e.game_mode))return e.game_mode;
    if(roomIds.has(e.room_id))return [2,5,8,11,15].includes(e.room_id)?"4p-red-east":"4p-red-half";
    if(/东风|東風/.test(e.room))return "4p-red-east";
    if(/半庄|半荘/.test(e.room))return "4p-red-half";
    return "";
  }

  // A snapshot is a fixed chronological population. Build the UUID index before
  // intersecting with local games, never take "the latest 200 available files".
  function snapshots(catalogs){
    const bySeat=new Map(), items=[];
    for(const c of Array.isArray(catalogs)?catalogs:[]){
      const key=account(c?.account_key), room=roomIds.get(c?.room_id);
      if(!key || !room || !modes.has(c.game_mode) || !Array.isArray(c.records))continue;
      const records=[], seen=new Set();
      for(const r of c.records){
        const id=alias(r?.uuid,r?.seat);
        if(!id || !seconds(r.start_time) || !Number.isInteger(r.seat) || r.seat<0 || r.seat>3)continue;
        const uuid=id.slice(2);
        if(seen.has(uuid))continue;
        seen.add(uuid);
        records.push({id,start:r.start_time});
      }
      if(!records.length)continue;
      records.sort((a,b)=>b.start-a.start);
      const snapshot={key,room,mode:c.game_mode,roomId:c.room_id,
        date:/^\d{4}-\d{2}-\d{2}$/.test(c.as_of)?c.as_of:clock(records[0].start).slice(0,10),
        size:records.length, newest:records[0].start};
      items.push(snapshot);
      records.forEach(({id,start},index)=>{
        // A collision between identities is ambiguous. Never merge those seats.
        bySeat.set(id,bySeat.has(id)?null:{snapshot,start,index});
      });
    }
    return {bySeat,items};
  }

  function groups(entries,catalogs=[]) {
    const {bySeat,items}=snapshots(catalogs);
    const out=new Map(), candidates=[], parent=new Map();
    // Union aliases first so an intervening linked report collapses both copies
    // even when it happens to be older than the two original archives.
    function root(id){
      let k=id;
      while(parent.has(k))k=parent.get(k);
      if(k!==id)parent.set(id,k);
      return k;
    }
    for (const e of entries) {
      if (e?.personal_match===false || (e?.section && e.section!=="majsoul") || e?.category!=="majsoul" || e.source!=="majsoul" || e.ruleset!=="mjsoul" ||
          !e.id || !Array.isArray(e.seats) || !Number.isInteger(e.pov_seat) ||
          e.pov_seat<0 || e.pov_seat>3) continue;
      const seat=e.seats.find(s=>s?.seat===e.pov_seat);
      if (!hasLedger(seat)) continue;
      const uuid=alias(e.ms_uuid,e.pov_seat), link=alias(e.report_key,e.pov_seat);
      const id=root("entry:"+e.id);
      for(const other of [uuid,link]){
        if(other && root(other)!==id)parent.set(root(other),id);
      }
      let key=e.seat_detected===false?"":account(e.account_key);
      const match=bySeat.get(uuid);
      const t=seconds(e.start_time);
      const room=roomName(e);
      const mode=tableMode(e);
      const snap=match?.snapshot;
      // Only a converted report with a known, matching POV may borrow identity.
      // A disagreement about the account/room/time excludes the snapshot join.
      const joined=snap && (key?key===snap.key:e.converted && e.seat_detected===true) &&
        (!t || t===match.start) && (!room || room===snap.room) &&
        (!e.room_id || e.room_id===snap.roomId) && (!mode || mode===snap.mode);
      if(joined)key=snap.key;
      candidates.push({id,key,entry:e,seat,start:t||(joined?match.start:0),
        snapshot:joined?snap:null, index:joined?match.index:-1,
        room:room||(joined?snap.room:"未知房间"),mode:mode||(joined?snap.mode:"unknown")});
    }
    candidates.sort((a,b)=>Number(!!b.key)-Number(!!a.key) ||
      Number(!!a.entry.converted)-Number(!!b.entry.converted) || stamp(b.entry)-stamp(a.entry));
    const seen=new Set();
    for(const game of candidates) {
      const canonical=root(game.id);
      if(seen.has(canonical))continue;
      seen.add(canonical);
      const id=game.key?"account:"+game.key:"game:"+game.entry.id;
      if(!out.has(id))out.set(id,{id,key:game.key,unknown:!game.key,games:[],
        snapshots:items.filter(s=>s.key===game.key)});
      out.get(id).games.push(game);
    }
    const result=[...out.values()];
    for(const g of result){
      g.games.sort(byStart);
      g.name=g.games.map(x=>String(x.seat.name || x.entry.pov_name || "").trim()).find(Boolean)||"未命名视角";
    }
    return result.sort((a,b)=>Number(a.unknown)-Number(b.unknown)||b.games.length-a.games.length);
  }

  function scope(group,room="all",mode="all",range="all"){
    const rooms=[...new Set(group.games.map(g=>g.room))];
    if(!rooms.includes(room))room="all";
    const table=group.games.filter(g=>room==="all" || g.room===room);
    const lengths=[...new Set(table.map(g=>g.mode))];
    if(!lengths.includes(mode))mode="all";
    const local=table.filter(g=>mode==="all" || g.mode===mode);
    const dated=local.filter(g=>g.start);
    const periods=[{id:"all",name:"全部 "+local.length+" 场",games:local}];
    if(local.length>5)periods.push({id:"recent",name:"最近入库 5 场",
      games:[...local].sort((a,b)=>stamp(b.entry)-stamp(a.entry)).slice(0,5)});
    for(const n of span){
      if(dated.length)periods.push({id:"local-"+n,name:"本机开局近 "+n+" 场",games:dated.slice(0,n)});
    }
    const coverage=[];
    for(const s of group.snapshots){
      if((room!=="all" && s.room!==room) || (mode!=="all" && s.mode!==mode))continue;
      const name=s.room.replace("之间","")+(s.mode==="4p-red-half"?"南":"东");
      const windows=[];
      for(const n of span){
        if(s.size<n)continue;
        const w={id:"snap-"+s.roomId+"-"+n,name:name+"快照近 "+n+" 场",n,
          games:local.filter(g=>g.snapshot===s && g.index<n).sort((a,b)=>a.index-b.index)};
        periods.push(w);windows.push(w);
      }
      if(windows.length)coverage.push({name,date:s.date,windows,
        newer:local.filter(g=>g.mode===s.mode && g.room===s.room && g.start>s.newest).length});
    }
    const single=local.find(g=>g.entry.id===range);
    const selected=periods.find(p=>p.id===range) || (single?{id:range,games:[single]}:periods[0]);
    return {rooms,lengths,room,mode,local,periods,coverage,missing:local.length-dated.length,
      games:selected.games,range:selected.id};
  }

  function summarize(games,progress,day) {
    const map=new Map(), tasks=[], seen=new Set();
    let n=0, bad=0, today=0, good=0, helped=0;
    for (const {entry:e,seat} of games) {
      for (const [id,stats] of Object.entries(seat?.by_topic || {})) {
        if (!Object.hasOwn(labels,id) || !validStats(stats)) continue;
        if (!map.has(id)) map.set(id,{id,n:0,bad:0,games:0,opportunityGames:0,ready:0});
        const t=map.get(id);
        n+=stats.decisions; t.n+=stats.decisions;
        bad+=stats.bad_count; t.bad+=stats.bad_count;
        t.opportunityGames++;
        if(stats.bad_count) t.games++;
      }
      for (const b of Array.isArray(seat?.bads)?seat.bads:[]) {
        const key=b?.study_key;
        if (typeof key!=="string" || !key || seen.has(key) || !Object.hasOwn(labels,b.topic) ||
            !validStats(seat.by_topic?.[b.topic]) || !Number.isInteger(b.round_idx) ||
            b.round_idx<0 || !Number.isFinite(b.q_loss)) continue;
        seen.add(key);
        const row=progress[key], ready=!row || row.due<=day;
        if (row?.last===day) {
          if (row.verdict==="assisted") helped++;
          else {today++; if(row.verdict==="ok") good++;}
        }
        if (ready && map.has(b.topic)) map.get(b.topic).ready++;
        tasks.push({key,entry_id:e.id,round:b.round_idx,topic:b.topic,late:!!b.avoid_four,
                    label:b.label,turn:b.turn,gap:b.q_loss,row,ready});
      }
    }
    const topics=[...map.values()];
    // Do not label a single difficult position as a recurring weakness.
    const stable=t=>t.games>=2 && t.n>=20;
    topics.sort((a,b)=>Number(stable(b))-Number(stable(a)) ||
      (stable(a) ? b.bad/b.n-a.bad/a.n : 0) || b.bad-a.bad || b.n-a.n);
    const focus=topics.find(stable)?.id;
    const due=tasks.filter(t=>t.row && t.ready).length;
    const fresh=tasks.filter(t=>!t.row).length;
    const next=tasks.filter(t=>!t.ready).map(t=>t.row.due).sort()[0];
    return {n,bad,topics,tasks,focus,today,good,helped,due,fresh,next};
  }

  function history(tasks) {
    const counts=new Map();
    let attempts=0, good=0, helped=0;
    for(const {topic:id,row} of tasks) {
      if(!row)continue;
      if(!counts.has(id)) counts.set(id,{id,attempts:0,good:0,streaks:0,cards:0});
      const c=counts.get(id);
      c.attempts+=row.attempts;
      c.good+=row.good;
      c.cards++;
      if(row.streak>=2)c.streaks++;
      attempts+=row.attempts;
      good+=row.good;
      helped+=row.assisted;
    }
    return {attempts,good,helped,groups:[...counts.values()]};
  }

  function plan(report,topic,mode,limit) {
    const items=report.tasks.filter(t=>t.ready &&
      (topic==="all" || (topic==="late" ? t.late : t.topic===topic)) &&
      (mode==="all" || (mode==="due" ? !!t.row : !t.row)));
    const priority=(a,b)=>Number(!!b.row)-Number(!!a.row) ||
      (a.row?.due||"").localeCompare(b.row?.due||"") ||
      (b.row?.misses||0)-(a.row?.misses||0) ||
      Number(b.topic===report.focus)-Number(a.topic===report.focus);
    items.sort((a,b)=>priority(a,b) || b.gap-a.gap);
    // Pick the best eligible turn of each hand before interleaving replays.
    // A second turn in the same game must never lose its earlier due date.
    const selected=[], used=new Set();
    for(let i=0; i<items.length && selected.length<limit;){
      const first=items[i], waves=[], depth=new Map();
      do {
        const t=items[i++], id=t.entry_id, key=id+"#"+t.round;
        if(used.has(key)) continue;
        used.add(key);
        const level=depth.get(id)||0;
        depth.set(id,level+1);
        (waves[level]??=[]).push(t);
      } while(i<items.length && priority(first,items[i])===0);
      for(const wave of waves) {
        for(const t of wave) {
          selected.push(t);
          if(selected.length===limit) return selected;
        }
      }
    }
    return selected;
  }
  return {labels,groups,scope,clock,modes,summarize,plan,history,hasLedger};
})();
if(typeof module!=="undefined" && module.exports) module.exports=StudyPlan;
