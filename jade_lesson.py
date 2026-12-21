"""Explain the actual board and the learner's action, after the whole pack is locked."""
from collections import Counter
import riichienv

from august_course import _meld_clues, public_facts
from datetime import datetime, timezone, timedelta
from board_utils import seats_by_rank
from intent_analyzer import YAKU_CN
from mahjong_engine import TILE_CN as CN, TILE_NAMES_37, mjai_to_deaka as norm, Q_BAD_MIN, Q_BEST_MAX

WHO = ("自己", "下家", "对家", "上家")


def _ids(faces):
    # HandEvaluator expects a 136-ID. A plain five must never occupy the red slot.
    used, ids = Counter(), []
    for t in faces:
        k = TILE_NAMES_37.index(norm(t))
        ids.append(4*k + used[t] + int(t in ("5m", "5p", "5s")))
        used[t] += 1
    return ids


def _visible(b):
    return Counter(b["human_hand"] + b["dora_markers"] +
                   [t for group in b["melds"] for meld in group for t in meld["tiles"]] +
                   [d["pai"] for group in b["discards"] for d in group if not d["called"]])


def ron_table(b, move):
    """Ordinary ron only. Include live red and ordinary waits separately."""
    if b["melds"][0] or move.get("shanten") != 0:
        return []
    hand = list(b["human_hand"])
    hand.remove(move["pai"])
    vis = _visible(b)
    table = []
    for face in move["effective_tiles"]:
        t = face["pai"]
        if face["rem"] <= 0:
            continue
        kinds = [(t, face["rem"])]
        if t in ("5m", "5p", "5s"):
            kinds = [(t, 3-vis[t]), (t+"r", 1-vis[t+"r"])]
        for tile, left in kinds:
            if left <= 0:
                continue
            *ids, win = _ids([*hand, tile])
            evaluator = riichienv.HandEvaluator(ids, [])
            pair = {}
            for declare in (False, True):
                cond = riichienv.Conditions(tsumo=False, riichi=declare,
                    player_wind="东南西北".index(b["seat_winds"][0]),
                    round_wind="东南西北".index(b["round_label"][0]))
                res = evaluator.calc(win, dora_indicators=_ids(b["dora_markers"]),
                                     conditions=cond, ura_indicators=[])
                if not declare:
                    pair["yaku"] = [YAKU_CN[y] for y in res.yaku if y in YAKU_CN] if res.is_win else []
                pair["reach" if declare else "dama"] = int(res.ron_agari) if res.is_win else 0
            table.append(dict(tile=tile, left=left, **pair))
    return table


def _name(o):
    if o["mjai_type"] not in ("reach","dahai"):
        return o["label"]
    return ("立直切" if o["mjai_type"] == "reach" else "切") + CN[o["pai"]]


def _progress(m):
    return ("听牌" if m["shanten"] == 0 else f'{m["shanten"]} 向听') + f'，未见 {m["ukeire"]} 枚'


def _contrast(b, best, other):
    if other["pai"] == best["pai"]:
        return "切牌完全相同，先过这一张的风险也相同。差别在立直带来的役和打点，以及缴棒、锁手后不能随意改切的代价。"
    low, high = best["shanten"], other["shanten"]
    if low > high:
        a = "保留听牌" if high == 0 else "保住当前速度"
        return (f'{_name(other)}能{a}。{_name(best)}退到 {low} 向听，'
                f'此时 {best["ukeire"]} 枚只能让牌形前进一步。两个阶段的枚数不能直接相减。')
    if low < high:
        return (f'{_name(other)}后要多走 {high-low} 步才到同一阶段。先比较到听牌的距离，'
                '再看各自能接住的牌。退向听换来的进张数可能看起来更大。')
    diff = best["ukeire"] - other["ukeire"]
    def unique(t, o):
        seen = {x["pai"] for x in o["effective_tiles"] if x["rem"]}
        return "、".join(CN[x["pai"]]+str(x["rem"])+"枚" for x in t["effective_tiles"]
                        if x["pai"] not in seen and x["rem"])
    a, z = unique(best, other), unique(other, best)
    desc = f'两边都{"听牌" if not low else f"是 {low} 向听"}。'
    if diff:
        desc += f'首选净{"多" if diff>0 else "少"} {abs(diff)} 枚未见{"待牌" if not low else "进张"}。'
    else:
        desc += "未见总数相同。"
    if a:
        desc += f'首选独有{a}。'
    if z:
        desc += f'{_name(other)}独有{z}。'
    if not a and not z:
        desc += "连可进牌种也相同，再查出牌风险、后续变化与打点。"
    return desc


