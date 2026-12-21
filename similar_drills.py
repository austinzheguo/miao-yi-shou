"""Fresh Mahjong Soul drills matched to a public position and Miai C diagnosis.

Draw complete self-play hands separately from the ordinary puzzle pool. Hidden
information is used by the engine to deal and play, never to select a match.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import random
import time

from move_diagnosis import LABELS, diagnoses
from mahjong_engine import Q_BEST_MAX, mjai_to_deaka
from review_topics import decision_topic

_TOPICS = {"riichi": "立直取舍", "call": "鸣牌取舍", "pressure": "受压切牌", "discard": "常规切牌"}
_CALLS = {"chi": "吃", "pon": "碰", "daiminkan": "大明杠"}
_NO_THREAT = "无立直或两组明副露威胁"
_MAX_BATCHES = 3
_SECONDS = 22


def fingerprint(puzzle: dict) -> str:
    """A different wall, draw order, score or identifier cannot turn a seen hand into a fresh one."""
    board = puzzle["board"]
    hand = sorted(board["human_hand"])
    if not hand:
        raise ValueError("缺少手牌，无法核对是否练过。")
    melds = sorted((m["type"], sorted(m["tiles"])) for m in (board.get("melds") or [[]])[0])
    data = json.dumps([hand, melds], separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def deal_key(puzzle):
    """One synthetic deal can yield many seats and adjacent turns. Reserve it once."""
    seed = puzzle["replay"].get("seed")
    if type(seed) is not int or seed < 1:
        raise ValueError("无法核对新题的对局编号，请重新抽题。")
    return "deal:" + hashlib.sha256(str(seed).encode()).hexdigest()


def _contrast(candidates, topic, code):
    """Cheap prefilter over *concrete* legal moves, before cloning an engine."""
    if len(candidates) < 2:
        return False
    # Pressure is checked on the public board later. Never substitute an
    # ordinary discard when the player needs to deal with a threat.
    raw = decision_topic(candidates, False)
    if raw != ("discard" if topic == "pressure" else topic):
        return False
    if topic in ("call", "riichi"):
        kinds = {"reach"} if topic == "riichi" else set(_CALLS)
        active = [c for c in candidates if c["mjai"]["type"] in kinds]
        other = [c for c in candidates if c["mjai"]["type"] == ("none" if topic == "call" else "dahai")]
        if not active or not other:
            return False
        if code in ("call_method", "call_both"):
            # Either calling or passing can win. A useful method question
            # only requires two substantively different calls.
            return len(active) >= 2 and active[0]["q"] - active[-1]["q"] >= Q_BEST_MAX
        if code in ("riichi_discard", "riichi_both") and len({c["mjai"]["pai"] for c in active}) < 2:
            return False
        if code == "riichi_discard":
            return candidates[0]["q"] - candidates[-1]["q"] >= Q_BEST_MAX
        return abs(active[0]["q"] - other[0]["q"]) >= Q_BEST_MAX
    # Do not count an arbitrary last-place discard as the sole contrast.
    return candidates[0]["q"] - candidates[:5][-1]["q"] >= Q_BEST_MAX


def _features(item):
    board = item["board"]
    declared = board["riichi_declared"]
    melds = board["melds"]
    opened = [sum(m["type"] != "ankan" for m in ms) for ms in melds]
    threats = [s for s in range(1, 4) if declared[s] or opened[s] >= 2]
    danger = ("多家威胁" if len(threats) > 1 else "面对立直" if any(declared[1:]) else
              "面对明副露威胁" if threats else _NO_THREAT)
    # Count public dora, including stacked indicators and red fives, only in
    # our own hand and melds. This is a value clue, not a predicted payout.
    tiles = board["human_hand"] + [p for m in melds[0] for p in m["tiles"]]
    dora = board.get("dora_tiles", [])
    bonus = sum(dora.count(mjai_to_deaka(p)) + int(p.endswith("r")) for p in tiles)
    scores = sorted(board.get("scores", []))
    gap = scores[1] - scores[0] if len(scores) == 4 and board["seat_ranks"][0] >= 3 else None
    turn = item["turn"]
    return {
        "pressure": danger,
        "bonus": min(3, bonus),
        "point_gap": None if gap is None else 0 if gap <= 2000 else 1 if gap <= 8000 else 2,
        "dealer_threat": board["oya"] in threats,
        "open": bool(opened[0]),
        "shanten": item["shanten"],
        "turn": "前 5 巡" if turn <= 5 else "第 6～11 巡" if turn <= 11 else "第 12 巡以后",
        "dealer": board["oya"] == 0,
        "rank": board["seat_ranks"][0],
        "round": board["round_label"][0],
    }


def _preference(src, snap, topic):
    """Score on public context; reject a different decision category outright."""
    cur = _features(snap)
    pressure = cur["pressure"] != _NO_THREAT
    if decision_topic(snap["valid_cands"], pressure) != topic:
        return None
    if topic in ("discard", "pressure") and abs(src["shanten"] - cur["shanten"]) > 1:
        return None
    weights = {"pressure": 6, "open": 2, "shanten": 4, "turn": 3, "dealer": 1,
               "rank": 2, "round": 1, "bonus": 2}
    score = sum(weight for key, weight in weights.items() if src[key] == cur[key])
    if cur["dealer_threat"] and src["dealer_threat"]:
        score += 3
    if src["point_gap"] is not None and src["point_gap"] == cur["point_gap"]:
        score += 2
    return score


def _side(puzzle, topic):
    """Use two-sided contrasts when available, never infer 'push' from a non-genbutsu."""
    def side(o):
        if topic == "riichi":
            return o["mjai_type"] == "reach"
        if topic == "call":
            return o["mjai_type"] in _CALLS
        if topic == "pressure":
            return bool(o.get("genbutsu_vs"))
        return None

    options = puzzle["all_legal"]
    if len({side(o) for o in options}) < 2:
        return None
    best = max(o["q"] for o in options)
    # A tied or near-best alternative is also valid. It cannot serve as
    # evidence that different contexts call for opposite answers.
    viable = {side(o) for o in options if best - o["q"] < Q_BEST_MAX}
    return viable.pop() if len(viable) == 1 else None


def _explain(source, question, topic, code, exact):
    a, b = _features(source), _features(question)
    matches, differences = [], []

    def compare(key, label):
        if a[key] == b[key]:
            matches.append(label(b[key]))
        else:
            differences.append(label(a[key]) + " → " + label(b[key]))

    compare("pressure", str)
    compare("shanten", lambda n: f"{n} 向听" if n > 0 else "听牌" if n == 0 else "和牌形")
    compare("turn", str)
    compare("open", lambda x: "已副露" if x else "门清")
    compare("rank", lambda x: f"第 {x} 位")
    compare("dealer", lambda x: "庄家" if x else "子家")
    compare("bonus", lambda n: "手内宝牌 3 番以上（含赤）" if n == 3 else f"手内宝牌 {n} 番（含赤）")
    if a["point_gap"] is not None and b["point_gap"] is not None:
        compare("point_gap", lambda n: "三四位点差" + ("≤2,000", "2,100～8,000", ">8,000")[n])
    if a["dealer_threat"] and b["dealer_threat"]:
        matches.append("庄家形成威胁")
    if topic == "call":
        old, new = (_call_types(q) for q in (source, question))
        matches.extend(f"可{label}" for kind, label in _CALLS.items() if kind in old & new)
        if old != new:
            differences.append("可鸣种类不同")
    close = exact and all(a[k] == b[k] for k in ("pressure", "shanten", "open"))
    note = (f"可练「{LABELS[code]}」，向听数、开门状态和威胁类型相同。" if close else
            f"同属「{_TOPICS[topic]}」，可练「{LABELS[code]}」，局面条件有差异。" if exact else
            f"同属「{_TOPICS[topic]}」，未匹配到原题细分失误。")
    if code in ("call_method", "call_both"):
        note = "有多种鸣法可选。先比较鸣法，再把最佳鸣法与跳过对照。"
    if code == "near":
        note = f"原题达到妙手，换一手牌再练「{_TOPICS[topic]}」。"
    return dict(topic=topic, code=code, exact=exact, level="close" if close else "topic",
                matches=matches, differences=differences, note=note)


def _call_types(puzzle):
    return {o["mjai_type"] for o in puzzle["all_legal"] if o["mjai_type"] in _CALLS}


@dataclass
class _Candidate:
    puzzle: dict
    score: int
    key: str
    side: bool | None
    exact: bool


def _preview(bank, snap):
    question, _ = bank._finalize_puzzle_obj(
        stage="all", turn=snap["turn"], shanten=snap["shanten"], waits=snap["waits"],
        at_furiten=snap["at_furiten"], board=snap["board"], all_cands=snap["valid_cands"],
        num_choices=0, env_snap=snap["env_snap"], kyoku_events=snap["kyoku_events"],
        pov_seat=snap["pov_seat"], replay_info=snap["replay"], imported=True, remember=False,
    )
    question.update(stage_cn="同类新题", analysis_status="idle")
    return question


def _candidates(bank, batch, source, topic, code, seen):
    context = _features(source)
    shortlisted = []
    for _, snap in batch:
        if snap["replay"].get("ruleset") != "mjsoul":
            continue
        score = _preference(context, snap, topic)
        if score is not None:
            shortlisted.append((score, snap))
    # Cap full shanten/ukeire work per batch, retaining different deals.
    shortlisted.sort(key=lambda row: -row[0])
    per_hand = {}
    for score, snap in shortlisted:
        seed = snap["replay"]["seed"]
        if per_hand.get(seed, 0) >= 4:
            continue
        key = fingerprint(snap)
        if key in seen or deal_key(snap) in seen:
            continue
        per_hand[seed] = per_hand.get(seed, 0) + 1
        pz = _preview(bank, snap)
        rows = pz["diagnoses"]
        if not rows or any(d["topic"] != topic for d in rows.values()):
            continue
        if not any(d["grade"] != "ok" for d in rows.values()):
            continue
        # A discarded shape in last place is a poor substitute for a real
        # dilemma. Prefer the same diagnosis among plausible alternatives.
        variants = {"call_method", "call_both"}
        acceptable = variants if code in variants else {code}
        matching = [d for d in rows.values() if d["code"] in acceptable and d["grade"] != "ok"]
        exact = bool(matching)
        if topic in ("pressure", "call") and _features(pz)["open"] != context["open"]:
            exact = False
        # These labels require a particular threat, call variant or shape.
        # An unrelated choice in the same broad topic cannot test that skill.
        if not exact and (topic == "pressure" and code != "near" or code in
                          ("discard_red", "discard_wait", "call_method", "call_both", "riichi_discard")):
            continue
        if exact and min(d["gap"] for d in matching) <= 3:
            score += 4
        if topic == "call" and _call_types(source) & _call_types(pz):
            score += 4
        yield _Candidate(pz, score, key, _side(pz, topic), exact)


def _pick(items, count, prefer_contrast):
    """Mix conclusions without prescribing that every second answer must reverse."""
    chosen, blocked, hands = [], set(), set()
    while len(chosen) < count:
        pool = [x for x in items if x.key not in blocked and x.puzzle["replay"]["seed"] not in hands]
        if not pool:
            break
        sides = {item.side for item in chosen}

        def priority(item):
            bonus = 8 if prefer_contrast and sides and item.side is not None and item.side not in sides else 0
            return item.exact, item.score + bonus + random.random()
        selected = max(pool, key=priority)
        chosen.append(selected)
        blocked.add(selected.key)
        hands.add(selected.puzzle["replay"]["seed"])
    random.shuffle(chosen)
    return chosen


def generate(bank, source, diagnosis, count=2, exclude=(), *, cancel_check=None):
    """Generate independent deals. The coach holds the background pause for this call."""
    if type(count) is not int or not 1 <= count <= 5:
        raise ValueError("同类新题每轮可选 1 至 5 题。")
    if not isinstance(diagnosis, dict):
        raise ValueError("缺少原题诊断，请重新打开原题。")
    topic, code = diagnosis.get("topic"), diagnosis.get("code")
    if topic not in _TOPICS:
        raise ValueError("暂支持立直、鸣牌、受压和常规切牌的新题，其他类型请复习原题。")
    if source.get("replay", {}).get("ruleset") != "mjsoul":
        raise ValueError("同类新题需要雀魂规则的来源题。")
    if not any(d["topic"] == topic and d["code"] == code for d in diagnoses(source).values()):
        raise ValueError("原题候选或诊断已变化，请重新打开原题。")
    seen = set(exclude)
    seen.add(fingerprint(source))
    board = source["board"]
    late = (board["round_label"].startswith("南4") and board["seat_ranks"][0] in (3, 4))
    prefer_contrast = random.random() < .8
    deadline = time.monotonic() + _SECONDS
    items, picked = [], []

    def stop():
        return time.monotonic() >= deadline or bank._stopping or bool(cancel_check and cancel_check())

    for attempt in range(_MAX_BATCHES):
        if stop():
            break
        batch = bank._rollout_batch_rounds(
            target_stage="avoid_four" if late else None, n_rounds=max(8, bank._batch_rounds),
            cancel_check=stop, drill_filter=lambda cs: _contrast(cs, topic, code),
        )
        if cancel_check and cancel_check():
            return []
        items.extend(_candidates(bank, batch, source, topic, code, seen))
        picked = _pick(items, count, prefer_contrast)
        if len(picked) == count and (code == "near" or all(x.exact for x in picked) or attempt >= 1):
            break
    for item in picked:
        item.puzzle["similar"] = _explain(source, item.puzzle, topic, code, item.exact)
    return [item.puzzle for item in picked]


# Fixed lessons describe a type of decision, not a prescribed answer or a
# specific mistake. Unlike generic similarity, no weaker fallback is allowed.
COURSE_UNITS = frozenset({"open", "threat", "guard", "call", "riichi", "place"})


def _course_moves(unit, candidates):
    """Cheap check performed before rebuilding the visible board."""
    topic = decision_topic(candidates, False)
    expected = unit if unit in ("call", "riichi") else "discard"
    if unit == "place":
        if topic not in ("call", "riichi", "discard"):
            return False
    elif topic != expected:
        return False
    return _contrast(candidates, topic, "")


def _course_match(unit, snap):
    """Classify the opportunity before the choice, using only the player's view."""
    b, replay = snap["board"], snap["replay"]
    if (replay.get("ruleset") != "mjsoul" or replay.get("game_mode") != "4p-red-half"
            or b["riichi_declared"][0] or not _course_moves(unit, snap["valid_cands"])):
        return False
    melds = [sum(m["type"] in ("chi", "pon", "daiminkan", "kakan") for m in group)
             for group in b["melds"]]
    reached = any(b["riichi_declared"][1:])
    multiple = max(melds[1:]) >= 2
    if unit == "open":
        return melds[0] > 0 and (reached or multiple)
    if unit == "threat":
        return multiple and not reached
    if unit == "guard":
        return reached and not melds[0]
    if unit in ("call", "riichi"):
        return not melds[0]
    if unit == "place":
        return b["round_label"].startswith(("南3局", "南4局")) and b["seat_ranks"][0] in (3, 4)
    return False


