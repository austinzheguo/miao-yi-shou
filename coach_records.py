"""Local first attempts. This store never reads or alters the spaced-review scores."""
from __future__ import annotations

from contextlib import contextmanager, closing
from datetime import date
import hashlib
import json
import sqlite3

import paipu_store
from mahjong_engine import MiaiModel
from move_diagnosis import LABELS
from move_scoring import SCORE_VERSION

_VERSION = "local-training-2"


class DelayConfirmation(ValueError):
    """A practice submission would replace an outstanding delayed check."""

    def __init__(self):
        super().__init__("这课已有到期的隔日盲测。练习交卷后，盲测会顺延至次日。继续练习吗？")


class TestSuperseded(ValueError):
    """An already answered check cannot be submitted against a later appointment."""


def digest(*fields) -> str:
    return hashlib.sha256(json.dumps(fields, separators=(",", ":"), sort_keys=True,
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


@contextmanager
def db():
    folder = paipu_store.REPLAYS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "training.sqlite3", timeout=4)) as conn, conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS shown (
            fingerprint TEXT PRIMARY KEY, day TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS attempts (
            session TEXT NOT NULL, pos INTEGER NOT NULL, day TEXT NOT NULL, version TEXT NOT NULL,
            scope TEXT NOT NULL, mode TEXT NOT NULL, topic TEXT NOT NULL, focus TEXT NOT NULL,
            level TEXT NOT NULL, grade TEXT NOT NULL, gap REAL NOT NULL, answer TEXT NOT NULL,
            anchor TEXT NOT NULL, PRIMARY KEY (session, pos))""")
        conn.execute("""CREATE INDEX IF NOT EXISTS by_scope ON attempts (scope, version, focus)""")
        yield conn


def seen(*, include_deals=False):
    if not (paipu_store.REPLAYS_DIR / "training.sqlite3").exists():
        return set()
    with db() as c:
        return {key for key, in c.execute("SELECT fingerprint FROM shown")
                if include_deals or not key.startswith("deal:")}


def reserve(fingerprints):
    """Reserve even skipped hands before serving. Concurrent workers cannot serve duplicates."""
    with db() as c:
        try:
            c.executemany("INSERT INTO shown VALUES (?, ?)",
                          ((x, date.today().isoformat()) for x in fingerprints))
        except sqlite3.IntegrityError as exc:
            raise ValueError("有题目已经展示过，请重新抽题。") from exc


def mark_teacher(c, sid, results):
    import time
    c.execute("""CREATE TABLE IF NOT EXISTS practice_clock(
        session TEXT PRIMARY KEY, submitted REAL NOT NULL)""")
    c.execute("INSERT OR IGNORE INTO practice_clock VALUES(?,?)",(sid,time.time()))
    # Keep the original positional schema and session identities intact.
    c.execute("""CREATE TABLE IF NOT EXISTS session_teacher(
        session TEXT NOT NULL, pos INTEGER NOT NULL, model TEXT NOT NULL, rubric TEXT NOT NULL,
        PRIMARY KEY(session,pos))""")
    c.executemany("INSERT INTO session_teacher VALUES (?,?,?,?)", (
        (sid,i,r.get("primary") or "历史",r.get("teacher_version") or _VERSION)
        for i,r in enumerate(results)))


def commit(token, mode, scope, rows, picks, anchor="", *, postpone=False):
    """One transaction per set. Network retries return the same verdicts."""
    sid, stamp = digest(token), digest(picks)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        saved = c.execute("SELECT answer FROM attempts WHERE session=?", (sid,)).fetchall()
        if saved:
            if len(saved) != len(rows) or any(old != stamp for old, in saved):
                raise ValueError("本组已交卷，不能更改第一次提交的答案。")
            return False
        day = date.today().isoformat()
        # Check again at commit: a second window or midnight may have changed
        # the appointment while this exercise was open.
        if (mode in ("august", "august_fresh") and not postpone
                and rows[0]["focus"] in _course_due(c, scope, day)):
            raise DelayConfirmation()
        if mode == "august_check":
            unit = rows[0]["focus"]
            if (not anchor or any(r["focus"] != unit for r in rows) or
                    _course_due(c, scope, day).get(unit) != anchor):
                raise TestSuperseded("该课已测过或练习记录已更新。请返回专项查看新的待测安排。")
        if mode == "check":
            focus = rows[0]["focus"]
            if (not anchor or any(r["focus"] != focus for r in rows) or
                    dict(key=anchor, code=focus) not in _pending(c, scope, day)):
                raise ValueError("本项复测已完成或当天已练习，请退出本组并刷新。")
        mark_teacher(c,sid,rows)
        c.executemany("INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            (sid, i, day, _VERSION, scope, mode, r["topic"], r["focus"], r["level"],
             r["grade"], r["gap"], stamp, anchor) for i, r in enumerate(rows)))
        return True


def course_attempts(scope):
    """Latest grade and insertion order per card, including same-day corrections."""
    if not (paipu_store.REPLAYS_DIR / "training.sqlite3").exists():
        return {}
    with db() as c:
        return {key: (grade, seq) for key, grade, seq in c.execute("""
            SELECT level, grade, rowid FROM attempts
            WHERE version=? AND scope=? AND mode='august' ORDER BY rowid
        """, (_VERSION, scope))}


def _course_due(c, scope, day):
    """One active test per skill, tied to a specific submitted practice session."""
    return {unit: sid for unit, sid in c.execute("""
        WITH latest AS (
            SELECT focus, session, day, mode,
                   ROW_NUMBER() OVER (PARTITION BY focus ORDER BY rowid DESC) AS seq
            FROM attempts WHERE scope=? AND version=? AND focus<>''
                AND mode IN ('august','august_fresh','august_check')
        )
        SELECT focus,session FROM latest WHERE seq=1 AND mode!='august_check' AND day<?
        """, (scope, _VERSION, day))}


def course_due(scope):
    if not (paipu_store.REPLAYS_DIR / "training.sqlite3").exists():
        return {}
    with db() as c:
        return _course_due(c, scope, date.today().isoformat())


def course_progress(scope, keys):
    """Read old card-level attempts too. Never overwrite the first grade on retry.

    Old versions did not store the unit in focus. Attribute their counts by
    board hash without manufacturing a retroactive appointment.
    """
    summary = {unit: {phase: dict(n=0, good=0, bad=0)
                      for phase in ("first", "repeat", "fresh", "check")}
               for unit in set(keys.values())}
    if not (paipu_store.REPLAYS_DIR / "training.sqlite3").exists():
        return summary
    today = date.today().isoformat()
    with db() as c:
        seen_keys = set()
        for mode, focus, key, grade, day in c.execute("""
            SELECT mode,focus,level,grade,day FROM attempts
            WHERE version=? AND scope=? AND mode IN ('august','august_fresh','august_check')
            ORDER BY rowid
        """, (_VERSION, scope)):
            if mode == "august":
                unit = keys.get(key)
                phase = "repeat" if key in seen_keys else "first"
                seen_keys.add(key)
            else:
                unit = focus
                phase = "fresh" if mode == "august_fresh" else "check"
            if unit not in summary:
                continue
            row = summary[unit][phase]
            row["n"] += 1
            row["good"] += grade == "ok"
            row["bad"] += grade == "bad"
            if focus:
                summary[unit]["status"] = ("checked" if phase == "check" else
                                           "due" if day < today else "scheduled")
    return summary


def stats(scopes=None):
    """Global or per source. Only counts and gaps are exposed to the review panel."""
    if not (paipu_store.REPLAYS_DIR / "training.sqlite3").exists():
        return []
    params = [_VERSION]
    query = """SELECT mode, topic, focus, level, COUNT(*), SUM(grade='ok'), SUM(grade='bad'),
               SUM(gap), SUM(day=?) FROM attempts WHERE version=? AND mode IN ('similar','check','variation')"""
    if scopes is not None:
        if not scopes:
            return []
        query += " AND scope IN (" + ",".join("?" for _ in scopes) + ")"
        params.extend(scopes)
    with db() as c:
        return [dict(mode=mode, topic=topic, focus=focus, label=LABELS.get(focus), level=level,
                     n=n, good=good, bad=bad, loss=loss, today=today)
                for mode, topic, focus, level, n, good, bad, loss, today in c.execute(
                    query + " GROUP BY mode,topic,focus,level", [date.today().isoformat(), *params])]


def _pending(c, scope, day):
    # An afternoon practice after a morning check schedules another check.
    # Use insertion order to distinguish both on the same calendar day.
    return [dict(key=key, code=code) for key, code in c.execute("""
        WITH latest AS (
            SELECT anchor, focus, day, mode,
                   ROW_NUMBER() OVER (PARTITION BY focus ORDER BY rowid DESC) AS seq
            FROM attempts WHERE scope=? AND version=? AND focus<>'' AND anchor<>''
                AND mode IN ('similar','check')
        )
        SELECT anchor,focus FROM latest WHERE seq=1 AND mode='similar' AND day<?
        ORDER BY day,focus
        """, (scope, _VERSION, day))]


def due(scope):
    """A targeted set qualifies for a separate, delayed check on a later day.

    An immediate new targeted set postpones the check. Neither a retry nor a
    second browser can turn a same-day check into another independent test.
    """
    if not scope or not (paipu_store.REPLAYS_DIR / "training.sqlite3").exists():
        return []
    today = date.today().isoformat()
    with db() as c:
        return _pending(c, scope, today)
