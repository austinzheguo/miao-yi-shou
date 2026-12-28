// Post-answer shape study. Send only visible tiles, even in full-hand replay mode.
const ShapeReview = (() => {
  const cache = new WeakMap();
  const isTile = p => typeof p === "string" && /^(?:[1-9][mps]|5[mps]r|[ESWNPFC])$/.test(p);
  const tileList = a => Array.isArray(a) && a.every(isTile);
  const seats = a => Array.isArray(a) && a.length === 4 && a.every(Array.isArray);
  const name = p => isTile(p) ? decisionReview.tileName(p) : "";
  const sum = tiles => tiles.reduce((n,t) => n + Number(t.rem), 0);
  const sameKind = v => deakaPai(v.rows[0].pai) === deakaPai(v.rows[1].pai);

  function payload(v) {
    if (v?.rows?.length !== 2) return null;
    const {human_hand:hand, discards, melds, dora_markers} = v.board;
    const [first, second] = v.rows.map(r => r.pai);
    if (!tileList(hand) || !hand.includes(first) || !hand.includes(second) || first === second ||
        !tileList(dora_markers) || !dora_markers.length || !seats(discards) || !seats(melds) ||
        hand.length + 3 * melds[0].length !== 14 ||
        discards.some(ds => ds.some(d => !isTile(d?.pai))) ||
        melds.some(ms => ms.some(m => !tileList(m?.tiles)))) return null;
    return {
      hand, first, second, dora_markers,
      rivers:discards.map(ds => ds.map(d => ({pai:d.pai, called:d.called === true}))),
      melds:melds.map(ms => ms.map(m => m.tiles)),
    };
  }

  function panel(v) {
    if (!payload(v)) return "";
    const next = v.rows.every(r => r.opt.shanten === 1) && !sameKind(v) && v.board.live_left !== 0;
    const hint = next ? "独有进张与同摸听牌" : "独有与共同进张";
    return `<details class="dr-shape">
      <summary><b>牌效对照</b> · ${hint}</summary>
      <div class="sr-content"></div>
    </details>`;
  }

  function chips(tiles, active) {
    if (!tiles.length) return "";
    return '<div class="sr-tiles">' + tiles.map(({pai,rem}) => {
      if (!isTile(pai)) return "";
      const tile = tileHtmlForBoard(pai, [], "xs") + "×" + Number(rem);
      return active
        ? `<button type="button" class="sr-draw" data-draw="${pai}" aria-label="摸${name(pai)}，未见 ${Number(rem)} 枚" aria-pressed="${active === pai}">${tile}</button>`
        : `<span class="${rem ? "" : "sr-dead"}">${tile}</span>`;
    }).join("") + '</div>';
  }

  function warning(line) {
    if (!line.furiten) return "";
    const src = {river:"牌河有",now:"本手切",next:"下手切"};
    const reasons = line.tiles.filter(t => Object.hasOwn(src,t.source))
      .map(t => src[t.source] + name(t.pai));
    return `<div class="sr-warning">${reasons.join("、")}，触发舍牌振听，整组待牌都不能荣和。</div>`;
  }

  function sideRow(side, i) {
    const dead = side.tiles?.filter(t => t.rem === 0) || [];
    const status = side.shanten ? Number(side.shanten) + " 向听" : (side.unseen ? "牌形听牌" : "空听");
    return `<div class="sr-row sr-side-${i}">
      <div class="sr-line"><b>切${name(side.cut)}</b>${status} · ${Number(side.unseen)} 枚
        <span>独有 ${sum(side.only)} 枚</span></div>
      ${chips(side.only)}
      ${dead.length ? '<div class="sr-dead">已见尽的待牌</div>' + chips(dead) : ""}
      ${warning(side)}
    </div>`;
  }

  function branch(line, cut) {
    const label = line.cuts.map(name).join(" / ");
    const left = line.unseen ? `余 ${Number(line.unseen)} 枚` : "空听 · 余 0 枚";
    return `<div class="sr-line"><b>${cut ? "切" + name(cut) + " → " : ""}再切${label}</b>
      <span class="${line.furiten || !line.unseen ? "sr-warning" : ""}">${left}</span></div>
      ${chips(line.tiles)}${warning(line)}`;
  }

  // Start with a shared draw exposing the widest contrast, without reordering
  // the tile picker or treating wait counts as a new value model.
  function spread(draw) {
    const widths = draw.choices.map(lines => lines[0]?.clean ?? 0);
    return Math.abs(widths[0] - widths[1]);
  }

  function forecast(data, draw) {
    const widths = draw.choices.map(lines => lines[0] ? Number(lines[0].clean) : "—");
    return `<div class="sr-line"><b>同摸${name(draw.pai)}</b>
      <span>排除舍牌振听后，最多余 ${widths.join(" 对 ")} 枚</span></div>` +
      draw.choices.map((lines,i) => {
        const cut = data.sides[i].cut;
        if (!lines.length) return `<div class="sr-row">切${name(cut)}后没有可列的听牌切法。</div>`;
        const more = lines.length > 1
          ? `<details><summary>另有 ${lines.length-1} 种切法</summary>${lines.slice(1).map(line => branch(line)).join("")}</details>`
          : "";
        return `<div class="sr-row sr-side-${i}">${branch(lines[0],cut)}${more}</div>`;
      }).join("");
  }

  function comparison(data, v) {
    const {sides,shared,draws} = data;
    const both = n => sides.every(s => s.shanten === n);
    const showNext = draws.length && v.board.live_left !== 0 && !sameKind(v);
    const active = showNext ? draws.reduce((a,b) => spread(b) > spread(a) ? b : a) : null;
    let note = "";
    if (sameKind(v)) note = "只差赤五的去留，两边进张和待牌相同。";
    else if (v.board.live_left === 0) note = "牌山已空，以下仅对照牌形。";
    else if (sides[0].shanten !== sides[1].shanten) note = "向听数不同，进张枚数不能直接比较。";
    else if (both(1) && !shared.length) note = "没有共同的未见进张，无法对照同摸听牌。";
    else if (active && v.board.live_left < 4) note = "牌山不足一巡，未必还能自摸。以下仅演示牌形变化。";
    const caveat = v.board.melds[0].some(m => m.type !== "ankan")
      ? "已副露，需另查役和临时振听。" : "未检查役和临时振听。";
    return `${note ? '<div class="sr-note">'+note+'</div>' : ""}
      ${sides.map(sideRow).join("")}
      <div class="sr-line"><b>共同${both(0) ? "待牌" : "进张"} ${sum(shared)} 枚</b>
        ${active ? '<span>选一张看同摸后的待牌</span>' : ""}</div>
      ${chips(shared,active?.pai)}
      ${active ? `<div class="sr-result" aria-live="polite">${forecast(data,active)}</div>
        <small>假设下次摸入所选牌，其他可见牌不变。先排除舍牌振听，列出余枚最多的切法。若都为零，再看总余枚。</small>` : ""}
      <small>按牌形统计未见枚数，同色赤五与普通五合计。未见牌也可能在他家手中。${caveat}牌效不等于 Miai C 评价。</small>`;
  }

  function mount(host,v,reopen) {
    const root = host.querySelector(".dr-shape");
    if (!root) return;
    const body = root.querySelector(".sr-content");
    const key = JSON.stringify(payload(v));
    if (!cache.has(v.board)) cache.set(v.board,new Map());
    const saved = cache.get(v.board);
    let data = null, pending = null;
    async function load() {
      if (pending || data || !root.open || !root.isConnected) return;
      body.innerHTML = '<small role="status">正在计算可见牌…</small>';
      const controller = pending = new AbortController();
      const timer = setTimeout(() => controller.abort(), 10000);
      try {
        let result = saved.get(key);
        if (!result) {
          const response = await fetch("/api/shape_review", {
            method:"POST", headers:{"Content-Type":"application/json"}, body:key, signal:controller.signal,
          });
          if (!response.ok) throw new Error("shape review unavailable");
          result = await response.json();
        }
        if (pending !== controller || !root.open || !root.isConnected) return;
        body.innerHTML = comparison(result,v);
        saved.set(key,result);
        data = result;
      } catch {
        if (pending !== controller || !root.open || !root.isConnected) return;
        body.innerHTML = '<small role="status">暂时无法核对牌面。<button type="button" class="sr-retry">重试</button></small>';
      } finally {
        clearTimeout(timer);
        if (pending === controller) pending = null;
      }
    }
    root.addEventListener("toggle", () => {
      if (root.open) load();
      else { pending?.abort(); pending = null; }
    });
    root.addEventListener("click", e => {
      if (e.target.closest(".sr-retry")) return load();
      const button = e.target.closest(".sr-draw");
      const draw = button && data?.draws.find(d => d.pai === button.dataset.draw);
      if (!draw) return;
      for (const b of body.querySelectorAll(".sr-draw")) b.setAttribute("aria-pressed", String(b === button));
      body.querySelector(".sr-result").innerHTML = forecast(data,draw);
    });
    if (reopen) root.open = true;
  }

  return {panel,mount,payload,comparison,forecast};
})();
