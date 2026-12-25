"""POV-only Miai C ledgers for repeatable local study.

A row is reusable only when the archived bytes, saved POV, indexed decisions
and scoring contracts are identical. No progress, nicknames, concealed hands,
opponent draws, walls, network data or pre-computed puzzle answers are stored.
All seat arrays are absolute (the same order as the replay file).
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
import hashlib
import json
import logging
import math
from pathlib import Path
import sqlite3
import threading
import zlib

import riichienv

import paipu_store
import review_paipu
from board_utils import _hand_to_136
from mahjong_engine import MiaiModel, Q_BAD_MIN, Q_BEST_MAX, SCORE_SCALE, is_near_best, mjai_to_deaka
from move_scoring import SCORE_VERSION, verified_decisions
from replay_settlement import LEDGER_VERSION
from review_topics import PublicTable, TOPICS

VERSION = "turns-1"
DIAGNOSIS = "coach-1"
_FILE = "move_analysis.sqlite3"
_MAX = 12 * 1024 * 1024
_LOG = logging.getLogger(__name__)
# Serialize cold analysis within the process. Readers never wait on the model.
_work = threading.Lock()


class Cancelled(InterruptedError):
    """The caller has asked to stop before publishing this complete match."""


def _check(cancel):
    if cancel is not None and cancel():
        raise Cancelled("分析已暂停。已完成的牌谱可以继续使用。")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _owner(entry_id):
    return _sha(entry_id.encode("utf-8"))


def _seat(entry):
    pov = entry.get("pov_seat")
    if (entry.get("category") != "majsoul" or entry.get("source") != "majsoul"
            or entry.get("ruleset") != "mjsoul" or entry.get("model_tag") != MiaiModel.tag
            or entry.get("score_version") != SCORE_VERSION or entry.get("ledger_version") != LEDGER_VERSION
            or not isinstance(entry.get("id"), str) or not entry["id"]
            or type(pov) is not int or pov not in range(4)):
        raise ValueError("请选择已用当前 Miai C 评分的雀魂四麻牌谱。")
    for item in entry.get("seats") or ():
        if (isinstance(item, dict) and item.get("seat") == pov
                and isinstance(item.get("bads"), list)
                and type(item.get("decisions")) is int):
            return item
    raise ValueError("默认视角评分不完整，请重新评分。")


def signature(entry, raw):
    """Do not include display dates or account metadata backfilled on list."""
    return signature_for_digest(entry, _sha(raw))


def signature_for_digest(entry, digest):
    """The digest must come from a verified read of the original replay."""
    seat = _seat(entry)
    return _sha(_dump([VERSION, MiaiModel.tag, SCORE_VERSION, LEDGER_VERSION,
                       Q_BAD_MIN, Q_BEST_MAX, SCORE_SCALE, entry.get("game_mode"),
                       entry["pov_seat"], digest, seat["decisions"], seat["bads"],
                       seat.get("by_topic")]))


def _read_db():
    path = paipu_store.REPLAYS_DIR / _FILE
    if not path.is_file():
        return None
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", timeout=3, uri=True)


def _write(entry, raw, kind, payload):
    # Short transaction after all CPU/GPU work. The checksum also rejects
    # parseable but truncated/replaced blobs and accidental version mismatches.
    key = signature(entry, raw)
    if kind=="ledger" and payload.get("primary"):
        brief=dict(payload,decisions=[{k:v for k,v in d.items() if k not in ("options","actual_pos")}
                     for d in payload["decisions"]])
        _write(entry,raw,"overview",brief)
    encoded = _dump(payload)
    if len(encoded) > _MAX:
        raise ValueError("逐巡记录超过本机缓存上限。")
    binary = zlib.compress(encoded, level=3)
    check = _sha(key.encode() + kind.encode() + binary)
    folder = paipu_store.REPLAYS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / _FILE, timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS analysis(
            owner TEXT NOT NULL, kind TEXT NOT NULL, signature TEXT NOT NULL,
            checksum TEXT NOT NULL, content BLOB NOT NULL, PRIMARY KEY(owner, kind))""")
        db.execute("INSERT OR REPLACE INTO analysis VALUES (?,?,?,?,?)",
                   (_owner(entry["id"]), kind, key, check, binary))


def _cached(db, entry, raw, kind):
    if db is None:
        return None
    key = signature(entry, raw)
    row = db.execute("SELECT checksum, content FROM analysis WHERE owner=? AND kind=? AND signature=?",
                     (_owner(entry["id"]), kind, key)).fetchone()
    if row is None:
        return None
    check, buf = row
    if not isinstance(buf, bytes) or check != _sha(key.encode() + kind.encode() + buf):
        return None
    decoder = zlib.decompressobj()
    decoded = decoder.decompress(buf, _MAX + 1)
    if not decoder.eof or decoder.unused_data or len(decoded) > _MAX:
        return None
    value = json.loads(decoded)
    return value if isinstance(value, dict) else None


