"""Local, once-per-day replay practice. No player names or puzzle contents on disk."""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from datetime import date, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
import time

import paipu_store
from mahjong_engine import Q_BAD_MIN, is_near_best


_INTERVALS = (1, 3, 7, 14, 30)
_VERDICTS = ("ok", "mid", "bad", "assisted")
_COUNTERS = ("streak", "attempts", "good", "misses", "assisted")
_FILE_LOCK = threading.Lock()
_TOKEN_LOCK = threading.Lock()
_TOKEN_LIMIT = 512
_TOKEN_TTL = 24 * 60 * 60
_tokens = OrderedDict()


class StaleQuestion(ValueError):
    """A valid progress file must not be updated by a stale question."""


def _today() -> date:
    return date.today()


def _check_key(key):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("复习题目标识无效")


def key_for(entry: dict, seat: int, bad: dict) -> str:
    """Keep the same event across sorting or re-review using the same scoring rules."""
    if (not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"]
            or type(seat) is not int or not 0 <= seat <= 3 or not isinstance(bad, dict)
            or any(type(bad.get(k)) is not int or bad[k] < 0
                   for k in ("round_idx", "ev_idx", "actual_idx"))
            or (bad.get("actual_tsumogiri") is not None and type(bad["actual_tsumogiri"]) is not bool)):
        raise ValueError("复习题目缺少牌谱、座位或事件位置")
    # The v3 denominator changed, the key for the same verified mistake did not.
    ledger = entry.get("ledger_version")
    identity = [entry["id"], entry.get("model_tag"), entry.get("score_version"),
                "ledger-v2" if ledger == "ledger-v3" else ledger, seat, bad["round_idx"], bad["ev_idx"],
                bad["actual_idx"], bad.get("actual"), bad.get("best"), bad.get("actual_tsumogiri")]
    raw = json.dumps(identity, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _interval(verdict, streak):
    return _INTERVALS[min(streak, len(_INTERVALS)) - 1] if verdict == "ok" else 1


def _unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("复习进度存在重复字段或重复题目")
    return obj


def _validate_row(row):
    error = "复习进度的日期或计数不一致，已保留原文件"
    if (not isinstance(row, dict) or set(row) != {"last", "due", "verdict", *_COUNTERS}
            or row["verdict"] not in _VERDICTS
            or any(type(row[k]) is not int or row[k] < 0 for k in _COUNTERS)
            or not isinstance(row["last"], str) or not isinstance(row["due"], str)):
        raise ValueError(error)
    verdict, streak = row["verdict"], row["streak"]
    if (row["attempts"] != row["good"] + row["misses"] or streak > row["good"]
            or (not row["misses"] and streak != row["good"])
            or (verdict == "ok" and not streak)
            or (verdict in ("mid", "bad") and (streak or not row["misses"]))
            or (verdict == "assisted" and not row["assisted"])):
        raise ValueError(error)
    last, due = date.fromisoformat(row["last"]), date.fromisoformat(row["due"])
    if (last.isoformat() != row["last"] or due.isoformat() != row["due"]
            or (due - last).days != _interval(verdict, streak)):
        raise ValueError(error)


def _load(path: Path) -> dict:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    try:
        rows = json.loads(raw, object_pairs_hook=_unique_fields)
    except RecursionError as exc:
        raise ValueError("复习进度文件格式不正确，已保留原文件") from exc
    if not isinstance(rows, dict):
        raise ValueError("复习进度文件格式不正确，已保留原文件")
    for key, row in rows.items():
        _check_key(key)
        _validate_row(row)
    return rows


@contextmanager
def _locked(path: Path):
    with _FILE_LOCK, paipu_store.file_lock(path):
        yield


def read_all() -> dict:
    path = paipu_store.REPLAYS_DIR / "study_progress.json"
    try:
        path.stat()
    except FileNotFoundError:
        return {}
    with _locked(path):
        return _load(path)


def _save(path: Path, rows: dict):
    temp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                       prefix=path.stem + "-", suffix=".tmp", delete=False)
    try:
        with temp:
            json.dump(rows, temp, separators=(",", ":"), allow_nan=False)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def record(key: str, verdict: str, *, token: str | None = None, source: bytes | None = None) -> tuple[dict, bool]:
    """Commit the first result of the local day, even when it was assisted."""
    _check_key(key)
    if verdict not in _VERDICTS:
        raise ValueError("复习判定无效")
    path = paipu_store.REPLAYS_DIR / "study_progress.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locked(path):
        rows = _load(path)
        today = _today()
        if token is not None:
            # Resolving an answer, reading the source and acquiring the ledger
            # lock can straddle midnight or an import of a replacement log.
            issued_key, _, digest = _ticket(token, today)
            if issued_key != key or source is None or digest != hashlib.sha256(source).digest():
                raise StaleQuestion("牌谱已变化，请返回个人复习重新选题。")
        row = rows.get(key)
        if row is None:
            row = rows[key] = dict.fromkeys(_COUNTERS, 0)
        elif row["last"] == today.isoformat():
            return row, False
        elif row["last"] > today.isoformat():
            raise ValueError("复习日期晚于本机日期，请检查本机时间")
        elif row["due"] > today.isoformat():
            raise StaleQuestion("这道题尚未到复习日期，请返回列表刷新进度。")
        if verdict == "assisted":
            row["assisted"] += 1
        else:
            row["attempts"] += 1
            if verdict == "ok":
                row["good"] += 1
                row["streak"] += 1
            else:
                row["misses"] += 1
                row["streak"] = 0
        due = today + timedelta(days=_interval(verdict, row["streak"]))
        row.update(last=today.isoformat(), due=due.isoformat(), verdict=verdict)
        _save(path, rows)
        return row, True


