"""Public openings, explicitly revealed placement history and blind South practice."""
from __future__ import annotations

import hashlib

from fastapi import APIRouter
from pydantic import BaseModel, Field, StrictInt

import analysis_cache
import coach
import coach_records
import paipu_store
import review_paipu
import score_variations
from board_utils import seats_by_rank
from mahjong_engine import is_near_best
from replay_settlement import four_points, winning_seats

router = APIRouter(prefix="/api/south")
_MODE = "4p-red-half"


class Source(BaseModel):
    entry_id: str = Field(min_length=1, max_length=160)
    seat: StrictInt = Field(ge=0, le=3)


class Stamped(Source):
    stamp: str = Field(min_length=64, max_length=64)


class Opening(Stamped):
    hand: StrictInt = Field(ge=1)


class Start(Opening):
    rival: StrictInt = Field(ge=0, le=3)


def _number(rd):
    return rd["chang"] * 4 + rd["ju"] + 1


def _read(req):
    entry, raw = paipu_store.load_entry_bytes(req.entry_id)
    stamp = hashlib.sha256(raw).hexdigest()
    if isinstance(req, Stamped) and stamp != req.stamp:
        raise ValueError("牌谱已更换，请关闭后重新打开。")
    if (entry.get("source") != "majsoul" or entry.get("category") != "majsoul"
            or entry.get("ruleset") != "mjsoul" or entry.get("game_mode") != _MODE):
        raise ValueError("南场追分仅支持雀魂四麻半庄。")
    game = review_paipu.load_paipu_bytes(raw)
    if (game.get("source") != "雀魂" or game.get("ruleset") != "mjsoul"
            or game.get("game_mode") != _MODE or len(game.get("players", [])) != 4
            or not any(s.get("seat") == req.seat for s in entry.get("seats", []) if isinstance(s, dict))):
        raise ValueError("找不到该半庄或所选席位，请重新选择牌谱。")
    seen = set()
    for rd in game["rounds"]:
        if (rd["idx"] <= 0 or rd["idx"] in seen or rd["chang"] not in range(3)
                or rd["ju"] not in range(4) or rd["oya"] != rd["ju"]
                or not 0 <= rd["ben"] <= 100 or not 0 <= rd["liqibang"] <= 100
                or min(four_points(rd["scores_start"])) < 0
                or sum(rd["scores_start"]) + 1000 * rd["liqibang"] != 100000):
            raise ValueError("这份牌谱缺少标准四麻的开局点数或局号。")
        seen.add(rd["idx"])
    if not seen:
        raise ValueError("这份牌谱没有可读的小局。")
    # The newest local games usually have a verified POV ledger. A change
    # of seat must never reuse another player's action or evaluation.
    decisions = None
    if isinstance(req, Start) and entry.get("pov_seat") == req.seat:
        ledger = analysis_cache.get(entry, raw)
        if ledger and ledger.get("pov_seat") == req.seat and ledger.get("digest") == stamp:
            decisions = [r for r in ledger["decisions"] if r["round_idx"] == req.hand]
    return game, stamp, decisions


def _hand(game, idx):
    rd = next((r for r in game["rounds"] if r["idx"] == idx and _number(r) >= 6), None)
    if not rd:
        raise ValueError("请选择这场半庄中南二局及以后的小局。")
    return rd


def _label(rd):
    return review_paipu.round_label(rd["chang"], rd["ju"], rd["ben"])


def _opening(rd):
    # Do not send the event stream, winners, grade, subsequent scores or result.
    return dict(hand=rd["idx"], label=_label(rd), oya=rd["oya"], honba=rd["ben"],
                kyotaku=rd["liqibang"], scores=rd["scores_start"])


@router.post("/menu")
def menu(req: Source):
    with coach._errors():
        game, stamp, _ = _read(req)
        hands = [r for r in game["rounds"] if _number(r) >= 6]
        return dict(stamp=stamp, name=str(game["players"][req.seat]),
                    hands=[dict(hand=r["idx"], label=_label(r)) for r in hands],
                    opening=_opening(hands[0]) if hands else None)


@router.post("/opening")
def opening(req: Opening):
    with coach._errors():
        game, _, _ = _read(req)
        return _opening(_hand(game, req.hand))


def _snapshot(scores, seat):
    order = seats_by_rank(scores)
    rank = order.index(seat) + 1
    # Points above 4th when safe, points below 3rd when last. A zero can
    # represent either state, so the UI always shows rank alongside it.
    return dict(rank=rank, points=scores[seat], edge=scores[seat] - scores[order[2 if rank == 4 else 3]])


def _consecutive(rd, following):
    advance = _number(following) - _number(rd)
    return (following["idx"] == rd["idx"] + 1
            and (advance == 0 and following["ben"] == rd["ben"] + 1
                 or advance == 1 and following["ben"] in (0, rd["ben"] + 1)))


