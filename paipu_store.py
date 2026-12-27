"""
Unified local replay library manager (`replays/{majsoul,puzzles,plays}/` + `replays/index.json`).

Pure-ASCII directory layout with chronological human-readable filenames and a lightweight
JSON index so the right-sidebar Paipu Library opens in 0ms even with dozens of Majsoul replays.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
import uuid
import zlib
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from move_scoring import REPORT_FIELDS
from replay_settlement import by_seat

BASE_DIR = Path(__file__).resolve().parent
REPLAYS_DIR = BASE_DIR / "replays"
SUBDIRS = {
    "majsoul": REPLAYS_DIR / "majsoul",
    "puzzle": REPLAYS_DIR / "puzzles",
    "play": REPLAYS_DIR / "plays",
}
INDEX_PATH = REPLAYS_DIR / "index.json"

_lock = threading.Lock()


@contextmanager
def file_lock(path: Path):
    """Serialize local processes on a stable file while replacing a JSON file."""
    with path.with_suffix(".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@contextmanager
def _locked_index():
    with _lock:
        _ensure_dirs()
        with file_lock(INDEX_PATH):
            yield


def _ensure_dirs():
    REPLAYS_DIR.mkdir(parents=True, exist_ok=True)
    for d in SUBDIRS.values():
        d.mkdir(parents=True, exist_ok=True)


def _safe_name(s: str, max_len: int = 24) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", str(s or "").strip())
    s = s.strip("_")
    return s[:max_len] if s else "item"


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("牌谱索引包含重复字段")
    return result


def _finite_number(text):
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("牌谱索引包含无效数值")
    return number


def _load_index_unlocked() -> List[dict]:
    # Only a missing index denotes an empty library. A malformed or temporarily
    # unreadable index must never be overwritten by the next import.
    try:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_fields,
                          parse_float=_finite_number, parse_constant=_finite_number)
    except FileNotFoundError:
        return []
    except (ValueError, RecursionError) as exc:
        raise ValueError("牌谱索引无法解析，已保留原文件。请检查 replays/index.json。") from exc
    if not isinstance(data, list):
        raise ValueError("牌谱索引格式不正确，已保留原文件。")
    seen = set()
    for row in data:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or not row["id"] or row["id"] in seen or not isinstance(row.get("rel_path"), str)
                or not row["rel_path"] or Path(row["rel_path"]).anchor or ".." in Path(row["rel_path"]).parts):
            raise ValueError("牌谱索引含无效或重复的条目，已保留原文件。")
        seen.add(row["id"])
    return data


def _save_index_unlocked(entries: List[dict]):
    _ensure_dirs()
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=INDEX_PATH.parent,
                                      prefix="index-", suffix=".tmp", delete=False)
    try:
        with tmp:
            # Avoid a Python write per token in a large multi-season index.
            tmp.write(json.dumps(entries, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, INDEX_PATH)
    except Exception:
        Path(tmp.name).unlink(missing_ok=True)
        raise


def _remove_unused(rel_path, entries):
    # Some legacy snapshots shared a same-second filename.
    path = REPLAYS_DIR / rel_path
    if not any(REPLAYS_DIR / e["rel_path"] == path for e in entries):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _publish_unlocked(entries, entry, raw):
    """Write to an unused path, then atomically publish the new index."""
    base = Path(entry["rel_path"])
    name = base
    reserved = {Path(e["rel_path"]) for e in entries}
    while True:
        if name not in reserved:
            try:
                stream = (REPLAYS_DIR / name).open("xb")
                break
            except FileExistsError:
                pass
        name = base.with_name(f"{base.stem}_{uuid.uuid4().hex[:8]}{base.suffix}")
    try:
        with stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        entry.update(rel_path=name.as_posix(), filename=name.name)
        _save_index_unlocked([entry, *entries])
    except Exception:
        _remove_unused(name, entries)
        raise


def _replay_origin(review, fallback):
    """Preserve where the log came from independently of the engine it uses."""
    source = {
        "天凤": "tenhou", "tenhou": "tenhou",
        "雀魂": "majsoul", "majsoul": "majsoul", "mjsoul": "majsoul",
        "喵之一手": "dojo", "道场": "dojo", "dojo": "dojo",
    }.get(review.get("source"), fallback.get("source", "majsoul"))
    fields = {"source": source}
    for field in ("ruleset", "game_mode"):
        value = review.get(field) or fallback.get(field)
        if value:
            fields[field] = value
    return fields


def _positive_id(value):
    if type(value) is int or (isinstance(value, str) and re.fullmatch("[0-9]{1,10}", value)):
        number = int(value)
        if 0 < number < 2**32:
            return number
    return None


def account_key(value) -> str:
    """Stable grouping token. Pseudonymous, not a secret or an access credential."""
    number = _positive_id(value)
    if number is None:
        return ""
    return hashlib.sha256(f"majsoul:pov:v1:{number}".encode("ascii")).hexdigest()[:24]


def _start_seconds(value):
    # Some exporters use milliseconds. Never infer a start from the archive date.
    if isinstance(value, str) and re.fullmatch("[0-9]{10}([0-9]{3})?", value):
        value = int(value)
    if type(value) is not int:
        return None
    if value >= 10**12:
        value //= 1000
    return value if 1483228800 <= value < 4102444800 else None


def _object(value):
    return value if isinstance(value, dict) else {}


def _scope_fields(parsed, pov, detected):
    """Verify the account at the saved seat, using the same seat order as review_paipu."""
    fields = {"account_key": "", "start_time": None, "room_id": None}
    if not isinstance(parsed, dict):
        return fields
    if isinstance(parsed.get("dojo_majsoul"), dict):
        # Converted reports may use local player indices or masked IDs. An exact
        # UUID + confirmed POV join in StudyPlan can supply the missing fields.
        return fields
    head = _object(parsed.get("head"))
    meta = _object(_object(head.get("config")).get("meta"))
    fields["room_id"] = _positive_id(meta.get("modeId") or meta.get("mode_id"))
    fields["start_time"] = _start_seconds(head.get("startTime") or head.get("start_time"))
    identity = account_key(head.get("accountId") or head.get("account_id"))
    players = head.get("players")
    if (not identity or detected is False or type(pov) is not int or pov not in range(4)
            or not isinstance(players, list)):
        return fields
    try:
        people = by_seat(players, ordered=True)
    except ValueError:
        return fields
    keys = [account_key(p.get("accountId") or p.get("account_id")) for p in people]
    if keys[pov] == identity and keys.count(identity) == 1:
        fields["account_key"] = identity
    return fields


@lru_cache(maxsize=1024)
def _read_scope(path, mtime_ns, size, pov, detected):
    # Cache only the three small derived fields, never hands, handles, or raw IDs.
    # A changed file, seat or detection status invalidates the lookup.
    limit = 64 * 1024 * 1024
    if size > limit:
        return _scope_fields(None, pov, detected)
    with path.open("rb") as stream:
        gzipped = stream.read(2) == b"\x1f\x8b"
        stream.seek(0)
        if gzipped:
            with gzip.GzipFile(fileobj=stream) as archive:
                raw = archive.read(limit + 1)
        else:
            raw = stream.read(limit + 1)
    parsed = json.loads(raw) if len(raw) <= limit else None
    return _scope_fields(parsed, pov, detected)


def _fill_scope(entry):
    """Supplement pre-5.2 rows in memory. A list request must never migrate the index."""
    if (entry.get("category") != "majsoul" or entry.get("source") != "majsoul"
            or all(k in entry for k in ("account_key", "room_id", "start_time"))):
        return
    fields = _scope_fields(None, None, False)
    seat = entry.get("pov_seat")
    if type(seat) is int and seat in range(4) and not entry.get("converted"):
        try:
            path = (REPLAYS_DIR / entry["rel_path"]).resolve()
            if path.is_relative_to(REPLAYS_DIR.resolve()):
                stat = path.stat()
                fields = _read_scope(path, stat.st_mtime_ns, stat.st_size, seat, entry.get("seat_detected") is not False)
        except (OSError, ValueError, EOFError, RecursionError, zlib.error):
            # Leave broken or unavailable logs isolated, without hiding valid games.
            pass
    entry.update(fields)


def turn_item(b, rd):
    return {
        "round_idx": b.get("round_idx", rd.get("idx", 0)),
        "ev_idx": b["ev_idx"],
        "label": rd.get("label", ""),
        "turn": b.get("turn", 0),
        "actual": b.get("actual_label") or "",
        "best": b.get("best_label") or "",
        "q_loss": b.get("q_loss"),
        "actual_idx": b.get("actual_idx"),
        "kind": "pass" if b.get("actual_idx") == 45 else b.get("kind"),
        **{key: b[key] for key in ("topic", "avoid_four", "step", "actual_tsumogiri") if key in b},
    }


def _compact_seats(seats):
    # Extract compact per-seat bad_moves summary for instant right-sidebar accordion!
    compact_seats = []
    for s in seats:
        bads_flat = []
        mids = []
        rounds = s.get("rounds") or []
        for rd in rounds:
            for field, target in (("bad_moves", bads_flat), ("mid_moves", mids)):
                target.extend(turn_item(b, rd) for b in rd.get(field) or [] if isinstance(b.get("ev_idx"), int))
        compact_seats.append({
            "seat": int(s.get("seat", 0)),
            "name": str(s.get("name") or ""),
            "rank": int(s.get("rank", 1)),
            "score": int(s.get("score", 25000)),
            "overall_play": s.get("overall_play"),
            **{key: s[key] for key in REPORT_FIELDS if key in s},
            "overall_luck": s.get("overall_luck"),
            **({"by_kind": s["by_kind"]} if s.get("by_kind") else {}),
            **({"by_topic": s["by_topic"]} if "by_topic" in s else {}),
            "pending_count": s.get("pending_count", 0),
            "bad_count": len(bads_flat),
            "bads": bads_flat,
            **({"improvements": mids} if rounds and all("mid_moves" in rd for rd in rounds) else {}),
        })
    return compact_seats


def _keep_history(entry, old):
    if not old:
        return
    versions = ("ledger_version", "score_version", "model_tag")
    history = list(old.get("score_history", []))
    if any(entry.get(k) != old.get(k) for k in versions):
        history.append({k: old.get(k) for k in (*versions, "pov_seat", "overall_play", "bad_count", "seats")})
    if history:
        entry["score_history"] = history


def update_analysis(original: dict, review_res: dict, *, expected_raw=None) -> dict:
    """Commit scores atomically without renaming, replacing or exporting a replay."""
    seats = _compact_seats(review_res["seats"])
    selected = review_res.get("pov_seat") if review_res.get("seat_confirmed") else original["pov_seat"]
    pov = next(s for s in seats if s["seat"] == selected)
    with _locked_index():
        entries = _load_index_unlocked()
        entry = next((e for e in entries if not e.get("trashed_at") and e["id"] == original["id"]), None)
        on_disk = entry.copy() if entry else None
        if entry and "account_key" in original:
            _fill_scope(entry)
        if entry and expected_raw is not None:
            path = REPLAYS_DIR / entry["rel_path"]
            if not path.is_file() or path.read_bytes() != expected_raw:
                raise ValueError("评分期间原谱已变更或缺失，保留旧评分。")
        if entry != original:
            raise ValueError("牌谱在评分期间已变更，请刷新后重试")
        if review_res.get("seat_confirmed"):
            entry.update(pov_seat=selected, seat_confirmed=True)
        entry.update(**_replay_origin(review_res, original),
                     seats=seats, model_tag=review_res["model_tag"],
                     score_version=review_res.get("score_version"),
                     ledger_version=review_res.get("ledger_version"),
                     rank=pov["rank"], score=pov["score"], pov_name=pov["name"],
                     room=review_res.get("room") or original.get("room"),
                     overall_play=pov["overall_play"], bad_count=pov["bad_count"])
        if "seat_detected" in review_res:
            entry["seat_detected"] = (review_res["seat_detected"] is True
                                      and review_res.get("pov_seat") == original["pov_seat"])
        if entry.get("source") != "majsoul":
            for field in ("account_key", "room_id", "start_time"):
                entry.pop(field, None)
        else:
            if entry.get("seat_detected") is True and not entry.get("account_key"):
                # A previously unverified POV may have become verifiable on rescore.
                entry.pop("account_key", None)
            _fill_scope(entry)
            if entry.get("seat_detected") is False:
                entry["account_key"] = ""
        entry["wall_incomplete"] = review_res.get("wall_incomplete", False)
        _keep_history(entry, on_disk)
        # A fully recomputed score can match the archive exactly. A no-op
        # must not replace the index, but still goes through the conflict check.
        if entry != on_disk:
            _save_index_unlocked(entries)
        return entry


def associate_report(entry_id: str, game_id: str) -> dict:
    """Associate one ID-less local report without changing the replay or its scores."""
    with _locked_index():
        entries = _load_index_unlocked()
        target = next((e for e in entries if e["id"] == entry_id), None)
        if not target or target.get("trashed_at") or not target.get("converted") or target.get("category") != "majsoul":
            raise ValueError("未找到可关联的报告。")
        key = target.get("report_key") or target.get("ms_uuid") or ""
        if not re.fullmatch(r"review-[0-9a-f]{64}", key):
            raise ValueError("该牌谱已有来源编号，无需关联。")
        if any(e is not target and e.get("ms_uuid") == game_id for e in entries):
            raise ValueError("此对局已在牌谱库，未修改任何记录。")
        if target.get("ms_uuid") != game_id:
            target.pop("linked_start", None)
        target["report_key"] = key
        target["ms_uuid"] = game_id
        _save_index_unlocked(entries)
        return target


class UpgradeConflict(ValueError):
    """No file was changed; the purported original could not be verified."""


def _check_upgrade(old, previous, incoming, pov):
    from majsoul_bridge import paishan_to_wall_ids
    from review_paipu import load_paipu_bytes
    if old.get("seat_detected") and old.get("pov_seat") != pov:
        raise UpgradeConflict("原谱与已有报告的本人座位不同，已保留原记录。")
    try:
        a, b = load_paipu_bytes(previous), load_paipu_bytes(incoming)
        def openings(game):
            return [(r["chang"], r["ju"], r["ben"], r["scores_start"]) for r in game["rounds"]]
        if not b["rounds"] or b["pov_seat"] != pov or openings(a) != openings(b):
            raise UpgradeConflict("原谱与报告的局数、座位或开局分数不一致，已保留原记录。")
        for rd in b["rounds"]:
            paishan_to_wall_ids(rd.get("paishan") or "")
    except UpgradeConflict:
        raise
    except (ValueError, TypeError, KeyError, IndexError, OSError) as exc:
        raise UpgradeConflict("未能核对每局原牌山，请检查原谱完整性。已保留原记录。") from exc


def archive_majsoul(raw_bytes: bytes, review_res: dict, source_uuid: str = "", source: str = "majsoul",
                    *, upgrade_id: str = "", insert_only: bool = False) -> dict:
    """Archive a reviewed replay. Distinct confirmed Mahjong Soul POVs stay separate."""
    _ensure_dirs()
    decoded = gzip.decompress(raw_bytes) if raw_bytes.startswith(b"\x1f\x8b") else raw_bytes
    decoded = decoded.removeprefix(b"\xef\xbb\xbf")
    is_xml = decoded.lstrip()[:1] == b"<"
    try:
        parsed = {} if is_xml else json.loads(decoded)
    except Exception:
        parsed = {}
    ms_uuid = str(source_uuid or parsed.get("uuid") or _object(parsed.get("head")).get("uuid") or "").strip()
    short_id = _safe_name(ms_uuid.split("-")[-1] if ms_uuid else uuid.uuid4().hex[:6], 8)

    pov_seat = int(review_res.get("pov_seat", 0))
    seats = review_res.get("seats") or []
    pov_data = next((s for s in seats if int(s.get("seat", -1)) == pov_seat), seats[0] if seats else {})

    # Older callers supplied only a room label or uploaded raw XML.
    if is_xml or (source == "majsoul" and str(review_res.get("room") or "").startswith("天凤")):
        source = "tenhou"
    origin = _replay_origin(review_res, {"source": source})
    scope = (_scope_fields(parsed, pov_seat, review_res.get("seat_detected"))
             if origin["source"] == "majsoul" else {})
    room = str(review_res.get("room") or {
        "tenhou": "天凤", "dojo": "喵之一手",
    }.get(origin["source"], "雀魂")).strip()
    rank = int(pov_data.get("rank", 1))
    play_sc = pov_data.get("overall_play")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ext = ".mjlog" if is_xml else ".json"
    fname = f"{ts}_{_safe_name(room, 10)}_{rank}位_操作{play_sc if play_sc is not None else '无'}_{short_id}{ext}"
    rel_path = f"majsoul/{fname}"

    entry_id = f"ms_{short_id}_{uuid.uuid4().hex[:6]}"
    with _locked_index():
        entries = _load_index_unlocked()
        if any(e.get("trashed_at") and (e["id"] == upgrade_id or
               (ms_uuid and ms_uuid in (e.get("ms_uuid"), e.get("report_key")))) for e in entries):
            raise UpgradeConflict("该场已在回收站，请先恢复原记录。")
        replaced = []
        previous_entry = None
        report_key = None
        if insert_only:
            # Re-check inside the cross-process index lock. Another tab may have
            # published this game while the background worker was scoring it.
            if not ms_uuid or upgrade_id or any(
                    ms_uuid.lower() in (str(e.get("ms_uuid")).lower(), str(e.get("report_key")).lower())
                    for e in entries):
                raise UpgradeConflict("该对局已有记录，请刷新目录。所有原记录均已保留。")
        if upgrade_id:
            candidate = next((x for x in entries if x["id"] == upgrade_id), None)
            if (not candidate or not candidate.get("converted") or not ms_uuid
                    or candidate.get("ms_uuid") != ms_uuid or not scope.get("account_key")
                    or not (REPLAYS_DIR / candidate["rel_path"]).is_file()):
                raise UpgradeConflict("所选记录已改变或原谱缺少本人身份，已保留原记录。")
        # Deduplicate by UUID, keeping different identified native POVs and their
        # review history intact. An unverified replacement must not erase one.
        if ms_uuid:
            for old in list(entries):
                if old.get("category") != "majsoul":
                    continue
                if upgrade_id and old["id"] != upgrade_id:
                    continue
                if old.get("report_key") == ms_uuid and (REPLAYS_DIR / old["rel_path"]).is_file():
                    return old
                if old.get("ms_uuid") == ms_uuid:
                    # An online conversion never replaces an existing native log
                    # (including a userscript upload that raced with this download).
                    present = (REPLAYS_DIR / old["rel_path"]).is_file()
                    if isinstance(parsed.get("dojo_majsoul"), dict) and present:
                        return old
                    if old.get("converted") and present and (upgrade_id or "rounds" in parsed):
                        if not scope.get("account_key"):
                            raise UpgradeConflict("原谱缺少本人身份，未替换现有报告。")
                        _check_upgrade(old, (REPLAYS_DIR / old["rel_path"]).read_bytes(), raw_bytes, pov_seat)
                    if scope and old.get("source") == "majsoul" and present:
                        previous = dict(old)
                        _fill_scope(previous)
                        if previous.get("account_key") and not scope["account_key"]:
                            return old
                        verified = previous.get("account_key") or old.get("seat_detected") is True
                        if scope["account_key"] and verified:
                            if old.get("pov_seat") != pov_seat:
                                continue
                            if previous.get("account_key") and previous["account_key"] != scope["account_key"]:
                                raise ValueError("牌谱的对局号和座位对应另一个账号，已保留原记录")
                    # A manually linked ID-less report should still deduplicate
                    # after a native log replaces it under the game UUID.
                    old_key = old.get("report_key")
                    if isinstance(old_key, str) and re.fullmatch(r"review-[0-9a-f]{64}", old_key):
                        report_key = old_key
                    previous_entry = old
                    replaced.append(old["rel_path"])
                    entry_id = old["id"]
                    entries.remove(old)

        entry = {
            "id": entry_id,
            "category": "majsoul",
            **origin,
            "ms_uuid": ms_uuid,
            "filename": fname,
            "rel_path": rel_path,
            "created_at": int(time.time()),
            "time_str": datetime.now().strftime("%m-%d %H:%M"),
            "room": room,
            "pov_seat": pov_seat,
            "pov_name": str(pov_data.get("name") or ""),
            "rank": rank,
            "score": int(pov_data.get("score", 25000)),
            "overall_play": play_sc,
            "bad_count": int(pov_data.get("bad_moves", 0)),
            "model_tag": review_res.get("model_tag"),
            "score_version": review_res.get("score_version"),
            "ledger_version": review_res.get("ledger_version"),
            "seats": _compact_seats(seats),
        }
        if isinstance(parsed.get("dojo_majsoul"), dict):
            entry["converted"] = True
            entry["seat_detected"] = parsed["dojo_majsoul"].get("seat_detected", False)
        if "seat_detected" in review_res:
            entry["seat_detected"] = review_res["seat_detected"] is True
        entry["wall_incomplete"] = review_res.get("wall_incomplete", False)
        if review_res.get("seat_confirmed"):
            entry["seat_confirmed"] = True
        entry.update(scope)
        if report_key:
            entry["report_key"] = report_key
        _keep_history(entry, previous_entry)
        _publish_unlocked(entries, entry, raw_bytes)
        for path in replaced:
            _remove_unused(path, [entry, *entries])
    return entry


def save_dojo_snapshot(payload: dict, category: str) -> dict:
    """Save a Dojo puzzle or live-play snapshot JSON into `replays/puzzles/` or `replays/plays/`."""
    _ensure_dirs()
    cat = "puzzle" if category == "puzzle" else "play"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    rd_lbl = (payload.get("round") or {}).get("label") or "东1局"
    turn = (payload.get("round") or {}).get("turn") or 0
    if cat == "puzzle":
        stage = payload.get("stage") or "一念之间"
        fname = f"{ts}_{_safe_name(stage, 10)}_{_safe_name(rd_lbl, 8)}_第{turn}巡.json"
        title = f"{rd_lbl} · 第{turn}巡"
        subtitle = stage
    else:
        sc = (payload.get("self") or {}).get("score")
        sc_str = f"{sc}点" if sc is not None else ""
        fname = f"{ts}_{_safe_name(rd_lbl, 8)}_第{turn}巡_{_safe_name(sc_str, 10)}.json"
        title = f"{rd_lbl} · 第{turn}巡"
        subtitle = sc_str or "实战存档"

    sub_name = "puzzles" if cat == "puzzle" else "plays"
    rel_path = f"{sub_name}/{fname}"
    entry_id = f"{cat[:2]}_{uuid.uuid4().hex[:10]}"

    with _locked_index():
        entries = _load_index_unlocked()
        raw = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
        entry = {
            "id": entry_id,
            "category": cat,
            "filename": fname,
            "rel_path": rel_path,
            "created_at": int(time.time()),
            "time_str": datetime.now().strftime("%m-%d %H:%M"),
            "title": title,
            "subtitle": subtitle,
        }
        _publish_unlocked(entries, entry, raw)
    return entry


@lru_cache(maxsize=256)
def _legacy_section(path, stamp, size):
    """Classify pre-source archives. Only the section name is cached."""
    limit = 24 * 1024 * 1024
    if size > limit:
        return None
    with path.open("rb") as f:
        compressed = f.read(2) == bytes((31, 139))
        f.seek(0)
        if compressed:
            with gzip.GzipFile(fileobj=f) as g:
                raw = g.read(limit + 1)
        else:
            raw = f.read(limit + 1)
    if len(raw) > limit:
        return None
    if raw.lstrip().startswith(b"<mjloggm"):
        return "tenhou"
    doc = _object(json.loads(raw))
    if doc.get("format") == "dojo_mjai":
        return "play"
    if isinstance(doc.get("dojo_majsoul"), dict):
        return "majsoul"
    if "rounds" in doc and "head" in doc:
        return "majsoul"
    if "log" in doc and "name" in doc:
        return "tenhou"
    return None


def library_section(entry):
    """Storage category majsoul includes every full game, even local AI."""
    cat = entry.get("category")
    if cat != "majsoul":
        return "play" if cat == "play" else "puzzle"
    source = entry.get("source")
    uid = str(entry.get("ms_uuid") or "").lower()
    room = str(entry.get("room") or "")
    if (source in ("dojo", "play", "local") or uid.startswith(("dojo_", "dojo-"))
            or entry.get("format") == "dojo_mjai" or room.startswith(("喵之一手", "道场"))):
        return "play"
    if source == "tenhou" or uid.startswith("tenhou-") or room.startswith("天凤"):
        return "tenhou"
    if not source and entry.get("rel_path"):
        try:
            path = (REPLAYS_DIR / entry["rel_path"]).resolve()
            if path.is_relative_to(REPLAYS_DIR.resolve()) and path.is_file():
                stat = path.stat()
                detected = _legacy_section(path, stat.st_mtime_ns, stat.st_size)
                if detected:
                    return detected
        except (OSError, ValueError, EOFError, RecursionError, zlib.error):
            pass
    if source in ("majsoul", "mjsoul", "雀魂") or (not source and (
            entry.get("converted") or entry.get("ruleset") == "mjsoul" and uid)):
        return "majsoul"
    return "other"


def real_match(entry):
    return (library_section(entry) == "majsoul" and entry.get("source") == "majsoul"
            and entry.get("ruleset") == "mjsoul")


def personal_candidate(entry, owner):
    """Converted reports still need a matching seat, table and result in the owner's catalog."""
    if (not owner or not real_match(entry) or entry.get("seat_detected") is not True
            or type(entry.get("pov_seat")) is not int or entry["pov_seat"] not in range(4)):
        return False
    key = entry.get("account_key")
    return key == owner or bool(entry.get("converted") and not key)


