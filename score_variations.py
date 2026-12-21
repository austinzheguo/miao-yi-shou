"""Blind score practice with the same tiles, prefix and legal choices.

By default only third and fourth move in the last hand. A south-game
exercise can instead specify a concrete opponent from the opening table.
These are samples of Miai C's preferences, not a switch threshold.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from itertools import combinations
import random

from board_utils import (compute_hand_shanten_waits, reconstruct_kyoku_state,
                         replay_env_to_steps, rotate_kyoku_state, seats_by_rank)
from mahjong_engine import is_near_best


@dataclass
class _Position:
    replay: dict
    env: object
    events: list
    view: object
    legal: list
    board: dict
    gap: int
    candidates: list | None = None
    good: frozenset = frozenset()


def _source_replay(source, *, rival=None):
    replay = source.get("replay") if isinstance(source, dict) else None
    if not isinstance(replay, dict) or not isinstance(replay.get("init_state"), dict):
        raise ValueError("点差变式需要原题的单局初始状态。")
    init = replay["init_state"]
    mode = replay.get("game_mode")
    if (replay.get("ruleset") != "mjsoul" or mode not in ("4p-red-east", "4p-red-half")
            or not isinstance(replay.get("steps"), list) or type(replay.get("seed")) is not int
            or type(replay.get("pov_seat")) is not int or replay["pov_seat"] not in range(4)):
        raise ValueError("点差变式需要可完整回放的雀魂四麻局面。")
    wind, dealer = init.get("round_wind"), init.get("oya")
    last_wind = int(mode == "4p-red-half")
    if rival is not None:
        if (type(rival) is not int or rival not in range(4) or rival == replay["pov_seat"]
                or mode != "4p-red-half" or type(wind) is not int or type(dealer) is not int
                or dealer not in range(4) or not (wind == 1 and dealer >= 1 or wind == 2)):
            raise ValueError("南场追分需要四麻半庄南二及以后的局面与有效对手。")
    elif (type(wind) is not int or type(dealer) is not int or dealer not in range(4)
            or not (wind == last_wind and dealer == 3 or wind == last_wind + 1)):
        raise ValueError("请选择东风战东四、半庄南四或延长局的题目。")
    scores = init.get("scores")
    sticks = init.get("kyotaku", 0)
    if (not isinstance(scores, list) or len(scores) != 4
            or any(type(s) is not int or s < 0 or s % 100 for s in scores)
            or type(sticks) is not int or sticks < 0 or sum(scores) + 1000 * sticks != 100000):
        raise ValueError("原题开局点数或供托不完整，请换一题。")
    # Never copy actual discards, the original answer, or a review token.
    return {k: deepcopy(replay[k]) for k in
            ("seed", "game_mode", "ruleset", "pov_seat", "steps", "init_state", "difficulties")
            if k in replay}


def _replay(spec, *, rival=None):
    pov = spec["pov_seat"]
    env, obs, views, start = replay_env_to_steps(
        spec["seed"], spec["game_mode"], spec["steps"], encode_seat=pov,
        init_state=spec["init_state"], ruleset=spec["ruleset"])
    log = env.mjai_log
    if (env.done() or pov not in obs or any(e["type"] == "start_kyoku" for e in log[:start])
            or not log or log[start]["type"] != "start_kyoku"):
        raise ValueError("当前题目无法还原为同一小局的决策点。")
    events = list(log[start:])
    snap = reconstruct_kyoku_state(events)
    board = rotate_kyoku_state(snap, pov)
    other = rival
    if rival is None:
        bottom = seats_by_rank(snap["scores"])[2:]
        if pov not in bottom:
            raise ValueError("请选择自己处于第三位或第四位的局面。")
        other = bottom[1] if pov == bottom[0] else bottom[0]
    gap = snap["scores"][pov] - snap["scores"][other]
    return _Position(spec, env, events, views[pov], obs[pov].legal_actions(), board, gap)


def _score_grid(scores, pov, pending, *, rival=None, ceiling=None):
    """Yield a bounded grid of legal signed gaps in original seat order.

    A 100-point transfer changes the gap by 200. Enumerate feasible totals first
    so odd hundreds and ties retain both the exact sum and the actual tiebreak.
    """
    first, second, third, fourth = seats_by_rank(scores)
    other = (fourth if pov == third else third) if rival is None else rival
    pair = scores[pov] + scores[other]
    feasible = {}
    for own in range(0, pair + 1, 100):
        result = scores.copy()
        result[pov], result[other] = own, pair - own
        if pending is not None and result[pending] < 1000:
            continue
        if ceiling is not None and any(n > cap for n, cap in zip(result, ceiling)):
            continue
        if rival is None and seats_by_rank(result)[:2] != [first, second]:
            continue
        feasible[own - result[other]] = result

    # Reserve a few narrow spreads for near-ties and a few high-value hands.
    # Clamping each target to the nearest feasible gap covers crowded tables.
    targets = (0, 400, 1000, 2400, 4000, 6000, 8000, 9400)
    seen = {scores[pov] - scores[other]}
    if feasible:
        for target in targets:
            for x in (target, -target):
                gap = min(feasible, key=lambda g: (abs(g - x), abs(g)))
                if gap not in seen:
                    seen.add(gap)
                    yield feasible[gap]


def _alternatives(original, *, rival=None):
    spec = original.replay
    pov = spec["pov_seat"]
    snap = reconstruct_kyoku_state(original.events)
    scores = snap["scores"]
    start = spec["init_state"]["scores"]
    legal = _actions(original)
    # Restrict *opening* totals before nearest-gap sampling. A 29,800 vs
    # 29,800 overtime table still permits both ±200, but neither ±400.
    ceiling = None
    if rival is not None and spec["init_state"]["round_wind"] == 2:
        ceiling = [29900 - (s - current) for s, current in zip(start, scores)]
    for target in _score_grid(scores, pov, snap["pending_riichi"], rival=rival, ceiling=ceiling):
        # Accepted deposits have already left players' scores at this turn.
        # Apply the same deltas to the opening points, not the current totals.
        opening = [s + t - old for s, t, old in zip(start, target, scores)]
        adjusted = dict(spec, init_state=dict(spec["init_state"], scores=opening))
        try:
            candidate = _replay(adjusted, rival=rival)
        except ValueError:
            # Riichi eligibility can change a saved index into another action.
            continue
        if (candidate.events[0] != dict(original.events[0], scores=opening)
                or candidate.events[1:] != original.events[1:]
                or _actions(candidate) != legal):
            continue
        yield candidate


def _actions(position):
    return {(a.action_type, a.tile, tuple(a.consume_tiles)) for a in position.legal}


def _option_id(option):
    # Concrete IDs >= 200 are assigned by Q order and may change across boards.
    return option["mjai_type"], option.get("pai"), tuple(sorted(option.get("consumed", [])))


def _evaluate(bank, positions, source):
    moves = source.get("all_legal")
    if not isinstance(moves, list) or len(moves) < 2 or not all(
            isinstance(o, dict) and o.get("mjai_type") for o in moves):
        raise ValueError("点差变式需要至少两个完整合法候选。")
    keys = {_option_id(o) for o in moves}
    if len(keys) != len(moves):
        raise ValueError("原题候选动作重复，请重新载入。")
    items = [(p.view, p.replay["pov_seat"], "konten", p.legal) for p in positions]
    accepted = []
    for p, res in zip(positions, bank.model.evaluate_batch(items), strict=True):
        cs = res["candidates"]
        options = [bank._rollout_option(c, cs[0]["q"]) for c in bank._puzzle_candidates(cs)]
        if len(options) != len(keys) or {_option_id(o) for o in options} != keys:
            if p is positions[0]:
                raise ValueError("原题的完整候选已变化，请重新载入。")
            continue
        p.candidates = cs
        p.good = frozenset(_option_id(o) for o in options if is_near_best(o["q_diff"]))
        accepted.append(p)
    return accepted


def _select(positions, count):
    """Prefer a genuine change plus a control, without forcing a change."""
    if len(positions) < count:
        raise ValueError("保持另两家点数与合法动作不变时，可用点差不足，请换一题。")

    def priority(extra):
        batch = (positions[0], *extra)
        pairs = list(combinations(batch, 2))
        ranks = {p.board["seat_ranks"][0] for p in batch}
        separation = min(abs(a.gap - b.gap) for a, b in pairs)
        # Different top labels with a common near-best move need not indicate
        # any strategic switch. A useful control keeps the same top move.
        switch = any(a.good.isdisjoint(b.good) for a, b in pairs)
        control = any(a.candidates[0]["label"] == b.candidates[0]["label"] for a, b in pairs)
        same_rank_switch = any(a.board["seat_ranks"][0] == b.board["seat_ranks"][0]
                               and a.good.isdisjoint(b.good) for a, b in pairs)
        return (min(separation, 800), switch, len(ranks), control, same_rank_switch,
                min(abs(p.gap) for p in batch) <= 1000,
                max(abs(p.gap) for p in batch) >= 6000, min(separation, 4000))

    tails = list(combinations(positions[1:], count - 1))
    random.shuffle(tails)
    selected = [positions[0], *max(tails, key=priority)]
    random.shuffle(selected)
    return selected


def generate(bank, source, count=3, *, rival=None):
    """Rebuild a free-choice group. Only the caller can expose answers after submission.

    Positive means ahead of the rival in points. Ties use actual seat order.
    Input rival is absolute. Output other_seat is relative to the player.
    """
    if type(count) is not int or not 2 <= count <= 4:
        raise ValueError("每组点差变式需有 2 到 4 道题。")
    original = _replay(_source_replay(source, rival=rival), rival=rival)
    board = source.get("board")
    if not isinstance(board, dict) or any(
            board.get(k) != v for k, v in original.board.items() if k != "names"):
        raise ValueError("题目与还原局面不一致，请重新载入。")
    candidates = _evaluate(bank, [original, *_alternatives(original, rival=rival)], source)
    output = []
    for p in _select(candidates, count):
        pov = p.replay["pov_seat"]
        shanten, waits = compute_hand_shanten_waits(list(p.env.hands[pov]), p.view)
        puzzle, _ = bank._finalize_puzzle_obj(
            stage="avoid_four", turn=source.get("turn") or max(1, int(p.view.at_turn)), shanten=shanten,
            waits=waits, at_furiten=bool(p.view.at_furiten), board=p.board,
            all_cands=p.candidates, num_choices=0, env_snap=p.env, kyoku_events=p.events,
            pov_seat=pov, replay_info=deepcopy(p.replay), imported=True, remember=False)
        rank = p.board["seat_ranks"][0]
        puzzle.update(stage_cn="南场点差变式" if rival is not None else "末局点差变式",
                      analysis_status="deferred", variation={
            "rank": rank, "signed_gap": p.gap, "original": p is original,
            "other_seat": (rival - pov) % 4 if rival is not None else p.board["seat_ranks"].index(7-rank),
        })
        output.append(puzzle)
    return output
