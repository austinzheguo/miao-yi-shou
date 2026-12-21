"""Practice feedback from complete, concrete Miai C actions and public facts only.

The policy supplies action values. The training labels below are conditional
comparisons and visible-board prompts, not a model of the player's intentions.
"""
from __future__ import annotations

import math

from mahjong_engine import Q_BAD_MIN, is_near_best, mjai_to_deaka
from review_topics import decision_topic

LABELS = {
    "near": "妙手",
    "riichi_decision": "是否立直",
    "riichi_discard": "立直机会下的切牌",
    "riichi_both": "立直与切牌",
    "call_decision": "鸣牌或跳过",
    "call_method": "鸣牌方式",
    "call_both": "鸣牌时机与方式",
    "win": "和牌取舍",
    "kan": "开杠取舍",
    "special": "九种九牌",
    "pressure_safe": "立直家的现物",
    "pressure_tenpai": "听牌时的攻守",
    "pressure_push": "立直下的攻守",
    "pressure_multi": "多家威胁",
    "pressure_open": "副露下的攻守",
    "discard_shanten": "向听数取舍",
    "discard_wait": "听牌与选待",
    "discard_ukeire": "进张取舍",
    "discard_red": "赤五取舍",
    "discard_shape": "牌形选择",
}
# A menu key may exceed 200 for different red-tile or kan variants. Use
# the move type to recover the opportunity, preserving each concrete key.
_SLOTS = {"dahai": 0, "reach": 37, "chi": 38, "pon": 41, "daiminkan": 42,
          "ankan": 42, "kakan": 42, "hora": 43, "ryukyoku": 44, "none": 45}
_CALLS = {"chi", "pon", "daiminkan"}
_SEATS = ("自己", "下家", "对家", "上家")


def _threats(board):
    declared = (board.get("riichi_declared") or [])[1:4]
    riichi = {s for s, flag in enumerate(declared, 1) if flag}
    open_hands = {
        s for s, melds in enumerate((board.get("melds") or [])[1:4], 1)
        if sum(m.get("type") in ("chi", "pon", "daiminkan", "kakan") for m in melds) >= 2
    }
    return riichi, riichi | open_hands


def _partition(choices, selected, best, call):
    """Best overall -> best in the selected family -> selected move.

    Never add horizontal and vertical comparisons from the riichi table.
    This path telescopes exactly even when the two families prefer different
    discards. The family gap uses each family's own best concrete move.
    """
    def branch(o):
        kind = o["mjai_type"]
        return "call" if kind in _CALLS else kind

    family = branch(selected)
    pivot = max((o for o in choices if branch(o) == family), key=lambda o: o["q"])
    first = best["q"] - pivot["q"]
    second = pivot["q"] - selected["q"]
    if is_near_best(second) and not is_near_best(first):
        code = "call_decision" if call else "riichi_decision"
    elif is_near_best(first) and not is_near_best(second):
        code = "call_method" if call else "riichi_discard"
    else:
        # Both components may individually be small, yet cross 0.40 together.
        code = "call_both" if call else "riichi_both"
    return dict(code=code, branch=family, branch_best=pivot["action_idx"],
                branch_gap=first, choice_gap=second)


