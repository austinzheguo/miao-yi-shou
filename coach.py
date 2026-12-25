"""Miai C personal diagnosis, unseen questions and controlled score variations.

An entire set is graded together. The UI cannot learn an earlier block's answer
from ranks, cached evaluations or rollout results while choosing a later move.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from itertools import zip_longest
import logging
import secrets
import sqlite3
import threading
import time
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictBool, StrictInt

import analysis_cache
import august_course
import jade_course
import jade_lesson
import adaptive_plan
import coach_records as records
import paipu_store
import move_diagnosis
import similar_drills
import study_progress
from majsoul_bridge import build_majsoul_replay_spec
from mahjong_engine import MiaiModel
from move_scoring import SCORE_VERSION, verified_decisions
from rollout_control import ROLLOUTS
from puzzle_gen import get_puzzle_bank
from replay_settlement import LEDGER_VERSION
from review_paipu import load_paipu_bytes

router = APIRouter(prefix="/api/coach")
logger = logging.getLogger(__name__)
_generation = threading.Lock()
_yield_preparation = threading.Event()
_ticket_lock = threading.Lock()
_sessions = OrderedDict()
_profiles = OrderedDict()
_recent = OrderedDict()
_TTL = 7200
_DRAFT_TTL = 600


class Profile(BaseModel):
    entry_id: str = Field(min_length=1, max_length=160)


class Profiles(BaseModel):
    entry_ids: list[str] = Field(min_length=1, max_length=256)


class Start(BaseModel):
    mode: Literal["similar", "variation", "check"]
    entry_id: str | None = None
    key: str | None = None
    puzzle_id: str | None = None
    action_idx: StrictInt | None = None
    action_label: str | None = None
    focus: str | None = None


class DraftKey(BaseModel):
    token: str = Field(min_length=16, max_length=128)
    nonce: str = Field(min_length=16, max_length=64)


class Prepare(DraftKey):
    params: Start


@dataclass
class _Draft:
    """One optional, unissued next set owned by a submitted session."""
    req: Prepare
    until: float
    signature: str = ""
    scope: str = ""
    hand: int | None = None
    questions: tuple | None = None


import reasoning


class Thinking(BaseModel):
    reach: StrictInt | None = None
    plain: StrictInt | None = None
    method: StrictInt | None = None
    cut: str | None = Field(None, pattern=r"^([1-9][mps]|5[mps]r|[ESWNPFC])$")
    safe: str | None = Field(None, pattern=r"^(none|[1-9][mps]|5[mps]r|[ESWNPFC])$")
    rivals: StrictInt | None = Field(None, ge=0, le=14)
    shape: StrictInt | None = Field(None, ge=0, le=3)
    dama: Literal["break","all","some","no","dead"] | None = None
    swing: Literal["ahead","tie","behind"] | None = None
    intent: Literal["push","fold","turn"] | None = None
    role: Literal["value","simple","flush","other"] | None = None
    aim: Literal["win","tempo","safe","place"] | None = None


class Submit(BaseModel):
    thinking: list[Thinking | None] | None = Field(None, max_length=4)
    token: str = Field(min_length=16, max_length=128)
    picks: list[StrictInt] = Field(min_length=1, max_length=4)
    postpone: StrictBool = False
    marked: list[StrictBool] | None = Field(None, max_length=4)
    reasons: list[str] | None = Field(None, max_length=4)


@contextmanager
def _errors():
    try:
        yield
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(404, "原谱已移除，请重新选择牌谱。") from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(503, "本机训练记录暂时无法读写，请检查可用空间与文件权限后重试。") from exc
    except records.DelayConfirmation as exc:
        raise HTTPException(428, str(exc)) from exc
    except records.TestSuperseded as exc:
        raise HTTPException(410, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc) or "请换一道题再试。") from exc
    except Exception as exc:
        logger.exception("Unable to prepare local Miai C exercise")
        raise HTTPException(500, "未能完成训练，请重试或更换局面。") from exc


@contextmanager
def _building(*, wait=3):
    if wait:
        _yield_preparation.set()
    if not _generation.acquire(timeout=wait):
        if not wait:
            yield None
            return
        raise HTTPException(409, "Miai C 正在准备另一组训练，请稍后再试。")
    try:
        if not wait:
            _yield_preparation.clear()
        bank = get_puzzle_bank()
        # A pending foreground analysis cannot finish under a background
        # pause. Leave immediately and let the client retry while reviewing.
        if not wait and bank.foreground_busy():
            yield None
            return
        with bank.pause_background():
            yield bank
    finally:
        _generation.release()


def _read(entry_id):
    entry, raw = paipu_store.load_entry_bytes(entry_id)
    pov = entry.get("pov_seat")
    if (entry.get("category") != "majsoul" or entry.get("source") != "majsoul"
            or entry.get("ruleset") != "mjsoul" or entry.get("model_tag") != MiaiModel.tag
            or entry.get("score_version") != SCORE_VERSION or entry.get("ledger_version") != LEDGER_VERSION
            or type(pov) is not int or pov not in range(4)):
        raise ValueError("请选择已用当前 Miai C 评分的雀魂四麻牌谱。")
    seat = next((s for s in entry["seats"] if isinstance(s, dict) and s.get("seat") == pov), None)
    if not seat or not isinstance(seat.get("bads"), list):
        raise ValueError("默认视角记录不完整，请重新评分。")
    return entry, raw, seat, records.digest(entry_id, pov)


def _position(bank, game, pov, row):
    spec = build_majsoul_replay_spec(game, row["round_idx"], row["ev_idx"], pov,
                                     game_mode=game["game_mode"])
    puzzle = bank.build_puzzle_from_replay(
        **{k: spec[k] for k in ("seed", "game_mode", "pov_seat", "steps", "init_state", "ruleset")},
        max_choices=0, defer_analysis=True, original_cut=spec.get("original_cut"),
        **({"cached_turn":dict(options=row["options"],best=0)} if row.get("options") else {}),
        must_include_idx=row["actual_idx"], must_include_label=row["actual_label"])
    # Replay turns advance after chi/pon, unlike a count of personal draws.
    if type(row.get("turn")) is int:
        puzzle["turn"] = row["turn"]
    return puzzle


def _actual(pz, row):
    actual = next((o for o in pz["all_legal"] if o.get("is_actual")), None)
    if not actual or actual["label"] != row["actual_label"] or pz["ranked"][0]["label"] != row["best_label"]:
        raise ValueError("候选已改变，请回到牌谱详情重新评分。")
    return actual["action_idx"]


def _signature(entry, raw):
    return records.digest(hashlib.sha256(raw).hexdigest(), entry,
                          analysis_cache.VERSION, analysis_cache.DIAGNOSIS)


def _diagnosis(bank, entry, raw, errors, late):
    data = analysis_cache.get(entry, raw, kind=analysis_cache.DIAGNOSIS)
    if data is not None:
        return data
    # Only a mistake needs the full set of concrete alternatives and tile
    # efficiency. Never repeat the entire match just to classify mistakes.
    game = load_paipu_bytes(raw) if errors else None
    items = []
    for key, row in errors.items():
        pz = _position(bank, game, entry["pov_seat"], row)
        why = move_diagnosis.diagnose(pz, _actual(pz, row))
        if not why or why["grade"] != "bad":
            raise ValueError("原局恶手无法复核，请在详情重新评分。")
        items.append(dict(key=key, code=why["code"], label=why["label"], topic=why["topic"],
                          gap=why["gap"], hand=row["round_idx"]))
    result = dict(items=items, late=len(late), late_hands=len({d["round_idx"] for d in late}))
    analysis_cache.store_profile(entry, raw, result)
    return result


def _profile(bank, entry, raw, seat):
    signature = _signature(entry, raw)
    if signature in _profiles:
        _profiles.move_to_end(signature)
        return _profiles[signature]
    pov = entry["pov_seat"]
    decisions = verified_decisions(analysis_cache.analyze(entry, raw, bank.model)["decisions"])
    errors, late = {}, []
    for d in decisions:
        if d["avoid_four"]:
            late.append(d)
        if d["is_bad"]:
            bad = dict(d, actual=d["actual_label"], best=d["best_label"])
            errors[study_progress.key_for(entry, pov, bad)] = d
    archived = {study_progress.key_for(entry, pov, b) for b in seat["bads"]}
    if archived != set(errors) or len(archived) != len(seat["bads"]) or len(decisions) != seat.get("decisions"):
        raise ValueError("原局选择或错题数量有变化，请在牌谱详情重新评分。")
    result = _diagnosis(bank, entry, raw, errors, late)
    _profiles[signature] = (result, errors, late)
    while len(_profiles) > 64:
        _profiles.popitem(last=False)
    return _profiles[signature]


def _with_progress(data, scope):
    return dict(data, stats=records.stats([scope]), due=records.due(scope))


@router.post("/profiles")
def profiles(req: Profiles):
    """Batch warm reads without the model or generation lock. Cold matches
    are processed individually via /profile so the UI can stop between them."""
    with _errors():
        if any(not eid or len(eid) > 160 for eid in req.entry_ids):
            raise ValueError("请重新选择牌谱。")
        selected = set(req.entry_ids)
        entries = [entry for entry in paipu_store.list_entries("majsoul") if entry["id"] in selected]
        ready = analysis_cache.get_many(entries, kind=analysis_cache.DIAGNOSIS)
        result = []
        for entry in entries:
            eid = entry["id"]
            if eid in ready:
                scope = records.digest(eid, entry["pov_seat"])
                result.append(dict(_with_progress(ready[eid], scope), entry_id=eid))
        return dict(profiles=result)


@router.post("/profile")
def profile(req: Profile):
    with _errors():
        entry, raw, seat, scope = _read(req.entry_id)
        data = analysis_cache.get(entry, raw, kind=analysis_cache.DIAGNOSIS)
        if data is None:
            with _building() as bank:
                data, _, _ = _profile(bank, entry, raw, seat)
        return _with_progress(data, scope)


def _source(bank, req, draft=None):
    if req.entry_id:
        entry, raw, seat, scope = _read(req.entry_id)
        if draft is not None:
            draft.signature = _signature(entry, raw)
        _, errors, late = _profile(bank, entry, raw, seat)
        game = load_paipu_bytes(raw)
        if req.key:
            row = errors.get(req.key)
            if not row:
                raise ValueError("这道错题已变化，请刷新复习列表。")
            pz = _position(bank, game, entry["pov_seat"], row)
            actual = _actual(pz, row)
            if req.mode == "check":
                # A repeat attempt can expose a different mistake from the recorded move.
                # Reconstruct the targeted skill from the verified hand, never trust a
                # client-supplied alternative or reuse the original error by default.
                for idx, why in move_diagnosis.diagnoses(pz).items():
                    if why["code"] == req.focus and why["grade"] != "ok":
                        return pz, int(idx), scope
                raise ValueError("原题已无法还原这个训练方向，请重新选择。")
            if req.action_idx is not None:
                if not any(o["action_idx"] == req.action_idx and o["label"] == req.action_label
                           for o in pz["all_legal"]):
                    raise ValueError("本次选择与重建的局面不符，请刷新牌谱。")
                return pz, req.action_idx, scope
            return pz, actual, scope
        if req.mode != "variation" or not late:
            raise ValueError("这场没有可用的末局三四位决策，请更换场次。")
        # Sample hands first: a long sequence of discards isn't many independent cases.
        hands = {}
        for row in late:
            hands.setdefault(row["round_idx"], []).append(row)
        order = list(hands)
        secrets.SystemRandom().shuffle(order)
        order.sort(key=lambda n: n == _recent.get(scope))
        for n in order:
            secrets.SystemRandom().shuffle(hands[n])

        def sources():
            # One try from every hand before the next turn of the first.
            for wave in zip_longest(*(hands[n] for n in order)):
                for row in wave:
                    if row is not None:
                        yield row["round_idx"], row

        return (game, entry["pov_seat"], sources()), None, scope
    if not req.puzzle_id:
        raise ValueError("请先选择一道题。")
    with bank.lock:
        pz = bank._job_metas.get(req.puzzle_id, {}).get("coach_source")
    if not pz:
        raise ValueError("本题缓存已过期，可在个人复习中重新选题。")
    if pz["replay"].get("ruleset") != "mjsoul":
        raise ValueError("专项训练目前使用雀魂四麻规则。")
    if draft is not None:
        draft.signature = records.digest(pz["board"], pz["all_legal"])
    return pz, req.action_idx, ""


def _remember_hand(scope, hand):
    _recent[scope] = hand
    _recent.move_to_end(scope)
    if len(_recent) > 128:
        _recent.popitem(last=False)


def _questions(bank, req, source, choice, scope, *, draft=None, cancel_check=None):
    if req.mode in ("similar", "check"):
        why = move_diagnosis.diagnose(source, choice)
        if not why or why["grade"] == "ok":
            raise ValueError("请选择有明确改进空间的候选来定向练习。")
        if req.mode == "check" and (not scope or req.focus != why["code"] or
                                    dict(key=req.key, code=req.focus) not in records.due(scope)):
            raise ValueError("这个训练方向今天没有待测项目，请返回实战诊断刷新。")
        used = records.seen(include_deals=True) | {similar_drills.fingerprint(source)}
        cards = similar_drills.generate(bank, source, why, count=2, exclude=used,
                                        cancel_check=cancel_check)
        if req.mode == "check":
            cards = [p for p in cards if p["similar"]["exact"]]
            if not cards:
                raise ValueError("未匹配到待测的具体判断，已保留盲测机会。可稍后重抽。")
        if not cards:
            raise ValueError("这次没有抽到足够相似的新局面，请再抽一次或更换训练方向。")
        fingerprints = [similar_drills.fingerprint(p) for p in cards]
        if used.intersection(fingerprints) or len(set(fingerprints)) != len(fingerprints):
            raise ValueError("新题和已见牌姿重复，请重试。")
        return cards, fingerprints
    import score_variations
    if isinstance(source, dict):
        return score_variations.generate(bank, source, count=3), []
    failure = "当前场次没有合适的变式，请换场重试。"
    game, pov, sources = source
    for i, (hand, row) in enumerate(sources):
        if cancel_check and cancel_check():
            raise ValueError("已停止预备下一组。")
        try:
            seed = _position(bank, game, pov, row)
            cards = score_variations.generate(bank, seed, count=3)
        except ValueError as exc:
            failure = str(exc)
            if i >= 5:
                break
        else:
            if draft is None:
                _remember_hand(scope, hand)
            else:
                draft.hand = hand
            return cards, []
    raise ValueError(failure)


def _blind(pz):
    # The board is rotated public information plus one's own hand. Do not include
    # the replay (contains the wall), internal action IDs, ratings or selection tags.
    allowed = ("mjai_type", "label", "pai", "consumed")
    moves = sorted(pz["all_legal"], key=lambda o: (o["mjai_type"], o["label"], o.get("pai") or ""))
    public = {k: pz[k] for k in ("board", "turn", "shanten", "waits", "at_furiten")}
    public["game_mode"] = pz["replay"]["game_mode"]
    public["actions"] = [{k: o.get(k) for k in allowed} for o in moves]
    return public, [o["action_idx"] for o in moves]


def _prune():
    now = time.monotonic()
    for token in list(_sessions):
        session = _sessions[token]
        if session["until"] <= now:
            del _sessions[token]
        elif session.get("draft") and session["draft"].until <= now:
            del session["draft"]


def _issue(mode, scope, cards, fingerprints, anchor="", *, archive=False):
    public, keys = zip(*(_blind(pz) for pz in cards), strict=True)
    for q in public:
        reasoning.prompts(q)
    if fingerprints:
        # A second seat, adjacent turn or changed score from one generated
        # deal is not a fresh hand. Reserve both keys in a single transaction.
        deals = {similar_drills.deal_key(pz) for pz in cards}
        records.reserve([*fingerprints, *deals])
    token = secrets.token_urlsafe(32)
    with _ticket_lock:
        _prune()
        _sessions[token] = dict(cards=cards, keys=keys, mode=mode, scope=scope, anchor=anchor,
                                until=time.monotonic()+_TTL, **(dict(archive=True,submitted=True) if archive else {}))
        while len(_sessions) > 64:
            _sessions.popitem(last=False)
    return dict(token=token, mode=mode, questions=public)


class AugustStart(BaseModel):
    unit: str = Field(min_length=1, max_length=24)
    review: bool = False
    postpone: StrictBool = False


class JadeStart(BaseModel):
    kind: Literal["plan", "read", "extra", "review", "focus"]
    step: StrictInt = Field(default=0, ge=0, le=28)
    topic: Literal["A","B","C","guard","riichi","threat","call","open","place","mix"] | None = None


@router.post("/jade")
def jade_catalog():
    with _errors():
        schedule = adaptive_plan.for_training()
        import review_queue
        try:
            daily=review_queue.daily(schedule)
        except (OSError,ValueError,KeyError):
            daily={"error":"复习记录暂不可读，原训练计划仍可继续。"}
        result=jade_course.catalog(schedule.library, schedule.rows, schedule)
        result["daily"]=daily
        return result


def _jade_result(pz, chosen, marked, reason):
    why = move_diagnosis.diagnose(pz, chosen)
    if not why:
        raise ValueError("找不到该次选择，请刷新计划后重新开始。")
    lens=pz.get("lens") or {}
    return dict(all_legal=pz["all_legal"], diagnoses=pz["diagnoses"], chosen=chosen,
                lens=lens,cue=lens.get("tags",{}).get(str(chosen)) if why["grade"]!="ok" else None,
                **{k:pz[k] for k in ("primary","teacher_version","teacher_notice") if k in pz},
                gap=why["gap"], grade=why["grade"], marked=marked, reason=reason,
                jade=jade_lesson.lesson(pz, chosen))


@router.post("/jade/start")
def jade_start(req: JadeStart):
    with _errors():
        schedule = adaptive_plan.for_training()
        library, rows = schedule.library, schedule.rows
        ids, saved, title, guide = jade_course.select(req, library, rows, schedule)
        with _building() as bank:
            cards = jade_course.build(bank, ids, library, rows, position=_position, actual=_actual,
                                      saved=saved, cards=schedule.cards)
        step = req.step if req.kind in ("plan", "read") else 0
        if req.kind=="plan":
            schedule.freeze(step)
        data = _issue("jade", jade_course.SCOPE, cards, [], anchor=step, archive=bool(saved))
        for q, p in zip(data["questions"], cards, strict=True):
            q["recent"] = p["_jade"]["trace"][-6:]
        if saved:
            data["results"] = [_jade_result(p, r["chosen"], bool(r["marked"]), r["reason"])
                               for p, r in zip(cards, saved, strict=True)]
            # Reconstruct the original picks, retaining their actual grades separately.
            for old,new in zip(saved,data["results"],strict=True):
                new.update(original_grade=old["grade"],original_gap=old["gap"])
                if old.get("reasoning"):
                    new["reasoning"]=old["reasoning"]
            data["picks"] = [_blind(p)[1].index(r["chosen"]) for p,r in zip(cards,saved,strict=True)]
        return dict(data, title=title, guide=guide)


class AugustTransfer(BaseModel):
    unit: str | None = Field(default=None, min_length=1, max_length=24)
    check: StrictBool = False
    postpone: StrictBool = False


@router.post("/august")
def august_catalog():
    with _errors():
        return august_course.catalog()


@router.post("/august/start")
def august_start(req: AugustStart):
    with _errors():
        if not req.postpone and req.unit in records.course_due(august_course.SCOPE):
            raise records.DelayConfirmation()
        unit, selection = august_course.select(req.unit, req.review)
        with _building() as bank:
            cards = august_course.build(bank, unit, selection, read=_read, position=_position, actual=_actual)
        return dict(_issue("august", august_course.SCOPE, cards, []),
                    title=unit["title"], guide=unit["guide"])


@router.post("/august/transfer")
def august_transfer(req: AugustTransfer):
    with _errors(), _building() as bank:
        if not req.check and not req.postpone and req.unit in records.course_due(august_course.SCOPE):
            raise records.DelayConfirmation()
        unit, anchor, blocked = august_course.transfer_context(req.unit, req.check, read=_read)
        cards = similar_drills.course_set(bank, unit["id"], blocked)
        if len(cards) != 2:
            raise ValueError("本次未找到两道严格匹配的陌生题，未记成绩，待测资格保留。请稍后再抽一次。")
        fingerprints = [similar_drills.fingerprint(pz) for pz in cards]
        deals = [similar_drills.deal_key(pz) for pz in cards]
        if len(set(fingerprints + deals)) != 4 or blocked.intersection(fingerprints + deals):
            raise ValueError("题目与已见手牌或同一局重复，未记成绩。请重新抽题。")
        for pz in cards:
            august_course.attach_transfer(pz, unit)
        mode = "august_check" if req.check else "august_fresh"
        return _issue(mode, august_course.SCOPE, cards, fingerprints, anchor)


@router.post("/start")
def start(req: Start):
    with _errors(), _building() as bank:
        if req.entry_id and req.puzzle_id:
            raise ValueError("请只选择一个训练来源。")
        source, choice, scope = _source(bank, req)
        cards, fingerprints = _questions(bank, req, source, choice, scope)
        return _issue(req.mode, scope, cards, fingerprints, req.key if scope and req.key else "")


@router.post("/prepare")
def prepare(req: Prepare):
    """Opt in after submission. Never send a question or reserve a fingerprint here."""
    params = req.params
    with _errors(), _building(wait=0) as bank:
        with _ticket_lock:
            _prune()
            session = _sessions.get(req.token)
            if not session or not session.get("submitted") or session["mode"] != params.mode:
                raise HTTPException(409, "请先完成当前专项练习。")
            if params.mode == "check" or bool(params.entry_id) == bool(params.puzzle_id):
                raise HTTPException(409, "这个来源不支持预备练习。")
            if session.get("draft") or req.nonce == session.get("discarded"):
                raise HTTPException(409, "已有预备题，或本次请求已取消。")
            if bank is None:
                return {"ready": False, "busy": True}
            draft = session["draft"] = _Draft(req, time.monotonic() + _DRAFT_TTL)

        def cancelled():
            with _ticket_lock:
                if _sessions.get(req.token, {}).get("draft") is not draft:
                    return True
            return (_yield_preparation.is_set() or bank.foreground_busy(own_pause=True)
                    or time.monotonic() >= min(session["until"], draft.until))

        try:
            if cancelled():
                return {"ready": False, "busy": True}
            source, choice, draft.scope = _source(bank, params, draft)
            if cancelled():
                raise ValueError("已停止预备下一组。")
            questions = _questions(bank, params, source, choice, draft.scope,
                                   draft=draft, cancel_check=cancelled)
            if cancelled():
                raise ValueError("已停止预备下一组。")
            with _ticket_lock:
                if session.get("draft") is not draft:
                    raise ValueError("已取消预备。")
                draft.questions = questions
                draft.until = time.monotonic() + _DRAFT_TTL
            return {"ready": True, "expires_in": _DRAFT_TTL}
        finally:
            with _ticket_lock:
                if draft.questions is None and session.get("draft") is draft:
                    del session["draft"]


@router.post("/discard")
def discard(req: DraftKey):
    """A closing page may arrive before the corresponding prepare request."""
    with _ticket_lock:
        _prune()
        session = _sessions.get(req.token)
        if session:
            session["discarded"] = req.nonce
            if session.get("draft") and session["draft"].req.nonce == req.nonce:
                del session["draft"]
    return {"ok": True}


@router.post("/claim")
def claim(req: Prepare):
    """Only an explicit 'again' may turn a ready draft into a blind exercise."""
    with _errors(), _building() as bank:
        with _ticket_lock:
            _prune()
            session = _sessions.get(req.token)
            draft = session and session.get("draft")
            if not draft or draft.req != req or draft.questions is None:
                raise HTTPException(410, "预备题已失效。")
            del session["draft"]
        params = req.params
        if params.entry_id:
            entry, raw, _, scope = _read(params.entry_id)
            fresh = scope == draft.scope and _signature(entry, raw) == draft.signature
        else:
            pz, _, _ = _source(bank, params)
            fresh = records.digest(pz["board"], pz["all_legal"]) == draft.signature
        if not fresh:
            raise HTTPException(410, "题目来源已更新。")
        cards, fingerprints = draft.questions
        if fingerprints and records.seen(include_deals=True).intersection(
                fingerprints + [similar_drills.deal_key(pz) for pz in cards]):
            raise HTTPException(410, "预备题已在其他练习中展示。")
        issued = _issue(params.mode, draft.scope, cards, fingerprints, params.key if draft.scope and params.key else "")
        if draft.hand is not None:
            _remember_hand(draft.scope, draft.hand)
        return issued


@router.post("/submit")
def submit(req: Submit):
    with _errors():
        with _ticket_lock:
            _prune()
            session = _sessions.get(req.token)
        if not session:
            raise HTTPException(410, "本组已过期，请回到训练页重新出题。")
        if session.get("archive"):
            raise ValueError("回看不计入作答，请另外开始练习。")
        if len(req.picks) != len(session["cards"]):
            raise ValueError("请完成整组后再交卷。")
        if req.thinking is not None and len(req.thinking)!=len(req.picks):
            raise ValueError("分步记录与题数不一致。")
        def evaluate(result,pz,ids,pos):
            if req.thinking and req.thinking[pos]:
                ans=req.thinking[pos].model_dump(exclude_none=True)
                review=reasoning.explain(pz,ids,ans,result["chosen"])
                if review:
                    result["reasoning"]=review
        if session["mode"] == "jade":
            n = len(req.picks)
            marks = req.marked if req.marked is not None else [False]*n
            notes = req.reasons if req.reasons is not None else [""]*n
            if len(marks)!=n or len(notes)!=n or any(len(v)>120 for v in notes):
                raise ValueError("请核对题数，每题理由限 120 字。")
            graded = []
            for i, (pick, ids, pz) in enumerate(zip(req.picks, session["keys"], session["cards"], strict=True)):
                if not 0 <= pick < len(ids):
                    raise ValueError("答案不在合法动作列表内。")
                graded.append(_jade_result(pz, ids[pick], marks[i], notes[i]))
                evaluate(graded[-1],pz,ids,i)
            extra=[p["_jade"]["ref"] for p in session["cards"] if p["_jade"]["ref"].get("practice")]
            jade_course.save(req.token, session["anchor"], graded, marks, notes, **({"extra":extra} if extra else {}))
            import review_queue
            review_queue.credit(session["cards"],graded)
            with _ticket_lock:
                session["submitted"] = True
            return dict(results=graded)
        results, rows = [], []
        for pick, ids, pz in zip(req.picks, session["keys"], session["cards"], strict=True):
            if not 0 <= pick < len(ids):
                raise ValueError("答案不在合法动作列表内。")
            why = move_diagnosis.diagnose(pz, ids[pick])
            if not why:
                raise ValueError("题目缺少完整的合法选择。")
            result = {k: pz[k] for k in ("all_legal", "diagnoses", "lens", "similar", "variation","primary","teacher_notice","teacher_version") if k in pz}
            if session["mode"] == "pair":
                result["pair"] = pz["pair"]
            result.update(chosen=ids[pick], grade=why["grade"], gap=why["gap"])
            evaluate(result,pz,ids,len(results))
            results.append(result)
            if session["mode"] == "august":
                result["lesson"] = august_course.lesson(pz, ids[pick], why)
                rows.append(dict(topic=why["topic"], focus=pz["_course"]["unit"], level=pz["_course"]["key"],
                                 grade=why["grade"], gap=why["gap"]))
                continue
            if session["mode"] in ("august_fresh", "august_check"):
                result["transfer"] = august_course.transfer_lesson(pz)
                rows.append(dict(topic=why["topic"], focus=pz["_course"]["unit"], level="strict",
                                 grade=why["grade"], gap=why["gap"]))
                continue
            match = pz.get("similar", {})
            # Fallback exercises count towards broad practice only. They never
            # create or consume a follow-up for a skill they did not test.
            focus = match["code"] if match.get("exact") else ""
            rows.append(dict(topic=why["topic"], focus=focus, level=match.get("level", ""),
                             grade=why["grade"], gap=why["gap"]))
        for row,result in zip(rows,results,strict=True):
            if result.get("primary"):
                row.update(primary=result["primary"],teacher_version=result["teacher_version"])
        records.commit(req.token, session["mode"], session["scope"], rows, req.picks,
                       session["anchor"], postpone=req.postpone)
        with _ticket_lock:
            session["submitted"] = True
        return dict(results=results, stats=records.stats([session["scope"]]), due=records.due(session["scope"]))


@router.get("/stats")
def stats():
    with _errors():
        return dict(stats=records.stats())


class Rollout(BaseModel):
    token: str
    position: StrictInt
    second: StrictInt
    n: Literal[4, 10, 40, 100, 200] = ROLLOUTS
    smart: bool = False
    seconds: Literal[0,30,60,120,300,600] = 0


@router.post("/rollout")
def rollout(req: Rollout):
    with _errors():
        with _ticket_lock:
            _prune()
            s = _sessions.get(req.token)
            if not s or not s.get("submitted"):
                raise HTTPException(409, "请先整组交卷，已过期请重新出题。")
        if not 0 <= req.position < len(s["cards"]):
            raise ValueError("找不到该题。")
        pz = s["cards"][req.position]
        best = pz["all_legal"][0]
        second = next((o for o in pz["all_legal"] if o["action_idx"] == req.second), None)
        if not second or second is best:
            raise ValueError("请选择一种不同于首选的合法打法。")
        return get_puzzle_bank().start_deep_analysis(
            replay=pz["replay"], ranked=[best, second], n_rollouts=ROLLOUTS,
            horizon="match", perspective="public", queued=True)
