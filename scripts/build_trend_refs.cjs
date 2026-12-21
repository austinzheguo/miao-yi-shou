// node scripts/build_trend_refs.cjs <global_statistics_year response for mode 16> <YYYY-MM-DD>
const fs=require("node:fs"),path=require("node:path");
const {metrics}=require("../static/js/trend_stats.js");
function combine(groups) {
  const result={players:0,games:0,hands:0,values:{}}, nums={},dens={};
  if(!groups.length)throw Error("缺少王座南魂天统计");
  for(const {num_players:players,basic:b,extended:e} of groups){
    if(![players,b.count,e.count].every(n=>Number.isSafeInteger(n)&&n>0))throw Error("基准样本无效");
    result.players+=players;result.games+=b.count;result.hands+=e.count;
    const freq=key=>Math.round(e.count*e[key]);
    const den={games:b.count,n:e.count,win:freq("和牌率"),lost:freq("放铳率"),ri:freq("立直率"),
      open:freq("副露率"),draw:freq("流局率"),rw:e.立直和了};
    den.closed=den.n-den.open-den.ri;
    den.rl=Math.round(den.ri*e.立直后放铳率);
    for(const m of metrics){
      const weight=den[m.den];
      const val=m.id==="closed"?(den.lost-den.rl-Math.round(den.open*e.副露后放铳率))/den.closed:
        m.source.split(".").reduce((obj,k)=>obj[k],m.den==="games"?b:e);
      if(!Number.isFinite(val)||!Number.isSafeInteger(weight)||weight<=0||
          (m.unit==="%"&&(val<0||val>1))) throw Error("基准字段无效 "+m.label);
      nums[m.id]=(nums[m.id]||0)+val*weight;
      dens[m.id]=(dens[m.id]||0)+weight;
    }
  }
  for(const m of metrics)result.values[m.id]=nums[m.id]/dens[m.id];
  return result;
}
if(require.main===module){
  const [file,date]=process.argv.slice(2);
  if(!/^\d{4}-\d{2}-\d{2}$/.test(date))throw Error("需要数据获取日期");
  const rows=Object.entries(JSON.parse(fs.readFileSync(file,"utf8"))["16"]);
  const pool=min=>combine(rows.filter(([k])=>/^107\d{2}$/.test(k)&&Number(k)>=min).map(([,g])=>g));
  const result={date,source:"https://5-data.amae-koromo.com/api/v2/pl4/global_statistics_year?mode=16",
    all:pool(10701),elite:pool(10710)};
  const dest=path.resolve(__dirname,"../static/data/trend_refs.json");
  fs.mkdirSync(path.dirname(dest),{recursive:true});
  fs.writeFileSync(dest,JSON.stringify(result,null,2)+"\n");
  console.log(result.all.players,result.all.games,result.all.hands,result.elite.players,result.elite.games);
}
module.exports={combine};
