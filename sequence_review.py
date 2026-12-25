"""One hand, one public decision at a time. Future events stay server-side."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import secrets
import threading
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictInt

import coach
from august_course import public_facts
from coach_records import digest
import paipu_store
import move_diagnosis
from mahjong_engine import MiaiModel
from move_scoring import SCORE_VERSION, verified_decisions
from replay_settlement import LEDGER_VERSION
from review_paipu import _round_decisions, load_paipu_bytes

router = APIRouter(prefix="/api/sequence")
_OPEN = ("chi", "pon", "daiminkan")
_WHO = ("自己", "下家", "对家", "上家")
_TTL = 2 * 60 * 60
_lock = threading.Lock()
_sessions = OrderedDict()
_LESSONS = Path(__file__).with_name("courses") / "sequence.json"


def _lessons():
    try:
        data = json.loads(_LESSONS.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return []
    # Optional teaching material must never make the library unreadable.
    return [item for item in (data if isinstance(data, list) else [])
            if isinstance(item, dict) and isinstance(item.get("source"), str)
            and type(item.get("pov")) is int and item["pov"] in range(4)
            and type(item.get("hand")) is int and isinstance(item.get("name"), str)
            and isinstance(item.get("notes"), list) and item["notes"]
            and all(isinstance(row, list) and len(row) == 4
                    and all(isinstance(value, str) for value in row) for row in item["notes"])]


def featured(entries):
    """Resolve local references without publishing IDs of absent games."""
    by_ref = {}
    for e in entries:
        uid = e.get("ms_uuid")
        if (isinstance(uid, str) and e.get("category") == "majsoul" and not e.get("converted")
                and e.get("source") == "majsoul" and e.get("ruleset") == "mjsoul"
                and e.get("score_version") == SCORE_VERSION and e.get("ledger_version") == LEDGER_VERSION
                and e.get("model_tag") == MiaiModel.tag):
            by_ref[hashlib.sha256(uid.encode()).hexdigest()[:16], e.get("pov_seat")] = e["id"]
    return [dict(entry_id=entry, seat=lesson["pov"], hand=lesson["hand"], name=lesson["name"])
            for lesson in _lessons() if (entry := by_ref.get((lesson["source"], lesson["pov"])))]


class Source(BaseModel):
    entry_id: str = Field(min_length=1, max_length=160)
    seat: StrictInt = Field(ge=0, le=3)


class Start(Source):
    hand: StrictInt = Field(ge=0, le=512)
    event: StrictInt | None = Field(default=None, ge=0, le=10000)
    stamp: str = Field(min_length=32, max_length=64)


class Answer(BaseModel):
    token: str = Field(min_length=16, max_length=96)
    step: StrictInt = Field(ge=0, le=3)
    pick: StrictInt = Field(ge=0, le=256)


def _read(req):
    entry, raw = paipu_store.load_entry_bytes(req.entry_id)
    if (entry.get("category") != "majsoul" or entry.get("source") != "majsoul"
            or entry.get("ruleset") != "mjsoul" or entry.get("model_tag") != MiaiModel.tag
            or entry.get("score_version") != SCORE_VERSION or entry.get("ledger_version") != LEDGER_VERSION):
        raise ValueError("请从雀魂牌谱详情用当前 Miai C 重新评分。")
    seat = next((s for s in entry["seats"] if s["seat"] == req.seat), None)
    if seat is None:
        raise ValueError("本谱缺少所选视角，请重新评分。")
    game = load_paipu_bytes(raw)
    if game.get("ruleset") != "mjsoul":
        raise ValueError("当前只支持雀魂四麻。")
    return game, seat, hashlib.sha256(raw).hexdigest()


@router.post("/hands")
def hands(req: Source):
    with coach._errors():
        game, seat, stamp = _read(req)
        # Include positive controls. No outcome, wall, errors or forced-action flags.
        return dict(stamp=stamp, name=seat.get("name", ""), hands=[
            dict(hand=rd["idx"], label=rd["label"]) for rd in game["rounds"]])


def _contexts(rd, pov, rows):
    """Capture statuses before each decision, including all three opponents."""
    opened = [0] * 4
    declared = [False] * 4
    cursor = 0
    contexts = []
    for row in rows:
        end = row["ev_idx"]
        for ev in rd["events"][cursor:end]:
            actor = ev.get("actor")
            if ev["type"] in _OPEN:
                opened[actor] += 1
            elif ev["type"] == "reach_accepted":
                declared[actor] = True
        cursor = end
        contexts.append(tuple((opened[(pov+i) % 4], declared[(pov+i) % 4]) for i in range(4)))
    return contexts


def _select(rows, contexts):
    """Last free choice + earliest large difference + pressure change + prior discard."""
    if not rows:
        return {}
    tags = {}
    def add(i, reason):
        tags.setdefault(i, []).append(reason)
    last = len(rows) - 1
    first = next((i for i, r in enumerate(rows) if r["is_bad"] and not r.get("pending_teacher")), None)
    if first is not None:
        add(first, "首次明显分歧")
    changes = []
    prev = ((0, False),) * 3
    for i, status in enumerate(contexts):
        opponents = status[1:]
        if opponents != prev:
            escalated = any((b[1] and not a[1]) or b[0] > a[0] >= 1 for a, b in zip(prev, opponents))
            changes.append((escalated, i))
        prev = opponents
    if changes:
        high, i = max(changes)
        add(i, "威胁变化" if high else "对手开门后")
    if last:
        # Include the preceding independent discard even when there were pass
        # prompts in between. This catches changes of danger across draws.
        prior = next((i for i in range(last-1, -1, -1)
                      if rows[i]["kind"] in ("dahai", "reach")), last-1)
        if prior not in tags:
            add(prior, "前一次判断")
    add(last, "最后自由选择")
    if changes and len(tags) < 4:
        # A new meld may first offer a reaction. Also review the first discard
        # under that pressure if it is distinct from the call and the endpoint.
        _, change = max(changes)
        if rows[change]["topic"] == "call":
            j = next((i for i in range(change+1, last) if rows[i]["topic"] == "pressure"), None)
            if j is not None and j not in tags:
                add(j, "受压后切牌")
    return dict(sorted(tags.items()))


def _unit(row, context, board, mode):
    opponents = context[1:]
    if row["topic"] == "riichi":
        return "riichi"
    if row["topic"] == "call" and not context[0][0]:
        return "call"
    if row["topic"] == "pressure":
        if context[0][0]:
            return "open"
        if any(reach for _, reach in opponents):
            return "guard"
        if any(n >= 2 for n, _ in opponents):
            return "threat"
    if (mode == "4p-red-half" and board["seat_ranks"][0] in (3, 4)
            and board["round_label"].startswith(("南3", "南4"))):
        return "place"
    return None


def _outcome(rd, pov, rows):
    winners = [ev for ev in rd["events"] if ev["type"] == "hora"]
    names = lambda seq: "、".join(_WHO[(ev["actor"]-pov) % 4] for ev in seq)
    lost = [ev for ev in winners if ev["target"] == pov and ev["actor"] != pov]
    if lost:
        label = "放铳给" + names(lost)
    elif winners:
        label = names(winners) + ("自摸" if winners[0]["actor"] == winners[0]["target"] else "荣和")
    else:
        label = "流局 / 中途流局"
    bad = sum(bool(r["is_bad"]) for r in rows if not r.get("pending_teacher"))
    last = rows[-1]
    if last.get("pending_teacher"):
        note = "最后一手翻宝牌时点待核，这一手暂不计入分歧统计。"
    elif not bad:
        note = "已核对的选择没有明显分歧。保留当时合理的选择，不因结算改变判断。"
    elif not last["is_bad"]:
        note = ("末次选择符合模型首选。" if last["is_match"] else "末次选择没有明显分歧。")
        note += "回看更早的判断，无法据此断定改变一手就能改变结算。"
    else:
        note = "最后一次自由选择有明显分歧。对照当时可见信息，再检查此前是否已有更好的路线。"
    forced = any(e["type"] == "dahai" and e.get("actor") == pov
                 for e in rd["events"][last["ev_idx"] + (2 if last["kind"] == "reach" else 1):])
    return dict(label=label, net=rd["deltas"][pov], bad=bad, decisions=len(rows),
                note=note, later_discards=forced,
                wall="recorded" if rd.get("paishan") else "reconstructed")


@dataclass
class Ticket:
    cards: list
    outcome: dict
    until: float = field(default_factory=lambda: time.monotonic() + _TTL)
    picks: list = field(default_factory=list)


def _prune():
    now = time.monotonic()
    for key in list(_sessions):
        if _sessions[key].until <= now:
            del _sessions[key]


def _step(token, ticket, step):
    return dict(token=token, step=step, total=len(ticket.cards),
                question=ticket.cards[step]["public"])


def _build(bank, game, rd, pov, event=None, turns=None):
    rows = verified_decisions(_round_decisions(rd, (pov,), bank.model, game["game_mode"])[pov])
    if not rows:
        raise ValueError("这一局没有可自主选择的动作，请换一局。")
    contexts = _contexts(rd, pov, rows)
    cards = []
    notes = {(h, a, b): note for lesson in _lessons() for h, a, b, note in lesson["notes"]}
    import training_model as teacher
    turns=turns or {}
    original=rows
    rows=[teacher.decision(r,turns.get((rd["idx"],r["ev_idx"]))) for r in original] if turns else original
    selection = _select(rows, contexts)
    if event is not None:
        selection = {i: ["指定选择"] for i, row in enumerate(rows) if row["ev_idx"] == event}
        if len(selection) != 1:
            raise ValueError("找不到这一手，请刷新逐巡明细。")
    for i, reasons in selection.items():
        row = rows[i]
        pz = coach._position(bank, game, pov, row)
        actual = coach._actual(pz, row)
        public, keys = coach._blind(pz)
        public["turn"] = row["turn"]
        # Keep no game, hidden hands, replay steps, or wall in the session.
        diagnoses = move_diagnosis.diagnoses(pz)
        if not diagnoses or len(keys) != len(set(keys)) or str(actual) not in diagnoses:
            raise ValueError("未能完整还原本巡合法动作，请检查原谱。")
        if bool(row.get("primary"))==bool(pz.get("primary")) and row["is_bad"] != (diagnoses[str(actual)]["grade"] == "bad"):
            raise ValueError("原局与重打的评分不一致，请核对牌谱。")
        note = notes.get((digest(pz["board"])[:20], row["actual_label"], row["best_label"]))
        unit = _unit(row, contexts[i], pz["board"], game["game_mode"])
        cards.append(dict(public=public, keys=keys, actual=actual, event=row["ev_idx"], reasons=reasons, note=note,
                          primary=pz.get("primary"),teacher_notice=pz.get("teacher_notice"),
                          context=contexts[i], lens=pz.get("lens"), diagnoses=diagnoses, all_legal=pz["all_legal"],
                          unit=unit, facts=public_facts(pz, unit)))
    return Ticket(cards, _outcome(rd, pov, rows))


@router.post("/start")
def start(req: Start):
    with coach._errors():
        game, _, stamp = _read(req)
        if stamp != req.stamp:
            raise ValueError("所选牌谱已改变，请重新打开连续复盘。")
        rd = next((r for r in game["rounds"] if r["idx"] == req.hand), None)
        if rd is None:
            raise ValueError("找不到所选小局。")
        with coach._building() as bank:
            import training_model as teacher
            entry,_=paipu_store.load_entry_bytes(req.entry_id)
            turns=teacher.archive(entry,stamp) if req.seat==entry.get("pov_seat") else {}
            ticket = _build(bank, game, rd, req.seat, req.event, **({"turns":turns} if turns else {}))
        if turns:
            for card in ticket.cards:
                if card.get("lens"):
                    card["lens"]["source"]=dict(entry=req.entry_id,digest=stamp,hand=req.hand,event=card["event"])
        token = secrets.token_urlsafe(32)
        with _lock:
            _prune()
            _sessions[token] = ticket
            while len(_sessions) > 48:
                _sessions.popitem(last=False)
        return _step(token, ticket, 0)


def _review(ticket):
    results = []
    for card, pick in zip(ticket.cards, ticket.picks, strict=True):
        chosen = card["keys"][pick]
        why = card["diagnoses"][str(chosen)]
        result = {k: card[k] for k in ("actual", "context", "reasons", "unit", "diagnoses", "all_legal", "note", "facts")}
        if card.get("lens"):
            result["lens"]=card["lens"]
        results.append(dict(result, chosen=chosen, grade=why["grade"], gap=why["gap"],
                            primary=card.get("primary"),teacher_notice=card.get("teacher_notice")))
    return dict(results=results, outcome=ticket.outcome)


@router.post("/answer")
def answer(req: Answer):
    with coach._errors(), _lock:
        _prune()
        ticket = _sessions.get(req.token)
        if not ticket:
            raise HTTPException(410, "本次复盘已过期，请重新选择小局。")
        if req.step > len(ticket.picks) or req.step >= len(ticket.cards):
            raise ValueError("请按实战顺序逐题作答。")
        if not 0 <= req.pick < len(ticket.cards[req.step]["keys"]):
            raise ValueError("请选择本巡合法的动作。")
        if req.step == len(ticket.picks):
            ticket.picks.append(req.pick)
        elif ticket.picks[req.step] != req.pick:
            raise ValueError("本巡已经确认，不能在看到后续牌面后修改。")
        # Idempotent retries after a lost response. Never disclose later steps.
        if req.step + 1 < len(ticket.cards):
            return _step(req.token, ticket, req.step+1)
        return _review(ticket)