def _rivals(board, tag):
    if tag == "threat":
        return [i for i in range(1, 4) if sum(m["type"] in ("pon","chi","daiminkan","kakan")
                                                  for m in board["melds"][i]) >= 2]
    return [i for i in range(1,4) if board["riichi_declared"][i]]


def _safe(b, t, rivals, m):
    if t == "threat":
        return [s for s in rivals if any(norm(d["pai"]) == norm(m["pai"]) for d in b["discards"][s])]
    return [s for s in rivals if s in m.get("genbutsu_vs", [])]


def _safety(pz, key, best, other):
    b, all_moves = pz["board"], pz["all_legal"]
    rivals = _rivals(b, key)
    def clear(o):
        return _safe(b, key, rivals, o) == rivals
    if not rivals:
        return [], ""
    moves = [o for o in all_moves if o["mjai_type"] == "dahai"]
    covered = [o for o in moves if clear(o)]
    by_seat = []
    for i in rivals:
        faces = list(dict.fromkeys(CN[o["pai"]] for o in moves if i in _safe(b,key,rivals,o)))
        last = b["discards"][i][-1:] or []
        role = WHO[i] + ("庄家" if i==b["oya"] else "")
        line = role + ("已立直" if key!="threat" else "已多副露")
        if clue := _meld_clues(b, i):
            line += "，"+clue
        if last:
            line += "，最近打过" + CN[last[0]["pai"]]
        by_seat.append(line + "。手中可切的现物" + ("有"+"、".join(faces) if faces else "暂时没有")+"。")
    if not covered:
        short = "手里没有能兼顾全部目标的现物。先分清谁是庄家、谁亮了打点，再衡量牌形能否支持进攻。"
    elif clear(best):
        left = sum(norm(t) in {norm(o["pai"]) for o in covered} for t in b["human_hand"])-1
        short = f'首选能防住上述目标，切完还剩 {left} 枚对这些目标的现物。'
        if not clear(other):
            miss = "、".join(WHO[i] for i in rivals if i not in _safe(b, key, rivals, other))
            short += f'{_name(other)}对{miss}没有这份保证。'
        else:
            short += "两张都能过这些对手，应该把选择重点放在切完剩下的牌形。"
    else:
        alt = covered[0]
        short = f'首选没有防全。若优先避开上述对手，可{_name(alt)}，{_progress(alt)}，距首选 {alt["q_diff"]:.2f}。'
        if alt["q_diff"] < Q_BAD_MIN:
            short += "这条路的分差也在明显分歧线之下。"
    if key == "threat":
        short += "只计这些对手自己打过的牌，不能证明他们已经听牌，也不能防鸣牌。"
    return by_seat, short


def _points(meta, b):
    scores, seat = meta["row"]["scores"], meta["ref"]["seat"]
    rank = seats_by_rank(scores).index(seat)+1
    paid = list(scores)
    paid[seat] -= 1000
    now = seats_by_rank(paid).index(seat)+1
    above = seats_by_rank(scores)[rank-2] if rank>1 else None
    below = seats_by_rank(scores)[rank] if rank<4 else None
    lines = []
    if above is not None:
        lines.append(f'距上一位 {scores[above]-scores[seat]:,} 点')
    if below is not None:
        lines.append(f'领先下一位 {scores[seat]-scores[below]:,} 点')
    return (f'现在第 {rank} 位，'+"，".join(lines)+f'。供托 {b["kyotaku"]} 根。'
            f'若立直成立，手中剩 {paid[seat]:,} 点，暂列第 {now} 位。')


def _branches(pz, best, other):
    moves = [o for o in pz["all_legal"] if o["mjai_type"] in ("dahai","reach")]
    options = [o for o in moves if o["pai"] == other["pai"] and o["mjai_type"]!=other["mjai_type"]]
    if not options:
        options = [o for o in moves if o["mjai_type"]!=best["mjai_type"]]
    lines = []
    if options:
        alt = options[0]
        if alt["pai"] == other["pai"]:
            lines.append(f'固定切{CN[other["pai"]]}，{_name(other)}差 {other["q_diff"]:.2f}，'
                         f'{_name(alt)}差 {alt["q_diff"]:.2f}。')
            if min(alt["q_diff"],other["q_diff"]) >= Q_BAD_MIN:
                lines.append("只改是否立直，两条线仍都偏离首选。先换一张切牌。")
        else:
            lines.append(f'换个立直决定，评价最高的另一条路是{_name(alt)}，差 {alt["q_diff"]:.2f}。'
                         '切牌也不同，分差不能全归因于立直。')
    return "".join(lines)