def library_order(entry):
    """Newest starts first. A linked clock is display metadata, never a player identity."""
    saved = _start_seconds(entry.get("created_at")) or 0
    start = _start_seconds(entry.get("start_time"))
    linked = _object(entry.get("linked_start"))
    if (not start and entry.get("converted") and entry.get("ms_uuid")
            and linked.get("uuid") == entry["ms_uuid"]):
        start = _start_seconds(linked.get("start_time"))
    if not start and (entry.get("category") in ("play", "puzzle") or entry.get("source") == "dojo"):
        start = saved
    # Unknown external times stay after all dated games, even for new imports.
    return (start or 0, saved)


def list_entries(category: str = "all") -> List[dict]:
    """Hide unavailable files without changing the index on a read."""
    with _locked_index():
        entries = _load_index_unlocked()
        kept = [e for e in entries if not e.get("trashed_at") and (REPLAYS_DIR / e["rel_path"]).is_file()]
    if category in ("majsoul", "puzzle", "play"):
        kept = [e for e in kept if e.get("category") == category]
    for entry in kept:
        _fill_scope(entry)
    return kept


@contextmanager
def locked_entry_bytes(entry_id: str):
    """Keep the event source stable through a short review progress commit."""
    with _locked_index():
        entries = _load_index_unlocked()
        meta = next((e for e in entries if not e.get("trashed_at") and e.get("id") == entry_id), None)
        if not meta:
            raise FileNotFoundError("未找到该牌谱记录")
        fpath = REPLAYS_DIR / meta["rel_path"]
        if not fpath.is_file():
            raise FileNotFoundError("本地牌谱文件已被移除")
        yield meta, fpath.read_bytes()