def mint(key: str, puzzle: dict, *, source: bytes | None = None, verified_digest=None) -> str:
    """Snapshot concrete legal actions on the server before handing out a puzzle."""
    _check_key(key)
    legal = puzzle.get("all_legal") if isinstance(puzzle, dict) else None
    if not isinstance(legal, list) or len(legal) < 2 or puzzle.get("mode", "free") != "free":
        raise ValueError("复习题目需要完整的自由切候选")
    scores = {}
    for option in legal:
        if not isinstance(option, dict):
            raise ValueError("复习候选动作无效")
        idx, q = option.get("action_idx"), option.get("q")
        if (type(idx) is not int or idx < 0 or idx in scores or type(q) not in (int, float)
                or not math.isfinite(q)):
            raise ValueError("复习候选动作或评价无效")
        scores[idx] = q
    best = max(scores.values())
    gaps = {idx: best - q for idx, q in scores.items()}
    if not all(math.isfinite(gap) for gap in gaps.values()):
        raise ValueError("复习候选评价差无效")
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(source).digest() if source is not None else verified_digest
    if digest is not None and (type(digest) is not bytes or len(digest) != 32):
        raise ValueError("原谱身份无法核对")
    with _TOKEN_LOCK:
        _tokens[token] = (_today(), time.monotonic() + _TOKEN_TTL, key, gaps, digest)
        while len(_tokens) > _TOKEN_LIMIT:
            _tokens.popitem(last=False)
    return token


def _ticket(token: str, day: date):
    with _TOKEN_LOCK:
        cached = _tokens.get(token) if isinstance(token, str) else None
        if not cached or cached[0] != day or time.monotonic() >= cached[1]:
            if cached:
                del _tokens[token]
            raise StaleQuestion("复习题目已过期或无效，请重新打开个人复习。")
        return cached[2:]


def resolve(token: str, action_idx: int | None, assisted: bool) -> tuple[str, str]:
    """Allow retries. The persisted day in record() determines which verdict counts."""
    key, gaps, _ = _ticket(token, _today())
    if type(assisted) is not bool:
        raise ValueError("复习辅助标记无效")
    if action_idx is not None and (type(action_idx) is not int or action_idx not in gaps):
        raise ValueError("所选动作不在复习题目的合法候选中")
    if assisted:
        return key, "assisted"
    if action_idx is None:
        raise ValueError("请选择复习题目的合法动作")
    gap = gaps[action_idx]
    return key, "ok" if is_near_best(gap) else "bad" if gap >= Q_BAD_MIN else "mid"