def _ron_rank(scores, seat, b, waits, furiten):
    """Compare exactly the same wait and payer. A winning declaration's stick comes back."""
    if furiten:
        return "这条线有舍牌振听，不能用下表的假设荣和点数追算顺位。先考虑自摸或改听。"
    eligible = [w for w in waits if w["dama"]>0]
    if not eligible:
        return "未见待牌中没有能靠默听普通荣和的牌。若要等改良，先估计还剩几次摸牌机会。"
    w = min(eligible, key=lambda v:v["dama"])
    def rank(payer, pts):
        after = list(scores)
        paid = pts + b["honba"]*300
        after[seat] += paid + b["kyotaku"]*1000
        after[payer] -= paid
        return seats_by_rank(after).index(seat)+1
    by_payer = {}
    for offset in (1,2,3):
        payer = (seat+offset)%4
        pair = (rank(payer,w["dama"]),rank(payer,w["reach"]))
        by_payer.setdefault(pair,[]).append(WHO[offset])
    changes = []
    for (dama,reach), payers in by_payer.items():
        target = "任一家" if len(payers)==3 else "、".join(payers)
        text = f"和{target}的牌，"
        if dama == reach:
            text += f"两种都排第 {dama} 位"
        else:
            text += f"默听第 {dama} 位，立直第 {reach} 位"
        changes.append(text)
    return f'用最低一档默听荣和试算，取{CN[w["tile"]]}，含本场和已有供托。'+"。".join(changes)+"。"


def _ron(pz, best, other):
    rows = []
    for m in [best, other, *pz["all_legal"]]:
        if m.get("shanten") != 0 or not m.get("pai") or any(r["cut"] == m["pai"] for r in rows):
            continue
        detail = ron_table(pz["board"], m)
        if detail:
            meta = pz["_jade"]
            furiten = bool(m.get("discard_furiten"))
            rank = _ron_rank(meta["row"]["scores"],meta["ref"]["seat"],pz["board"],detail,furiten)
            rows.append(dict(cut=m["pai"], furiten=furiten, waits=detail,placement=rank))
        if len(rows)==2:
            break
    return rows


def _compare_routes(pz, tag, best, other, played):
    """Exclude unreachable tiles and compare shapes only at equal shanten."""
    b = pz["board"]
    rivals = _rivals(b,tag)
    options = [o for o in pz["all_legal"] if o["mjai_type"]=="dahai"]
    def covers(m):
        return _safe(b, tag, rivals, m)
    complete = [o for o in options if covers(o)==rivals]
    order = lambda m: (m["shanten"],-m["ukeire"],m["q_diff"])
    fast = min(options, key=order)
    safe = min(complete, key=order) if complete else None
    suggestions = [best,other,played,fast]
    if complete:
        suggestions.extend([complete[0],safe])
    elif len(rivals)>1:
        for s in rivals:
            candidates = [o for o in options if s in covers(o)]
            if candidates:
                suggestions.append(candidates[0])
    rows = []
    shown = set()
    for m in [*suggestions,*options[:3]]:
        if m["action_idx"] in shown:
            continue
        shown.add(m["action_idx"])
        rows.append(dict(tile=m["pai"], covers=[WHO[i] for i in covers(m)],
                         sh=m["shanten"], left=m["ukeire"], gap=m["q_diff"]))
    if not complete:
        guide = "没有可切的共同现物。分别核对每家，不把筋或字牌当成确定保障。" if len(rivals)>1 else (
            "没有能确定防住目标的现物。先数已经可见的同种牌，再看手中还剩几次推进机会。")
    elif fast["shanten"] < safe["shanten"]:
        guide = (f'想保住{_name(fast)}的速度，就要承担风险。即使选牌形进度最好的现物'
                 f'「{_name(safe)}」，也要多 {safe["shanten"]-fast["shanten"]} 向听。')
    else:
        loss = fast["ukeire"] - safe["ukeire"]
        if loss:
            guide = (f'在最低向听数下，{_name(fast)}有 {fast["ukeire"]} 枚。'
                     f'若先防住目标，{_name(safe)}只需少 {loss} 枚，向听数不变。')
        else:
            guide = f'{_name(safe)}能防住目标，同时保留最低向听数和这个向听数下最多的未见张。'
    return dict(rows=rows,guide=guide)