def _discard(selected, best, riichi, threats):
    a, b = selected.get("shanten"), best.get("shanten")
    x, y = selected.get("ukeire"), best.get("ukeire")
    facts = []
    if type(a) is int and type(b) is int and a >= 0 and b >= 0:
        if a != b:
            def shape(n):
                return f"{n} 向听" if n else "听牌"
            facts.append(f"所选切后{shape(a)}，首选切后{shape(b)}")
        elif type(x) is int and type(y) is int:
            if not a:
                facts.append(f"均听牌，所选与首选的未见待牌分别有 {x}、{y} 枚")
            else:
                facts.append(f"均为 {a} 向听，所选与首选的未见进张分别有 {x}、{y} 枚")
    if bool(selected.get("discard_furiten")) != bool(best.get("discard_furiten")):
        which = "所选" if selected.get("discard_furiten") else "首选"
        facts.append(which + "切后会舍牌振听")
    safe_a = riichi.intersection(selected.get("genbutsu_vs") or ())
    safe_b = riichi.intersection(best.get("genbutsu_vs") or ())
    if safe_a != safe_b:
        for who, safe in (("所选", safe_a), ("首选", safe_b)):
            if safe:
                facts.append(who + "是" + "、".join(_SEATS[s] for s in sorted(safe)) + "的现物")
    if len(threats) > 1:
        code = "pressure_multi"
    elif threats and not riichi:
        code = "pressure_open"
    elif riichi and safe_a != safe_b:
        code = "pressure_safe"
    elif riichi:
        code = "pressure_tenpai" if 0 in (a, b) else "pressure_push"
    else:
        p, q = selected.get("pai"), best.get("pai")
        if p and q and p != q and mjai_to_deaka(p) == mjai_to_deaka(q):
            code = "discard_red"
        elif type(a) is int and type(b) is int and a != b:
            code = "discard_shanten"
        elif a == b == 0:
            code = "discard_wait"
        elif type(a) is int and a == b and type(x) is int and type(y) is int and x != y:
            code = "discard_ukeire"
        else:
            code = "discard_shape"
    return dict(code=code, fact="。".join(facts) + ("。" if facts else ""))


def _detail(choices, selected, best, riichi, threats):
    kinds = {best["mjai_type"], selected["mjai_type"]}
    # The archived topic records *opportunity*. For example, a player may
    # decline a win correctly but still use the wrong chi. Diagnose the
    # actions that actually differ, keeping the archived denominator intact.
    if "hora" in kinds:
        return dict(code="win")
    if "ryukyoku" in kinds:
        return dict(code="special")
    if kinds & {"ankan", "kakan"}:
        return dict(code="kan")
    if kinds & _CALLS:
        return _partition(choices, selected, best, call=True)
    if any(o["mjai_type"] == "reach" for o in choices):
        return _partition(choices, selected, best, call=False)
    return _discard(selected, best, riichi, threats)


def diagnoses(puzzle: dict) -> dict[str, dict]:
    """Return a JSON-safe action-keyed map. Never infer a branch from top-k."""
    if not isinstance(puzzle, dict) or puzzle.get("comparison_partial") or puzzle.get("_legacyScores"):
        return {}
    choices = puzzle.get("all_legal")
    if not isinstance(choices, list) or len(choices) < 2:
        return {}
    seen = set()
    for o in choices:
        if (not isinstance(o, dict) or type(o.get("action_idx")) is not int or o["action_idx"] < 0
                or o["action_idx"] in seen or not isinstance(o.get("mjai_type"), str)
                or o["mjai_type"] not in _SLOTS or type(o.get("q")) not in (float, int)
                or not math.isfinite(o["q"])):
            return {}
        seen.add(o["action_idx"])
    best = max(choices, key=lambda o: o["q"])
    riichi, threats = _threats(puzzle.get("board") or {})
    topic = decision_topic([{"idx": _SLOTS[o["mjai_type"]], "mjai": {"type": o["mjai_type"]}}
                            for o in choices], bool(threats))
    result = {}
    for choice in choices:
        gap = best["q"] - choice["q"]
        if not math.isfinite(gap):
            return {}
        grade = "ok" if is_near_best(gap) else "bad" if gap >= Q_BAD_MIN else "mid"
        detail = (dict(code="near") if grade == "ok"
                  else _detail(choices, choice, best, riichi, threats))
        result[str(choice["action_idx"])] = dict(
            **detail, topic=topic, gap=gap, grade=grade, label=LABELS[detail["code"]],
            best_idx=best["action_idx"],
        )
    return result


def diagnose(puzzle: dict, action_idx: int) -> dict | None:
    """Read the actual submitted move from its unique key, never its shared slot."""
    if type(action_idx) is not int:
        return None
    return diagnoses(puzzle).get(str(action_idx))