def load_entry_bytes(entry_id: str) -> Tuple[dict, bytes]:
    with locked_entry_bytes(entry_id) as payload:
        return payload


def matching_archive(raw):
    """Opening a backup must never replace an existing live match or its POV."""
    with _locked_index():
        for e in _load_index_unlocked():
            if e.get("category") != "majsoul":
                continue
            path = REPLAYS_DIR / e["rel_path"]
            try:
                if path.stat().st_size != len(raw) or path.read_bytes() != raw:
                    continue
            except FileNotFoundError:
                continue
            if e.get("trashed_at"):
                raise UpgradeConflict("该场已在回收站，请恢复原记录。")
            _fill_scope(e)
            return e


def trash_entries():
    with _locked_index():
        return [e for e in _load_index_unlocked() if e.get("trashed_at")]


def delete_entry(entry_id: str, expected="") -> bool:
    return _set_trashed(entry_id, True, expected)


def restore_entry(entry_id: str) -> bool:
    return _set_trashed(entry_id, False)


def _set_trashed(entry_id, deleting, expected=""):
    # The same atomic index owns live and trashed references. Neither a shared
    # filename nor a cache/progress key is released while a replay is hidden.
    with _locked_index():
        entries = _load_index_unlocked()
        meta = next((e for e in entries if e["id"] == entry_id), None)
        if not meta or bool(meta.get("trashed_at")) == deleting:
            return False
        path = REPLAYS_DIR / meta["rel_path"]
        if not path.is_file() or (expected and hashlib.sha256(path.read_bytes()).hexdigest() != expected):
            raise ValueError("原文件缺失或已更换，请刷新后重试。")
        if deleting:
            meta["trashed_at"] = int(time.time())
        else:
            del meta["trashed_at"]
        _save_index_unlocked(entries)
        return True
