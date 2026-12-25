"""Miai C policy, training rubric and verified personal review data."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import hashlib
import json
import logging
import math
import subprocess
import threading

import miai_review as engine
from mahjong_engine import TILE_NAMES_37, Q_BAD_MIN, Q_BEST_MAX
from sync_catalog import Invalid

TAG = engine.MODEL
VERSION = "miai-c-2612-policy-1"
LOG = logging.getLogger(__name__)
limit = threading.BoundedSemaphore(2)


def loss(probability, first_probability, *, top=False):
    """Heuristic feedback in training units, never expected point value."""
    if not (0 <= probability <= 1 and .01 < first_probability <= 1):
        raise Invalid("动作权重异常。")
    if top:
        return 0.0
    if probability < .01:
        return 1 + math.log10(.01 / max(probability, 1e-10))
    # Mikiri ranks physical moves. The combined mass of two equivalent
    # discards can exceed its top pick. Preserve the official first choice.
    return max(1e-8, round(1 - probability / first_probability, 10))


def make_policy(opts, best):
    labels = [o["label"] for o in opts]
    if len(set(labels)) != len(labels) or not 0 <= best < len(opts):
        raise Invalid("具体动作无法唯一识别。")
    if abs(sum(o["prob"] for o in opts)-1) > .00015:
        raise Invalid("Miai 候选不完整。")
    return {o["label"]: (o["prob"], loss(o["prob"], opts[best]["prob"], top=i==best))
            for i, o in enumerate(opts)}


def catalog():
    import account_sync
    try:
        return {r["uuid"]:r for r in account_sync.catalog(12)[0]}
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=24)
def _lookup(key, modified, size):
    data = engine.read(key)
    if not data:
        return {}
    result = {(r["hand"],r["event"]):r for r in data["turns"]}
    if len(result) != len(data["turns"]):
        raise Invalid("同一巡的评分重复。")
    return result


def archive(entry, digest, records=None):
    record = (catalog() if records is None else records).get(entry.get("ms_uuid"))
    if not record:
        return {}
    try:
        key = engine.identity_for_digest(entry, digest, record)
        st = engine.location(key).stat()
        return _lookup(key, st.st_mtime_ns, st.st_size)
    except (OSError, TypeError, ValueError, KeyError):
        return {}


def turn_grade(row):
    """Use original probabilities and policy loss, never percentages rounded for display."""
    if row.get("delayed"):
        return "pending"
    if row["actual"] == row["best"]:
        return "hit"
    played = row["options"][row["actual"]]
    if played["prob"] < .01:
        return "low"
    gap = played.get("gap")
    if gap is None:
        gap = loss(played["prob"], row["options"][row["best"]]["prob"])
    return "near" if gap < Q_BEST_MAX else "mid"


@lru_cache(maxsize=280)
def _summary(key, modified, size):
    doc=engine.read(key)
    if not doc:
        return None
    turns=doc["turns"]
    grades=Counter(turn_grade(r) for r in turns)
    return dict(model=TAG, count=len(turns)-grades["pending"], hit=grades["hit"],
                bad=grades["low"], mid=grades["mid"], near=grades["near"], waiting=grades["pending"])


def summary(entry, records):
    record=records.get(entry.get("ms_uuid"))
    if not record:
        return None
    try:
        raw=engine.cache.source_bytes(entry)
        key=engine.identity(entry,raw,record)
        st=engine.location(key).stat()
        info=_summary(key,st.st_mtime_ns,st.st_size)
        return dict(info,ref=entry["ms_uuid"][-12:]) if info else None
    except (OSError,TypeError,KeyError,IndexError,ValueError):
        return None


def ledger(entry, original, records=None):
    # Both the report and the exercise now read the native ledger.
    if not original or not original.get("primary"):
        return original
    return dict(original, decisions=[d if not d.get("pending_teacher") else
        {k:v for k,v in d.items() if k!="primary"} for d in original["decisions"]])


def decision(original, turn):
    if not turn or turn.get("delayed"):
        return original
    opts=turn["options"]
    top,played=opts[turn["best"]],opts[turn["actual"]]
    if original["actual_label"]!=played["label"] or (original["round_idx"],original["ev_idx"])!=(turn["hand"],turn["event"]):
        raise Invalid("原谱事件或实战动作已变化。")
    gap=loss(played["prob"],top["prob"],top=turn["best"]==turn["actual"])
    return dict(original,primary=TAG, best_label=top["label"], best_idx=top["idx"],q_loss=gap,
                is_best=gap<Q_BEST_MAX,is_match=gap==0,is_bad=gap>=Q_BAD_MIN,
                miai_prob=played["prob"],miai_top=top["prob"],options=opts,actual_pos=turn["actual"])


def review_card(pz, row, entry, digest):
    if row.get("primary") and (pz.get("primary")!=TAG or pz["all_legal"][0]["label"]!=row["best_label"]):
        raise Invalid("本题首选有变化，请刷新后重新出题。")
    return pz


def prepare(puzzle, meta):
    return puzzle,dict(meta,coach_source=puzzle.copy())