def _course_rank(unit, snap):
    """Prefer hands where speed, point conditions or the next discard matter."""
    score = 3 if 5 <= snap["turn"] <= 13 else 1
    if unit in ("open", "guard", "threat"):
        score += {0: 4, 1: 5, 2: 2}.get(snap["shanten"], 0)
    if unit == "place":
        topic = decision_topic(snap["valid_cands"], _features(snap)["pressure"] != _NO_THREAT)
        score += 5 if topic != "discard" else 0
    # Avoid always showing the same part of a round or same rank.
    return score + random.random() * 3


def _course_candidates(bank, batch, unit, blocked, stop):
    eligible = [s for _, s in batch if _course_match(unit, s) and deal_key(s) not in blocked]
    eligible.sort(key=lambda s: _course_rank(unit, s), reverse=True)
    per_hand = {}
    for snap in eligible:
        if stop():
            break
        seed = snap["replay"]["seed"]
        if per_hand.get(seed, 0) >= 4:
            continue
        key = fingerprint(snap)
        if key in blocked:
            continue
        per_hand[seed] = per_hand.get(seed, 0) + 1
        pz = _preview(bank, snap)
        options = pz["all_legal"]
        decisions = pz["diagnoses"]
        if len(decisions) != len(options) or not any(d["grade"] != "ok" for d in decisions.values()):
            continue
        topic = next(iter(decisions.values()))["topic"]
        if unit in ("guard", "open", "threat") and topic != "pressure":
            continue
        if unit in ("call", "riichi") and topic != unit:
            continue
        if unit == "guard":
            # The choice must change which declared opponents have already
            # passed that tile. Zero genbutsu leaves no such comparison.
            if len({tuple(o.get("genbutsu_vs") or ()) for o in options}) < 2:
                continue
        side = _side(pz, topic)
        if unit == "place":
            side = pz["board"]["seat_ranks"][0] == 3
        score = _course_rank(unit, snap)
        if topic in ("riichi", "call"):
            if side is None and unit != "place":
                continue
            # Both choices should merit a look. Do not prefer one answer.
            alternative = next((o for o in options if o["mjai_type"] != options[0]["mjai_type"]), None)
            if alternative and options[0]["q"] - alternative["q"] <= 3:
                score += 3
        elif any(Q_BEST_MAX <= d["gap"] <= 3 for d in decisions.values()):
            score += 2
        yield _Candidate(pz, score, key, side, True)


def course_set(bank, unit, exclude):
    """Generate a pair of independent 4-player South hands or return none."""
    if unit not in COURSE_UNITS:
        raise ValueError("暂时不支持这一课的同类训练。")
    deadline = time.monotonic() + _SECONDS

    def stop():
        return bank._stopping or time.monotonic() >= deadline

    pool = []
    for attempt in range(_MAX_BATCHES):
        if stop():
            break
        batch = bank._rollout_batch_rounds(
            target_stage="avoid_four" if unit == "place" and attempt else None,
            n_rounds=max(8, bank._batch_rounds), cancel_check=stop,
            drill_filter=lambda cs: _course_moves(unit, cs),
        )
        pool.extend(_course_candidates(bank, batch, unit, exclude, stop))
        pair = _pick(pool, 2, random.random() < .8)
        if len(pair) == 2:
            return [c.puzzle for c in pair]
    return []
