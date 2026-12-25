"""One scoreboard for replay scoring, seat summaries and the placement history."""
from __future__ import annotations

import re

from board_utils import seats_by_rank

LEDGER_VERSION = "ledger-v3"


def by_seat(rows, *, ordered=False):
    """Some exporters omit seat 0. Never use finish order as seat order."""
    rows = [row for row in rows or [] if isinstance(row, dict)]
    out = [None] * 4
    missing = []
    for i, row in enumerate(rows):
        seat = row.get("seat")
        if seat is None:
            missing.append((i, row))
            continue
        if isinstance(seat, str) and re.fullmatch("[0-3]", seat):
            seat = int(seat)
        if type(seat) is int and 0 <= seat < 4:
            if out[seat] is not None:
                raise ValueError("牌谱的座位号重复")
            out[seat] = row
    if len(missing) == 1 and out.count(None) == 1:
        out[out.index(None)] = missing[0][1]
    elif ordered:
        for i, row in missing:
            if i < 4 and out[i] is None:
                out[i] = row
    return [row or {} for row in out]


def four_points(scores):
    if (not isinstance(scores, list) or len(scores) != 4 or
            any(type(score) is not int or score % 100 for score in scores)):
        raise ValueError("牌谱缺少有效的四家点数")
    return list(scores)


def winning_seats(wins):
    """Validate the shared discarder in a multi-ron before counting results."""
    winners = [ev.get("actor") for ev in wins]
    losers = [ev.get("target") for ev in wins if ev.get("target") != ev.get("actor")]
    if (any(type(s) is not int or not 0 <= s < 4 for s in [*winners, *losers]) or
            len(set(losers)) > 1 or len(set(winners)) != len(winners) or
            (len(winners) > 1 and len(losers) != len(winners)) or set(losers).intersection(winners)):
        raise ValueError("牌谱和牌座位无效")
    return winners, losers[0] if losers else None


def _ordered_events(events):
    """Expose delayed kan dora at the same decision boundary as live play.

    RiichiEnv emits [dora, discard] in one step after receiving the discard.
    A prefix cut at the discard would give its author the future indicator.
    Keep both the original log and closed-kan pre-draw reveals intact.
    """
    ordered = list(events)
    for i in range(2, len(ordered) - 1):
        if ordered[i]["type"] != "dora" or ordered[i - 1]["type"] != "tsumo":
            continue
        kan = i - 2
        while kan > 0 and ordered[kan]["type"] == "dora":
            kan -= 1  # A consecutive kan may have revealed an earlier indicator.
        action = ordered[i + 1]
        if (ordered[kan]["type"] in ("daiminkan", "kakan")
                and action["type"] in ("dahai", "ankan", "kakan")
                and ordered[kan]["actor"] == ordered[i - 1]["actor"] == action["actor"]):
            ordered[i], ordered[i + 1] = action, ordered[i]
    return ordered


def _deposits(hand):
    payments = [0] * 4
    for e in hand["events"]:
        if e.get("type") == "reach_accepted":
            seat = e.get("actor")
            if type(seat) is not int or seat not in range(4) or payments[seat]:
                raise ValueError("牌谱的立直成立记录无效")
            payments[seat] = 1000
    return payments


def _final_scores(last, explicit, deposits):
    """Resolve paid sticks exactly once, including the last-draw leader award."""
    start = last["scores_start"]
    pot = last["liqibang"] * 1000
    total = sum(start) + pot
    draw = any(ev["type"] == "ryukyoku" for ev in last["events"])
    if explicit is not None:
        end = four_points(explicit)
    else:
        if not draw and not last["hora_info"]:
            raise ValueError("牌谱缺少末局结算，无法确认终局顺位")
        delta = four_points(last["deltas"])
        if not draw and not any(delta):
            raise ValueError("牌谱缺少和牌点数，无法确认终局顺位")
        end = [s + d for s, d in zip(start, delta)]
        # Before the last draw's pot is awarded, settlement transfers sum to
        # zero. Winners collect the old pot plus every newly accepted stick.
        # Net deltas already include each declarer's cost.
        if sum(delta) == (0 if draw else pot + sum(deposits)):
            end = [s - d for s, d in zip(end, deposits)]
    missing = total - sum(end)
    if draw and missing > 0 and missing == pot + sum(deposits):
        end[seats_by_rank(end)[0]] += missing
    elif missing:
        raise ValueError("末局结算与供托点数不符")
    return end


def normalize_scores(game):
    """Set net per-hand changes and post-deposit settlement transfers in place.

    At intermediate hands use the next opening table. At match end prefer
    actual final scores. Keep MJAI event deltas intact for replay playback.
    """
    hands = game["rounds"]
    if not hands:
        raise ValueError("牌谱没有有效的小局")
    for hand in hands:
        hand["events"] = _ordered_events(hand["events"])
        hand["scores_start"] = four_points(hand["scores_start"])
        if not hand["hora_info"]:
            hand["hora_info"] = [ev for ev in hand["events"] if ev["type"] == "hora"]
        winning_seats(hand["hora_info"])
    deposits = [_deposits(hand) for hand in hands]
    final = _final_scores(hands[-1], game.get("final_scores"), deposits[-1])
    game["final_scores"] = final
    for i, hand in enumerate(hands):
        start = hand["scores_start"]
        end = hands[i + 1]["scores_start"] if i + 1 < len(hands) else final
        if i + 1 < len(hands) and (
                sum(end) + 1000 * hands[i + 1]["liqibang"] != sum(start) + 1000 * hand["liqibang"]):
            raise ValueError("相邻两局的点数与供托不符")
        net = [b - a for a, b in zip(start, end)]
        hand["deltas"] = net
        # A player's own riichi payment is not part of their tsumo loss.
        hand["settlement_deltas"] = [n + paid for n, paid in zip(net, deposits[i])]
    game["ledger_version"] = LEDGER_VERSION
    return game
