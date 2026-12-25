"""Single-source decisions for play, hints, hand review and exact retries."""
from __future__ import annotations

import hashlib
import json
import math

import miai_policy as ai
import training_model as teacher
from mahjong_engine import TILE_NAMES_37, mjai_to_label, _action_id, SCORE_SCALE
from review_topics import PublicTable, decision_topic

TAG = teacher.TAG
VERSION = teacher.VERSION


def candidates(ranked, legal, declaring=False):
    """Normalize on legal actions. Preserve the physical top before merging
    equivalent discards, just as in the archived Miai training rubric.
    """
    moves = {}
    for score, action in ranked:
        if not math.isfinite(score):
            raise ValueError("Miai C 动作权重无效。")
        move = dict(action, type="reach") if action["type"] == "reach_dahai" else action
        if declaring:
            if move["type"]!="reach":
                continue
            move=dict(move,type="dahai")
        if legal is not None and not ai._matches(move, legal):
            continue
        key = ai.engine.action(move)
        if not moves:
            top = score
        if key not in moves:
            moves[key] = [move, 0.]
        moves[key][1] += math.exp(score - top)
    if not moves:
        raise ValueError("Miai C 未返回可执行的动作。")
    total = sum(weight for _, weight in moves.values())
    first = next(iter(moves.values()))[1] / total
    rows = []
    for move, weight in moves.values():
        idx = _action_id(move)
        if idx == 37:
            idx = 100 + TILE_NAMES_37.index(move["pai"])
        prob = min(1., weight / total)
        gap = teacher.loss(prob, first, top=not rows)
        rows.append(dict(idx=idx, mjai=move, label=mjai_to_label(move, idx),
                         prob=prob*100, miai_prob=prob, training_loss=gap,
                         q=-gap, value=-gap/SCORE_SCALE))
    return sorted(rows, key=lambda c: (c["training_loss"], -c["miai_prob"]))


def evaluate(policy, items):
    """One batched GPU call per tick. Reading the hint and playing on the
    same prefix reuses the same logits. No player sees another seat's hand.
    """
    streams = policy.rank([view for view, *_ in items])
    results = []
    for stream, (view, seat, difficulty, legal) in zip(streams, items, strict=True):
        if seat != view.seat or not stream:
            raise ValueError("无法核对本巡的玩家视角。")
        rows = candidates(stream, legal)
        idx, kan = ai.select(view, stream, difficulty, legal)
        mask = [False]*46
        for row in rows:
            mask[37 if row["idx"] >= 100 else row["idx"]] = True
        results.append(dict(chosen_idx=idx, kan_tile_idx=kan, mjai=view._selected,
                            mask=mask, candidates=rows, primary=TAG))
    return results


def describe(view, game_mode, result, step, event, hand):
    table = PublicTable(view.seat, game_mode)
    for raw in view.events:
        table.observe(json.loads(raw))
    result.update(step=step, ev_idx=event, round_idx=hand,
                  topic=decision_topic(result["candidates"], table.pressure),
                  avoid_four=table.avoid_four, turn=max(1, int(view.at_turn)))


def annotate(decision, result, chosen_idx, move):
    kind = ("reach" if chosen_idx >= 100 else "dahai" if chosen_idx < 37 else
            {42:"kan", 43:"hora", 44:"kyushu", 45:"pass"}.get(chosen_idx, "call"))
    if move and move.get("type") == "daiminkan":
        kind = "call"
    decision.update(kind=kind, primary=TAG, **{k: result[k] for k in
                    ("step", "ev_idx", "round_idx", "topic", "avoid_four", "turn")})
    if move and isinstance(move.get("tsumogiri"), bool):
        decision["actual_tsumogiri"] = move["tsumogiri"]


def hint(rows, shanten, declaring=False):
    if declaring:
        rows = [c for c in rows if 100 <= c["idx"] < 137]
    return dict(available=bool(rows), model_tag=TAG, shanten=shanten,
                declaring=declaring, top=[{k:c[k] for k in
                ("label","idx","mjai","miai_prob","training_loss")} for c in rows[:5]])


def puzzle_view(puzzle, meta):
    """The snapshot already contains the scored Miai candidates. Never call
    another teacher, or recalculate a marginal choice with different rounding.
    """
    import move_diagnosis
    for collection in ("options", "ranked", "all_legal"):
        for row in puzzle[collection]:
            row.update(miai_prob=row["raw_prob"]/100, rel_prob=row["raw_prob"],
                       training_loss=row["q_diff"])
    puzzle.update(primary=TAG, teacher_version=VERSION, live_miai=True, model_tag=TAG)
    puzzle["diagnoses"] = move_diagnosis.diagnoses(puzzle)
    return puzzle, dict(meta, coach_source=puzzle.copy())


def personal_job(entry, game, raw, seat, grade="low"):
    """Replay the exact verified grade selected on the library card."""
    if grade not in ("low", "mid"):
        raise ValueError("无效的复盘分级。")
    if seat != entry.get("pov_seat") or entry.get("source") != "majsoul":
        raise ValueError("请选择牌谱中本人视角的 Miai C 错题。")
    turns = teacher.archive(entry, hashlib.sha256(raw).hexdigest())
    labels = {rd["idx"]:rd["label"] for rd in game["rounds"]}
    items, sources = [], {}
    for (hand,event), turn in sorted(turns.items()):
        if teacher.turn_grade(turn) != grade:
            continue
        options = turn["options"]
        actual, best = options[turn["actual"]], options[turn["best"]]
        gap = teacher.loss(actual["prob"], best["prob"])
        items.append(dict(round_idx=hand, ev_idx=event, label=labels[hand], turn=turn["turn"],
                          actual=actual["label"], best=best["label"], q_loss=gap))
        sources[(hand,event)] = turn
    if not items:
        raise ValueError("本场没有此分级的已核对决策，请刷新牌谱库。")
    return items, sources


def apply_cached_weights(rows, turn):
    policy = teacher.make_policy(turn["options"], turn["best"])
    if set(policy) != {c["label"] for c in rows}:
        raise ValueError("复刻局面的合法动作与原巡不一致，已暂停此题。")
    result = []
    for row in rows:
        prob, gap = policy[row["label"]]
        result.append(dict(row, prob=prob*100, miai_prob=prob, q=-gap, training_loss=gap, value=-gap/SCORE_SCALE))
    return sorted(result, key=lambda c: (c["training_loss"], -c["miai_prob"]))


def mistakes(ledger, seat, hand=None):
    return [dict(step=d["step"], round_idx=d["round_idx"], ev_idx=d["ev_idx"],
                 turn=d["turn"], actual=d["actual_label"], best=d["best_label"],
                 actual_idx=d["actual_idx"], q_loss=d["q_loss"])
            for s, d in ledger if seat == s and d["is_bad"] and not d.get("pending_teacher")
            and (hand is None or hand == d["round_idx"])]
