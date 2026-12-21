// Render only after a user choice. Study labels come from public facts and
// conditional Miai C comparisons, never from rollout results or future draws.
const MoveDiagnosis = (() => {
  const prompts = {
    riichi_decision:"先各选出立直和不立直时最想切的牌，再比较两种打法。",
    riichi_discard:"先保持立直或不立直的选择，再检查向听、待牌与振听。",
    riichi_both:"先选两边各自最好的切牌，再判断是否立直。",
    call_decision:"先想鸣后打哪张、靠什么役和牌，再与跳过比较。",
    call_method:"对照吃碰方式与用牌，比较鸣后留下的牌形。",
    call_both:"先找出最合适的鸣法，再考虑是否值得鸣。",
    win:"先试算现在和牌的顺位，再考虑继续打的风险。",
    kan:"先核对开杠后的牌形与对手威胁，再比较不开杠的打法。",
    special:"对照继续打与九种九牌，检查亲家、点差和当前手牌。",
    pressure_safe:"先找出立直家的现物，再判断为了留住进张值得承担多少风险。",
    pressure_push:"面对立直，结合向听数、未见进张和手上安全牌判断是否继续进攻。",
    pressure_tenpai:"比较保听和退听的代价，核对待牌、役与可用现物。",
    pressure_multi:"逐家核对现物与副露威胁，一家的现物对其他家仍可能有风险。",
    pressure_open:"对照公开副露、宝牌和牌河，留意对手可能的役与打点。",
    discard_shanten:"比较向听数变化与保留下来的进张、役和打点。",
    discard_wait:"对照两种待牌的未见枚数、振听和役。",
    discard_ukeire:"向听数相同时，再比较有效牌种类、未见张数和后续改良。",
    discard_red:"两张五的牌形作用相同，核对赤宝牌去留。",
    discard_shape:"比较留下的复合形、孤张与后续改良。"
  };
  const escape = value => String(value ?? "").replace(/[&<>"']/g,
    c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const move = action => escape(typeof decisionReview !== "undefined"
    ? decisionReview.moveName(action) : action.label);
  const gap = n => {
    if (typeof decisionReview !== "undefined") return escape(decisionReview.gapText(n));
    if (n === 0) return "0";
    return n < .001 ? "&lt;0.001" : n.toFixed(3);
  };
  const calls = new Set(["chi","pon","daiminkan"]);
  const branch = o => calls.has(o.mjai_type) ? "call" : o.mjai_type;
  const families = {call:"鸣牌",none:"跳过",reach:"立直",dahai:"不立直"};
  const opposite = {call:"none",none:"call",reach:"dahai",dahai:"reach"};

  function read(pz, action, pool) {
    const d = pz.diagnoses?.[action.action_idx];
    if (typeof d?.code!=="string" || (d.code!=="near" && !Object.hasOwn(prompts,d.code))) return null;
    const best = pool.find(o=>o.action_idx===d.best_idx);
    if (!best || best.q !== pool[0].q || d.gap !== best.q-action.q ||
        !Number.isFinite(d.gap) || typeof d.label!=="string" ||
        (d.fact!=null && typeof d.fact!=="string")) return null;
    if (typeof verdictFromQLoss==="function" && verdictFromQLoss(d.gap)!==d.grade) return null;
    if (d.branch !== undefined) {
      if (!Object.hasOwn(families,d.branch) || branch(action)!==d.branch) return null;
      const pivot = pool.find(o=>branch(o)===d.branch);
      if (pivot.action_idx!==d.branch_best || d.branch_gap!==best.q-pivot.q ||
          d.choice_gap!==pivot.q-action.q) return null;
      return {...d,pivot};
    }
    return {...d,pivot:null};
  }

  function inspect(d, action, pool) {
    if (d.code === "near") {
      const alt = pool.find(o=>branch(o)===opposite[branch(action)]);
      if (!alt) return d.gap ? "与首选接近，同样算妙手。" : "本次选择达到首选评价。";
      return families[branch(alt)]+"时评价最高的是"+move(alt)+"，与全局首选差 "+gap(pool[0].q-alt.q)+"。";
    }
    if (!d.pivot) return escape(d.fact)+prompts[d.code];
    const call = d.branch==="call" || d.branch==="none";
    const family = families[d.branch];
    const split = '<div class="pd-parts"><span>'+(call?"鸣或过":"立直与否")+
      ' <b>'+gap(d.branch_gap)+'</b></span><span>'+(call?"鸣牌方式":"切牌选择")+
      ' <b>'+gap(d.choice_gap)+'</b></span></div>';
    const note = d.branch==="none" ? "跳过只有一个选项，全部差距来自是否鸣牌。" :
      "若仍选择"+family+"，该组首选为"+move(d.pivot)+"。";
    return split+'<p>'+note+prompts[d.code]+'</p>'+
      '<small>按所选方向的最佳动作拆分，同一手只计分一次。</small>';
  }

  function render(pz, chosen) {
    if (!chosen || !pz || pz._legacyScores || !Number.isSafeInteger(chosen.action_idx)) return "";
    if (pz.comparison_partial || !Array.isArray(pz.all_legal) || pz.all_legal.length<2) {
      return '<section class="pd-card pd-missing">本题缺少完整候选，无法拆分评价差。</section>';
    }
    const pool = [...pz.all_legal];
    if (pool.some(o=>!o || !Number.isFinite(o.q) || !Number.isSafeInteger(o.action_idx) ||
        typeof o.mjai_type!=="string" || (o.pai!=null && typeof o.pai!=="string") ||
        (o.consumed!=null && (!Array.isArray(o.consumed) || o.consumed.some(p=>typeof p!=="string")))) ||
        new Set(pool.map(o=>o.action_idx)).size!==pool.length) return "";
    pool.sort((a,b)=>b.q-a.q);
    const answer = pool.find(o=>o.action_idx===chosen.action_idx);
    if (!answer) return "";
    const current = read(pz,answer,pool);
    if (!current) return "";
    const actual = pool.find(o=>o.is_actual);
    const prior = actual && actual!==answer && read(pz,actual,pool);
    const corrected = current.code==="near" && prior && prior.code!=="near";
    const focus = corrected ? prior : current;
    const who = corrected ? "原局" : actual===answer ? "原局与本次" : "本次";
    const title = '<header><span>'+who+'</span><b>'+escape(focus.label)+'</b>'+
      '<span>评价差 '+gap(focus.gap)+'</span></header>';
    let other = "";
    if (corrected) {
      other = '<p class="pd-pass">本次'+move(answer)+'达到妙手，评价差 '+gap(current.gap)+'。</p>';
    } else if (prior) {
      other = '<details><summary>原局 · '+escape(prior.label)+' · 评价差 '+gap(prior.gap)+'</summary>'+
        inspect(prior,actual,pool)+'</details>';
    }
    return '<section class="pd-card" aria-label="本手诊断">'+title+
      '<div>'+inspect(focus,corrected?actual:answer,pool)+'</div>'+other+'</section>';
  }
  return {render};
})();
if (typeof module !== "undefined" && module.exports) module.exports=MoveDiagnosis;
