// All live actions and simulations share the same policy.
const ModelUI=(()=>{
  const el=id=>document.getElementById(id);
  const label=()=>"Miai C";
  const target=()=>Precision.target;
  el("engineHelpBtn").onclick=function(){
    const help=el("engineHelp");
    help.hidden=!help.hidden;
    this.setAttribute("aria-expanded",String(!help.hidden));
  };
  function play(state){
    const note=state?.models?.notice||state?.opponent_notice||"";
    el("rolloutNotice").hidden=!note;
    el("rolloutNotice").textContent=note;
    el("botModelNotice").textContent=note;
  }
  return {play,opponent:label,rollout:()=>"miai",label,target};
})();