_MISS = (ValueError, TypeError, KeyError, RecursionError, OSError, sqlite3.Error, zlib.error)


def store_profile(entry, raw, data):
    """Persist only diagnosis summaries, never live user progress or puzzle state."""
    items = [{k: it[k] for k in ("key", "code", "label", "topic", "gap", "hand")}
             for it in data["items"]]
    _write(entry, raw, DIAGNOSIS,
           dict(items=items, late=data["late"], late_hands=data["late_hands"]))


def get(entry, raw, *, kind="ledger"):
    """Read only; corrupted or obsolete records are treated as cold misses."""
    try:
        db = _read_db()
        if db is None:
            return None
        with closing(db):
            return _cached(db, entry, raw, kind)
    except _MISS:
        return None


def source_bytes(entry):
    """Read a single file referenced by an already validated list snapshot.

    Opening a newly published file uses a new path. Re-checking the bytes
    invalidates in-place edits even if timestamps and lengths stay the same.
    """
    root = paipu_store.REPLAYS_DIR.resolve()
    name = Path(entry["rel_path"])
    if name.anchor or ".." in name.parts:
        raise ValueError("无效的本地牌谱路径。")
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("本地牌谱文件不在牌谱目录中。")
    return path.read_bytes()


def get_many(entries, *, kind="ledger"):
    """Only accept entries from paipu_store.list_entries, never posted paths."""
    result = {}
    try:
        db = _read_db()
        if db is None:
            return result
        with closing(db):
            for entry in entries:
                try:
                    raw = source_bytes(entry)
                    value = _cached(db,entry,raw,"overview") if kind=="ledger" else None
                    if value is None:
                        value = _cached(db, entry, raw, kind)
                    if value is not None:
                        result[entry["id"]] = value
                except _MISS:
                    continue
    except (OSError, sqlite3.Error):
        _LOG.warning("本地分析缓存暂时不可读。")
    return result


def forget(entry_id):
    """Removing a replay must succeed even if a disposable cache is unavailable."""
    path = paipu_store.REPLAYS_DIR / _FILE
    if not path.is_file():
        return False
    try:
        with closing(sqlite3.connect(path, timeout=4)) as db, db:
            return bool(db.execute("DELETE FROM analysis WHERE owner=?", (_owner(entry_id),)).rowcount)
    except (OSError, sqlite3.Error):
        _LOG.warning("未能清理本地分析缓存。")
        return False


def _bad_identity(row, indexed=False):
    return (row["round_idx"], row["ev_idx"], row["actual_idx"],
            row["actual" if indexed else "actual_label"], row["best" if indexed else "best_label"],
            row.get("actual_tsumogiri"))


def _verify(entry, decisions):
    seat = _seat(entry)
    decisions = verified_decisions(decisions)
    indexed = {_bad_identity(b, True) for b in seat["bads"]}
    seen = [_bad_identity(row) for row in decisions if row["is_bad"]]
    if (len(decisions) != seat["decisions"] or set(seen) != indexed or len(seen) != len(indexed)
            or len(indexed) != len(seat["bads"])):
        raise ValueError("原局选择或错题数量有变化，请在牌谱详情重新评分。")


def _shape(hand):
    if not hand or len(hand) > 14 or len(hand) % 3 not in (1, 2):
        return None
    tiles = _hand_to_136(hand)
    return int(riichienv.calculate_shanten(tiles)) if len(tiles) == len(hand) else None


def _hand_after(hand, ev):
    # Only the saved seat's concealed tiles are used transiently, for shanten.
    if hand is None:
        return
    kind = ev["type"]
    if kind == "tsumo":
        hand.append(ev["pai"])
    elif kind in ("dahai", "kakan", "chi", "pon", "daiminkan", "ankan"):
        consumed = [ev["pai"]] if kind in ("dahai", "kakan") else ev["consumed"]
        for tile in consumed:
            try:
                hand.remove(tile)
            except ValueError:
                idx = next((i for i, t in enumerate(hand)
                            if mjai_to_deaka(t) == mjai_to_deaka(tile)), None)
                if idx is None:
                    return None
                del hand[idx]
    return hand


