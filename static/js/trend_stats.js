// The browser and the local cache builder use the same per-game counters.
// No model, browser storage or network calls belong in the statistical core.
const TrendStats = (() => {
  "use strict";
  const revision = 1;
  let owner=0,account="";
  function configure(profile) {
    if(!Number.isSafeInteger(profile?.owner)||profile.owner<=0||profile.owner>=2**32||
       !/^[0-9a-f]{24}$/.test(profile.account))throw Error("Invalid local profile");
    owner=profile.owner;account=profile.account;
  }
  const groups = ["核心", "攻守", "立直", "副露", "得失", "顺位"];
  // numerator, opportunity count, source field, display unit, desirable direction
  const definitions = [
    ["lost",0,"放铳率","lost","n","放铳率","%",-1,"放铳小局 ÷ 全部小局。一炮多响只计一次放铳。","先拆开副露、立直和门清三类放铳，找出承担风险最多的状态。"],
    ["ri",0,"立直率","ri","n","立直率","%",0,"立直局数 ÷ 全部小局。包含宣言牌放铳。","结合立直好型率和立直后和牌率，区分积极抢先与过早锁手。"],
    ["open",0,"副露率","open","n","副露率","%",0,"吃、碰或明杠过的局数 ÷ 全部小局。暗杠不算副露。","同时看副露后和牌与放铳。先确认鸣牌带来的速度、打点和退路。"],
    ["ol",0,"副露后放铳率","ol","open","副露后放铳率","%",-1,"副露后放铳局数 ÷ 副露局数。仅比较开门后的风险。","回看第一次鸣牌后遇立直的局面。仍有两向听时，先找能连续避险的两张牌。"],
    ["good",0,"立直好型率","good","ri","立直好型2","%",1,"立直时听牌合计未见至少 6 枚的局数 ÷ 立直局数。扣除手牌、牌河、副露与宝牌指示牌，赤五合并。","多面听也可能只剩几枚。比较即立、改良和默听，先数实际未见张。"],
    ["tenpai",0,"流局听牌率","tenpai","draw","流听率","%",1,"荒牌流局时听牌局数 ÷ 荒牌流局数。途中流局不进分母。","结合终盘点差与放铳率。争听前先比较听牌罚符收益和最后一张危险牌的代价。"],
    ["win",1,"和牌率","win","n","和牌率","%",1,"和牌局数 ÷ 全部小局。","对照平均打点和放铳率，检查提速是否真的增加净收益。"],
    ["tsumo",1,"自摸率","tsumo","win","自摸率","%",0,"自摸和牌局数 ÷ 和牌局数。","自摸波动大，结合和牌率与立直好型率一起看。"],
    ["dama",1,"默听和牌占比","dama","win","默听率","%",0,"门清未立直和牌局数 ÷ 和牌局数。","结合点差、手役与听牌质量，评估默听是否能确保目标顺位。"],
    ["closed",1,"门清未立直放铳率","cl","closed",null,"%",-1,"门清未立直放铳局数 ÷ 门清未立直局数。由总量扣去立直和副露部分得到。","重点复查还没开门、没立直时的危险牌，尤其是手牌还远时。"],
    ["draw",1,"流局率","draw","n","流局率","%",0,"荒牌流局局数 ÷ 全部小局。","流局多时结合流局听牌率，判断是合理防守还是错过听牌。"],
    ["wt",1,"和了巡数","wt","win","和了巡数","巡",0,"和牌巡目总和 ÷ 和牌局数。按全桌舍牌进度折算。","提早和牌能减少被动局面，也要看打点有没有下降。"],
    ["first",2,"先制立直率","first","ri","先制率","%",0,"先制立直局数 ÷ 立直局数。","先制多不一定和得快，结合好型率判断是否过早锁定弱听。"],
    ["chase",2,"追立率","chase","ri","追立率","%",0,"追立局数 ÷ 立直局数。","追立前比较听牌枚数、打点、亲子和点差，尤其注意对手是亲家时。"],
    ["chased",2,"被追立率","chased","ri","被追率","%",0,"立直后遇追立的局数 ÷ 立直局数。","连同先制率阅读。先制机会变多也可能增加被追立的机会。"],
    ["rt",2,"立直巡目","rt","ri","立直巡目","巡",0,"立直巡目总和 ÷ 立直局数。第一张舍牌为第 1 巡，每次舍牌增加 0.25 巡。","若立直变晚且好型率没改善，复查中盘多余的改良和浮牌选择。"],
    ["multi",2,"立直多面率","multi","ri","立直多面","%",1,"至少两种听牌的立直局数 ÷ 立直局数。","多面率高而好型率低时，检查是否忽略了牌河和他家副露中的已见张。"],
    ["rw",2,"立直后和牌率","rw","ri","立直后和牌率","%",1,"立直和牌局数 ÷ 立直局数。","核对好型、巡目和追立比例，避免把短期空摸归因于单一选择。"],
    ["rl",2,"立直后放铳率","rl","ri","立直后放铳率","%",-1,"含宣言牌放铳的立直放铳局数 ÷ 立直局数。","先看不含宣言牌的放铳率。如果差额大，重点检查宣言牌本身的危险度。"],
    ["rlLate",2,"立直成立后放铳率","rlLate","ri","立直后非瞬间放铳率","%",-1,"扣除宣言牌放铳后的放铳局数 ÷ 全部立直局数。","立直后无法自由防守，复盘应回到按下立直之前。"],
    ["rd",2,"立直后流局率","rd","ri","立直后流局率","%",0,"立直后荒牌流局局数 ÷ 立直局数。","结合立直巡目和听牌枚数，检查是否晚巡频繁立直。"],
    ["ow",3,"副露后和牌率","ow","open","副露后和牌率","%",1,"副露和牌局数 ÷ 副露局数。","核对第一声是否真正加速，鸣后有无明确役种和足够进张。"],
    ["od",3,"副露后流局率","od","open","副露后流局率","%",0,"副露后荒牌流局局数 ÷ 副露局数。","结合副露后放铳率区分主动撤退和推进受阻。"],
    ["shareO",3,"放铳时副露占比","ol","lost","放铳时副露率","%",0,"副露后放铳局数 ÷ 放铳局数。与副露后放铳率的分母不同。","先比较副露频率，再判断风险是否特别集中在开门手。"],
    ["shareR",2,"放铳时立直占比","rl","lost","放铳时立直率","%",0,"立直后放铳局数 ÷ 放铳局数。","和立直率配对，判断放铳的构成有没有改变。"],
    ["value",4,"平均打点","points","win","平均打点","点",1,"和牌所得点数之和 ÷ 和牌局数。扣除自己的当局立直棒。","结合和牌率评估高打点是否足以抵消速度损失。"],
    ["cost",4,"平均铳点","cost","lost","平均铳点","点",-1,"放铳支付总点数 ÷ 放铳局数。多家荣和按整局支付计算。","回看大额放铳，区分对亲家、染手与普通立直的风险。"],
    ["gain",4,"打点效率","points","n","打点效率","点",1,"和牌所得点数之和 ÷ 全部小局。","拆成和牌率和平均打点，分别找出速度与价值的变化。"],
    ["loss",4,"铳点损失","cost","n","铳点损失","点",-1,"放铳支付总点数 ÷ 全部小局。","拆成放铳率和平均铳点，判断是次数变多还是单次代价变大。"],
    ["net",4,"净打点效率","net","n","净打点效率","点",1,"和牌所得减放铳支付，再除以全部小局。未包含被自摸和流局等收支。","结合平均顺位与四位率看，尤其留意南场是否过度承担风险。"],
    ["rin",4,"立直和牌收入","rin","rw","立直收入","点",1,"立直和牌净收入 ÷ 立直和牌局数。","立直打点波动明显，同时检查立直和牌率。"],
    ["rout",4,"立直放铳支出","rout","rl","立直支出","点",-1,"立直放铳总支出 ÷ 立直放铳局数。成立后放铳包含自己的立直棒。","先看放铳样本数，少数大牌就能显著改变均值。"],
    ["rank",5,"平均顺位","rank","games","avg_rank","位",-1,"终局顺位总和 ÷ 场数。同分按起始座位次序。","结合一位率与四位率，判断顺位变化来自争一还是避四。"],
    ["top",5,"一位率","top","games","rank_rates.0","%",1,"一位场次 ÷ 场数。","对照四位率，检查争一时的风险收益。"],
    ["second",5,"二位率","second","games","rank_rates.1","%",0,"二位场次 ÷ 场数。","结合一位率与平均顺位评估守二和争一。"],
    ["third",5,"三位率","third","games","rank_rates.2","%",0,"三位场次 ÷ 场数。","结合四位率判断是不是成功避四。"],
    ["fourth",5,"四位率","fourth","games","rank_rates.3","%",-1,"四位场次 ÷ 场数。","优先回看南三和南四，检查三四位点差和直击条件。"],
    ["fly",5,"被飞率","fly","games","negative_rate","%",-1,"终局点数小于零的场次 ÷ 场数。","回看低点时的大额放铳，确认是否还有降低损失的退路。"]
  ];
  const metrics=definitions.map(([id,group,label,num,den,source,unit,dir,definition,tip])=>
    ({id,group,label,num,den,source,unit,dir,definition,tip}));
  const fields=[...new Set(metrics.flatMap(m=>[m.num,m.den]))];
  const blank=()=>Object.fromEntries(fields.map(k=>[k,0]));
  const valid=c=>!!c && fields.every(k=>Number.isFinite(c[k])) && c.games===1 && c.n>0 &&
    metrics.every(m=>m.unit!=="%" || (Number.isSafeInteger(c[m.num]) && c[m.num]>=0 && c[m.num]<=c[m.den])) &&
    Number.isSafeInteger(c.n) && c.closed===c.n-c.open-c.ri && c.closed>=0 &&
    c.win+c.lost+c.draw<=c.n && c.cl+c.ol+c.rl===c.lost && c.rw+c.ow+c.dama===c.win &&
    c.rlLate<=c.rl && c.first+c.chase===c.ri && c.od+c.rd<=c.draw &&
    c.rw+c.rl+c.rd<=c.ri && c.ow+c.ol+c.od<=c.open && c.net===c.points-c.cost &&
    c.top+c.second+c.third+c.fourth===1 && c.rank===c.top+2*c.second+3*c.third+4*c.fourth;
  const norm=t=>t.replace(/^0/,"5");
  function summarize(game, entry) {
    const h=game.head, seat=entry.pov_seat;
    const people=h.players, results=h.finalResults||h.final_results;
    const bySeat=(a,i)=>a.find(p=>(p.seat??0)===i);
    const scores=[0,1,2,3].map(i=>{const x=bySeat(results,i);return x.partPoint1??x.part_point_1??x.part_point1;});
    if ((h.accountId??h.account_id)!==owner || people.length!==4 || results.length!==4 ||
        ![0,1,2,3].every(i=>bySeat(people,i)) ||
        (bySeat(people,seat).accountId??bySeat(people,seat).account_id)!==owner ||
        (h.config.meta.modeId??h.config.meta.mode_id)!==12 || (h.uuid||game.uuid)!==entry.ms_uuid ||
        (h.startTime??h.start_time)!==entry.start_time || scores.some(s=>!Number.isInteger(s)) ||
        scores.reduce((a,b)=>a+b,0)!==100000 || scores[seat]!==entry.score) throw Error("账号、牌谱或房间不符");
    const c=blank();
    c.games=1;
    c.rank=1+scores.filter((s,i)=>s>scores[seat] || (s===scores[seat] && i<seat)).length;
    c[["top","second","third","fourth"][c.rank-1]]=1;
    c.fly=Number(scores[seat]<0);
    let ri,open,first,chased,declared,last,discards,doras,visible,pending=false;
    const see=(t,n=1)=>{const k=norm(t);visible[k]=(visible[k]||0)+n;};
    for(const a of game.actions) {
      const d=a.data, k=a.type, who=d.seat??0, me=who===seat;
      if(k==="RecordNewRound"){
        if(pending)throw Error("上一局未结束");
        pending=true;c.n++;ri=open=chased=declared=false;first=true;last=null;discards=0;
        visible={};doras=d.doras?.length?d.doras:[d.dora];
        d["tiles"+seat].forEach(t=>see(t));doras.forEach(t=>see(t));continue;
      }
      if(!pending) continue;
      if(d.doras?.length>doras.length){ d.doras.slice(doras.length).forEach(t=>see(t)); doras=d.doras; }
      // Own draws are already known. A called discard was counted in the river.
      if(k==="RecordDealTile" && me)see(d.tile);
      if(k==="RecordChiPengGang"){
        if(me)open=true;
        else d.tiles.forEach((t,i)=>{if(d.froms[i]===who)see(t);});
      }
      if(k==="RecordAnGangAddGang"){last=who;if(!me)see(d.tiles,d.type===2?1:4);}
      if(k==="RecordDiscardTile"){
        last=who;discards++;
        if(!me)see(d.tile);
        if(d.isLiqi||d.is_liqi||d.isWliqi||d.is_wliqi){
          if(me){
            ri=true;c.ri++;if(first)c.first++;
            c.rt+=(discards+3)/4;
            const waits=[...new Set((d.tingpais||[]).map(w=>norm(w.tile)))];
            if(!waits.length)throw Error("缺少立直听牌张");
            if(waits.length>1)c.multi++;
            if(waits.reduce((n,t)=>n+4-(visible[t]||0),0)>=6)c.good++;
          }else if(ri&&!chased){c.chased++;chased=true;}
          first=false;
        }
      }
      if(k==="RecordHule"||k==="RecordNoTile"||k==="RecordLiuJu"){
        pending=false;
        if(open)c.open++;
        if(k==="RecordNoTile"){
          c.draw++;if(d.players[seat].tingpai)c.tenpai++;
          if(open)c.od++;if(ri)c.rd++;
        }else if(k==="RecordHule"){
          const delta=(d.deltaScores??d.delta_scores)[seat];
          if(!d.hules?.length || !Number.isFinite(delta))throw Error("结算不完整");
          const win=d.hules.find(x=>(x.seat??0)===seat);
          if(win){
            c.win++;if(win.zimo)c.tsumo++;c[ri?"rw":open?"ow":"dama"]++;
            c.wt+=discards/4+1;c.points+=delta-(ri?1000:0);
            if(ri)c.rin+=delta-1000;
          }else if(last===seat && d.hules.some(x=>!x.zimo)){
            c.lost++;c.cost-=delta;
            if(open)c.ol++;
            if(ri){c.rl++;if(!declared)c.rlLate++;c.rout+=-delta+(declared?0:1000);}
          }
        }
      }
      declared=me && k==="RecordDiscardTile" && !!(d.isLiqi||d.is_liqi||d.isWliqi||d.is_wliqi);
    }
    c.net=c.points-c.cost;c.chase=c.ri-c.first;c.closed=c.n-c.open-c.ri;c.cl=c.lost-c.ol-c.rl;
    if(pending||c.n!==game.rounds.length||!valid(c))throw Error("不完整的小局记录");
    return c;
  }

  function eligible(e){
    return e?.personal_match!==false && (!e?.section||e.section==="majsoul") && e?.source==="majsoul" && e.category==="majsoul" && e.ruleset==="mjsoul" &&
      e.account_key===account && e.room_id===12 && e.game_mode==="4p-red-half" &&
      !e.converted && e.seat_detected===true && Number.isInteger(e.pov_seat) &&
      e.pov_seat>=0 && e.pov_seat<=3 && Number.isSafeInteger(e.start_time) &&
      e.start_time>=1483228800 && e.start_time<4102444800 && !!e.ms_uuid && !!e.id;
  }

  function timeline(entries,catalogs=[]){
    const all=new Map();
    for(const cat of catalogs){
      if(cat.account_key!==account || cat.room_id!==12 || cat.game_mode!=="4p-red-half")continue;
      for(const rec of cat.records||[]) if(typeof rec.uuid==="string" && rec.uuid && Number.isSafeInteger(rec.start_time) &&
        rec.start_time>=1483228800 && rec.start_time<4102444800){
        all.set(rec.uuid,{uuid:rec.uuid,t:rec.start_time,seat:rec.seat,score:rec.scores?.[rec.seat]});
      }
    }
    for(const e of entries){
      if(!eligible(e))continue;
      const slot=all.get(e.ms_uuid)||{uuid:e.ms_uuid,t:e.start_time,seat:e.pov_seat};
      if(slot.t!==e.start_time || slot.seat!==e.pov_seat ||
         (Number.isFinite(slot.score) && slot.score!==e.score))continue;
      if(!slot.entry || slot.entry.created_at<e.created_at)slot.entry=e;
      all.set(slot.uuid,slot);
    }
    return [...all.values()].sort((a,b)=>a.t-b.t||a.uuid.localeCompare(b.uuid));
  }

  // Never key a cached count by a nickname or timestamp alone. A replacement
  // archive changes the file identity even when the match UUID is retained.
  async function key(e) {
    const bytes=new TextEncoder().encode(JSON.stringify([revision,e.source,e.ruleset,e.seat_detected,e.id,e.ms_uuid,e.pov_seat,
      e.account_key,e.start_time,e.score,e.filename,e.created_at]));
    const hash=await crypto.subtle.digest("SHA-256",bytes);
    return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,"0")).join("");
  }

  function total(rows){
    const counters=blank();
    for(const row of rows)if(row.c)for(const field of fields)counters[field]+=row.c[field];
    return counters;
  }
  function value(c,m){
    if(!c || !(c[m.den]>0))return null;
    return c[m.num]/c[m.den];
  }
  // Use windows of matches, not equally weighted per-match percentages.
  // A missing game breaks the line. A zero opportunity count is undefined.
  function moving(rows, m, width){
    if(!Number.isInteger(width)||width<1)throw Error("移动窗口必须为正整数");
    let num=0,den=0,used=0;
    const adjust=(c,sign)=>{if(c){num+=sign*c[m.num];den+=sign*c[m.den];used+=sign;}};
    return rows.map((row,i)=>{
      adjust(row.c,1);
      if(i>=width)adjust(rows[i-width].c,-1);
      return {row,raw:value(row.c,m),num,den,used,avg:used===width && den>0?num/den:null};
    });
  }
  function aggregate(rows,m,width,offset=0){
    const end=Math.max(0,rows.length-offset);
    const c=total(rows.slice(Math.max(0,end-width),end));
    return {c,avg:c.games===width?value(c,m):null,den:c[m.den],num:c[m.num]};
  }
  return {get owner(){return owner;},get account(){return account;},configure,revision,metrics,groups,fields,eligible,valid,summarize,timeline,key,total,value,moving,aggregate};
})();
if(typeof module!=="undefined" && module.exports)module.exports=TrendStats;