def _result(rd, seat):
    winners, loser = winning_seats(rd["hora_info"])
    if not winners:
        return "流局" if any(e["type"] == "ryukyoku" for e in rd["events"]) else "仅有点数"
    if seat in winners:
        return "自摸" if loser is None else "荣和"
    if seat == loser:
        return "放铳" if len(winners) == 1 else f"放铳 × {len(winners)}"
    return "他家自摸" if loser is None else "他家荣和"


def _trace(game, seat):
    rounds = game["rounds"]
    rows, marks = [], {}
    # Avoid inventing an East-1 fall for the starting North at a four-way tie.
    partial = _number(rounds[0]) != 1 or rounds[0]["ben"] != 0 or rounds[0]["idx"] != 1
    for i, rd in enumerate(rounds):
        before = _snapshot(rd["scores_start"], seat)
        if i + 1 < len(rounds):
            nxt = rounds[i + 1]
            end = nxt["scores_start"] if _consecutive(rd, nxt) else None
        else:
            end = game.get("final_scores")
        after = _snapshot(four_points(end), seat) if end is not None else None
        row = dict(hand=rd["idx"], label=_label(rd), practice=_number(rd) >= 6,
                   before=before, after=after, result=_result(rd, seat) if after else "局末缺失")
        rows.append(row)
        if not after:
            partial = True
            continue
        if after["rank"] == 4 and before["rank"] != 4:
            marks.setdefault("fall", rd["idx"])
            if row["practice"]:
                marks.setdefault("late_fall", rd["idx"])
        if after["edge"] < 0 <= before["edge"]:
            marks.setdefault("behind", rd["idx"])
        if before["edge"] > -8000 >= after["edge"]:
            marks.setdefault("wide", rd["idx"])
        if before["rank"] == 4 and after["rank"] < 4:
            marks.setdefault("recover", rd["idx"])
            if row["practice"]:
                marks.setdefault("late_recover", rd["idx"])
    # A hand can widen a deficit without changing rank. Select by movement
    # in the actual safety margin, never label the largest swing a mistake.
    late = [r for r in rows if r["practice"] and r["after"]]
    if late:
        pivot = min(late, key=lambda r: r["after"]["edge"] - r["before"]["edge"])
        if pivot["after"]["edge"] < pivot["before"]["edge"]:
            marks["swing"] = pivot["hand"]
    return dict(rows=rows, marks=marks, partial=partial)


@router.post("/trace")
def trace(req: Stamped):
    with coach._errors():
        game, _, _ = _read(req)
        return _trace(game, req.seat)


def _cards(bank, game, rd, seat, rival, rows=None):
    order = seats_by_rank(rd["scores_start"])
    if abs(order.index(seat) - order.index(rival)) != 1:
        raise ValueError("请选择该局开局时的相邻顺位。")
    if rows is None:
        rows = review_paipu._round_decisions(rd, (seat,), bank.model, game["game_mode"])[seat]
    # Prefer a live push/fold, declaration or call over a quiet discard.
    # Do not select on how the hand ended, the user's action or its grade.
    priority = {"riichi": 0, "pressure": 1, "call": 2, "discard": 3}
    options = [r for r in review_paipu.verified_decisions(rows) if r["topic"] in priority]
    options.sort(key=lambda r: (priority[r["topic"]], abs(r["turn"] - 9)))
    # Among a few live choices prefer a close alternative to an obvious
    # discard. A shift in Miai C's top move is possible but never required.
    candidates = []
    for row in options[:5]:
        try:
            puzzle = coach._position(bank, game, seat, row)
            coach._actual(puzzle, row)
            if len(puzzle["all_legal"]) < 2:
                continue
            margin = puzzle["all_legal"][1]["q_diff"]
            if is_near_best(margin):
                return score_variations.generate(bank, puzzle, count=3, rival=rival)
            candidates.append((margin, puzzle))
        except ValueError:
            continue
    for _, puzzle in sorted(candidates, key=lambda item: item[0]):
        try:
            return score_variations.generate(bank, puzzle, count=3, rival=rival)
        except ValueError:
            continue
    raise ValueError("这局未找到能保持牌姿和合法动作一致的三组点差。可转到逐巡重打，或换一局试试。")


@router.post("/start")
def start(req: Start):
    with coach._errors():
        game, _, rows = _read(req)
        rd = _hand(game, req.hand)
        with coach._building() as bank:
            cards = _cards(bank, game, rd, req.seat, req.rival, rows)
        scope = coach_records.digest("south", req.entry_id, req.seat)
        # Independent of the old final-hand variants, review and spaced tests.
        ticket = coach._issue("south", scope, cards, [])
        ticket["rival"] = (req.rival - req.seat) % 4
        return ticket