def _public_row(source, table, riichi, hand, dealer):
    # Strict allow-list: never persist arbitrary metadata on model candidates.
    row = {k: source[k] for k in (
        "round_idx", "ev_idx", "turn", "topic", "kind", "avoid_four",
        "actual_idx", "actual_label", "best_idx", "best_label",
        "is_best", "is_match", "is_bad", "q_loss")}
    if source.get("primary")==MiaiModel.tag:
        for key in ("primary","miai_prob","miai_top","options","actual_pos"):
            row[key]=source[key]
    if source.get("reaction_dora"):
        row["reaction_dora"] = source["reaction_dora"]
    if source.get("pending_teacher") is True:
        row["pending_teacher"] = True
    if ("actual_tsumogiri" in source and type(source["actual_tsumogiri"]) is bool):
        row["actual_tsumogiri"] = source["actual_tsumogiri"]
    if (row["topic"] not in TOPICS or not math.isfinite(row["q_loss"])
            or row["q_loss"] < 0 or row["is_bad"] != (row["q_loss"] >= Q_BAD_MIN)
            or row["is_match"] != (row["q_loss"] == 0)
            or row["is_best"] != is_near_best(row["q_loss"])):
        raise ValueError("逐巡评分不完整，请重新评分。")
    return dict(row, scores=list(table.scores), dealer=dealer, melds=list(table.melds),
                riichi=list(riichi), shanten=_shape(hand))


def _context(rd, rows, mode, pov):
    events = rd["events"]
    if not events or events[0]["type"] != "start_kyoku":
        raise ValueError("牌谱缺少小局开局事件。")
    table = PublicTable(pov, mode)
    riichi = [False] * 4
    hand = list(events[0]["tehais"][pov]) if events[0].get("tehais") else None
    cursor, enriched = 0, []
    # ev_idx is an exclusive prefix end, including on reactions. On a
    # declaration tile, only the later reach_accepted pays the deposit.
    for row in rows:
        end = row["ev_idx"]
        if type(end) is not int or not cursor < end <= len(events):
            raise ValueError("牌谱决策事件缺失或顺序错误。")
        for ev in events[cursor:end]:
            table.observe(ev)
            if ev["type"] == "reach_accepted":
                riichi[ev["actor"]] = True
            if ev.get("actor") == pov:
                hand = _hand_after(hand, ev)
        cursor = end
        enriched.append(_public_row(row, table, riichi, hand, rd["oya"]))
    for ev in events[cursor:]:
        table.observe(ev)
        if ev["type"] == "reach_accepted":
            riichi[ev["actor"]] = True
    # Only now inspect settlement; never annotate a decision with its future.
    winners = [ev for ev in events if ev["type"] == "hora"]
    lost = [ev["actor"] for ev in winners if ev["target"] == pov and ev["actor"] != pov]
    frame = dict(round_idx=rd["idx"], label=rd["label"], dealer=rd["oya"], chang=rd["chang"],
                 ju=rd["ju"], ben=rd["ben"], kyotaku=rd.get("liqibang", events[0].get("kyotaku", 0)),
                 scores_start=list(rd["scores_start"]), deltas=list(rd["deltas"]),
                 won=any(ev["actor"] == pov for ev in winners), dealt_in=bool(lost),
                 opened=bool(table.melds[pov]), reached=riichi[pov],
                 to_open=any(table.melds[seat] for seat in lost),
                 to_riichi=any(riichi[seat] for seat in lost))
    return frame, enriched


def analyze(entry, raw, model=None, *, game=None, decisions=None, cancel=None):
    """Build or reuse one verified match. Supplied rows must belong to this POV.

    When importing a fully scored game, passing its precomputed decisions avoids
    any new Miai C requests. Other callers can cancel between hands. Publication
    is all-or-nothing; an interrupted match cannot count towards coverage.
    """
    _check(cancel)
    cached = get(entry, raw)
    if cached is not None:
        return cached
    with _work:
        _check(cancel)
        cached = get(entry, raw)
        if cached is not None:
            return cached
        pov = _seat(entry)["seat"]
        if game is None:
            game = review_paipu.load_paipu_bytes(raw)
        if (game.get("ruleset") != "mjsoul" or not game.get("rounds")
                or game.get("game_mode") not in ("4p-red-east", "4p-red-half")
                or entry.get("game_mode") not in (None, game.get("game_mode"))):
            raise ValueError("原谱不是有效的雀魂四麻牌谱。")
        grouped = defaultdict(list)
        if decisions is not None:
            for row in decisions:
                grouped[row["round_idx"]].append(row)
        else:
            model = model if model is not None else MiaiModel.get()
        data = dict(primary=MiaiModel.tag,version=VERSION, digest=_sha(raw), pov_seat=pov, rounds=[], decisions=[])
        for rd in game["rounds"]:
            _check(cancel)
            if decisions is None:
                rows = review_paipu._round_decisions(rd, (pov,), model, game["game_mode"])[pov]
            else:
                rows = grouped.pop(rd["idx"], [])
            frame, enriched = _context(rd, rows, game["game_mode"], pov)
            # Optional public evidence for new games. Never changes a grade.
            import review_reasons
            for d in enriched:
                cue=review_reasons.tag_row(rd["events"],pov,d)
                if cue:
                    d["review_cue"]=cue
            data["rounds"].append(frame)
            data["decisions"].extend(enriched)
        if grouped:
            raise ValueError("决策记录指向缺失的小局。")
        _verify(entry, data["decisions"])
        _check(cancel)
        _write(entry, raw, "ledger", data)
        return data