def _tip(tag, best, other, ron, routes):
    if tag=="riichi":
        if best["shanten"]:
            return "先列一条不听牌的路线。比一比立即听牌要交出的危险牌、打点或好形，别只改是否立直。"
        if best.get("discard_furiten"):
            return "查完整组待牌，只要触发舍牌振听就不能靠立直恢复荣和。"
        if ron and not any(w["dama"] for w in ron[0]["waits"]):
            return "默听没有普通荣和役。除非能说清改良空间或锁手风险，否则要认真比较立即立直。"
        if best["pai"]!=other["pai"]:
            return "两条线切的牌不同。先比较听牌形、打点和待牌枚数，选好切牌后再决定是否立直。"
        return "先算默听能拿几位，再给多一番、缴棒与锁手分别定价。"
    if best["shanten"]>other["shanten"]:
        return "先决定能否接受退向听，再查下一巡还有几张安全牌。别用回听张数给拆听找理由。"
    if routes and len(routes["rows"])>1:
        target = "立直家" if tag=="guard" else "多副露的对手"
        return f"先找能防住{target}的牌，再对照未见张最多的切法。若决定推，要说出能换来的进张或打点。"
    return "先查现物，再比较能保住的牌形。"


def _focus(tag,best,other,ron,routes):
    if tag=="riichi":
        if best["shanten"]:
            return "这次要不要暂时拆听？"
        if best.get("discard_furiten"):
            return "振听时，锁手能换来什么？"
        if best["pai"]!=other["pai"]:
            return "先比较两种听法"
        if ron and not any(w["dama"] for w in ron[0]["waits"]):
            return "无役默听值得等吗？"
        return "加一番能多升几位？"
    if not routes or len(routes["rows"])<2:
        return "推进牌形还是留下退路？"
    first, second = routes["rows"][:2]
    if first["sh"]>second["sh"]:
        return "什么时候值得退向听？"
    if first["sh"]<second["sh"]:
        return "先保住推进速度"
    if first["covers"]!=second["covers"]:
        return "同样的向听数，能防住谁？"
    return "再看进张和下一巡的退路"


def _call_notes(pz, best, other):
    moves = pz["all_legal"]
    skip = next((m for m in moves if m["mjai_type"]=="none"),None)
    calls = [m for m in moves if m["mjai_type"] in ("chi","pon","daiminkan")]
    if not calls or not skip:
        return "这次能不能鸣？", ["先核对可以鸣的牌与牌形。"], "鸣后先检查能否成役，再比较速度。"
    call = calls[0]
    margin = abs(call["q"]-skip["q"])
    line = (f'先把最佳鸣法「{_name(call)}」和跳过单独比较，两者分差 {margin:.2f}。'
            + ("差距很小，再检查鸣完的役与防守余量。" if margin<Q_BEST_MAX else
               "跳过能保留门清与立直的选择。" if best==skip else "这次首选是鸣牌，再检查怎么鸣。"))
    notes = [line]
    if other in calls and call!=other:
        notes.append(f'即使已经决定鸣，「{_name(other)}」与最佳鸣法仍差 {call["q"]-other["q"]:.2f}。把两种用牌从手里拿掉，分别找下一切。')
    tile = call.get("pai")
    b = pz["board"]
    value = tile in ("P","F","C") or CN.get(tile) in (b["round_label"][0],b["seat_winds"][0])
    if call["mjai_type"] in ("pon","daiminkan") and tile in ("P","F","C","E","W","N","S"):
        notes.append(f'{CN[tile]}在这里是役牌，刻子或杠子可以提供役。' if value else
                     f'{CN[tile]}既非场风也非自风，鸣成刻子本身不提供役。')
    tip = "决定鸣之前先说出和牌役、鸣后的第一切和剩余安全牌。宝牌只能加番。"
    return "先决定鸣不鸣，再比较鸣法", notes, tip


def _place_note(b):
    ranks, scores = b["seat_ranks"], b["scores"]
    rival = ranks.index(7-ranks[0])
    diff = abs(scores[0]-scores[rival])
    return (f'与{WHO[rival]}相差 {diff:,} 点。直击时双方点差会按实际支付额改变两倍，'
            f'另有供托 {b["kyotaku"]*1000:,} 点归和牌者。先算两种荣和来源，再看流局听牌与同点顺位。')


def lesson(pz, chosen):
    meta = pz["_jade"]
    spec = meta["ref"]
    options = pz["all_legal"]
    best = options[0]
    moves = {o["action_idx"]:o for o in options}
    picked = moves[chosen]
    played = next(o for o in options if o.get("is_actual"))
    tag = spec["topic"]
    other = picked if picked != best else played if played!=best else options[1]
    b, seq = pz["board"], meta["seq"]
    title = {"guard":"门清对立直","riichi":"立直取舍","threat":"多副露压力","call":"第一声鸣牌",
             "open":"开门后押退","place":"南三南四顺位"}[tag]
    normal = all(o["mjai_type"] in ("reach","dahai") for o in (best,other,played))
    safety = tag
    if tag in ("open","place") and not _rivals(b,tag):
        safety = "threat"
    points = _points(meta,b) if tag=="riichi" else _place_note(b) if tag=="place" else ""
    fronts, trade = _safety(pz,safety,best,other) if normal else ([], "")
    branch = _branches(pz,best,other) if normal and tag=="riichi" else ""
    case = spec.get("case",{})
    body = case.get("body",[])
    index = spec["index"]
    ron = _ron(pz,best,other) if normal and tag=="riichi" else []
    routes = _compare_routes(pz,safety,best,other,played) if normal and tag!="riichi" and _rivals(b,safety) else None
    heading = case.get("heading") or spec.get("title")
    tip = case.get("tip") or spec.get("tip")
    if tag=="call":
        heading, notes, tip = _call_notes(pz,best,other)
        body = [public_facts(pz,tag),*notes]
    elif not normal:
        heading,tip = "特殊动作与普通切牌怎样选？","比较杠前后的听牌、剩余安全牌和新宝牌风险。"
        body = [public_facts(pz,tag),"杠含有岭上摸牌，不能把杠前与普通切牌后的进张直接比较。"]
    elif tag=="place":
        heading,tip = "谁付点才会改变顺位？","先看第三、四位之间的点差，再判断多留一条进攻路线值不值得。"
        body = [public_facts(pz,tag),points,*fronts,trade]
    elif tag=="open":
        heading,tip = "鸣牌后还值得推几巡？","按已确定的役估算最低打点。若再摸一张危险牌，手里还能留下几张现物？"
        body = [public_facts(pz,tag),*fronts,trade]
    tip = tip or _tip(safety, best, other, ron, routes)
    if not body:
        body = [s for s in [spec.get("note"),points,*fronts,trade,branch] if s]
    if best==picked:
        feedback = "这次保留了实战的好判断。" if best==played else "这次找到了模型首选。"
    elif picked["q_diff"] < Q_BEST_MAX:
        feedback = "这次与首选很接近，保留这条可行路线。"
    else:
        feedback = "这次沿用了原局的选择。" if picked==played else "先看这次所选和首选差在哪一步。"
    if other==played:
        ref = "实战"
    elif other==picked:
        ref = "你选的"
    else:
        ref = "次选"
    feedback += f'对照{ref}「{_name(other)}」和首选「{_name(best)}」。'
    if normal:
        feedback += _contrast(b,best,other)
    if len(seq)>1:
        last = seq[-2]
        timeline = (f'本局第 {len(seq)} 次遇到这类判断。第 {last["turn"]} 巡，'
                    f'实战{last["actual_label"].split(" (")[0]}，{last.get("primary","历史")} 首选{last["best_label"].split(" (")[0]}，'
                    f'训练差 {last["q_loss"]:.2f}。')
        if tag!="riichi" and normal and b.get("has_drawn_gap"):
            prior = [t for t in meta["trace"] if t["seat"]==0]
            if prior:
                timeline += "这巡再检查新摸的"+CN[b["human_hand"][-1]]+"是否适合直接打出。"
    else:
        timeline = "这是这一小局第一次出现该类选择。"
    delta=meta["delta"]
    actual_result = ("本局你和牌" if meta["won"] else "本局你放铳" if meta["dealt"] else "本局你没有和牌或放铳")
    end = case.get("result") or actual_result+f'，整局收支 {delta:+,} 点。不能把整局结果归到这一巡。'
    prev = meta["last"]
    previous = None
    if prev and prev["chosen"] in moves:
        previous = dict(primary=prev.get("primary","历史"),day=prev["day"],move=_name(moves[prev["chosen"]]),gap=prev["gap"],reason=prev["reason"])
    heading = heading or _focus(tag,best,other,ron,routes)
    source = ""
    if spec.get("start"):
        clock = datetime.fromtimestamp(spec["start"],timezone(timedelta(hours=8)))
        source = f'{clock:%Y-%m-%d %H:%M} · {b["round_label"]} {b["honba"]} 本场'
    return dict(index=index,source=source,turn=spec["turn"],code=case.get("code"),topic=title,heading=heading,
                feedback=feedback,lines=[t for t in body if t],tip=tip,timeline=timeline,
                extra=[s for s in [points,*fronts,trade,branch] if s] if case else [],
                ron=ron,routes=routes,reference=other["action_idx"],
                result=end,previous=previous,entry_id=meta["entry_id"],stamp=meta["stamp"],
                seat=spec["seat"],hand=spec["hand"],event=spec["event"])
