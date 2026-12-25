"""Optional local match catalog. Never fetch data or send account IDs to the page."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import paipu_store

PATH = Path(__file__).resolve().parent / ".local" / "study-catalogs.json"
_ID = re.compile(r"[A-Za-z0-9-]{8,96}")


def _catalog(data):
    if not isinstance(data, dict):
        raise ValueError
    room, mode = data.get("room_id"), data.get("game_mode")
    uid = data.get("account_id")
    if (type(uid) is not int or uid <= 0 or type(room) is not int or room <= 0
            or mode not in ("4p-red-half", "4p-red-east")):
        raise ValueError
    as_of = date.fromisoformat(data["as_of"]).isoformat()
    records = {}
    for record in data["records"]:
        if not isinstance(record, dict):
            raise ValueError
        uuid, ts, seat = record["uuid"], record["start_time"], record["seat"]
        if (not isinstance(uuid, str) or not _ID.fullmatch(uuid)
                or type(ts) is not int or not 0 < ts < 10**10
                or type(seat) is not int or seat not in range(4)):
            raise ValueError
        row = dict(uuid=uuid, start_time=ts, seat=seat)
        if "scores" in record:
            scores = record["scores"]
            if (not isinstance(scores, list) or len(scores) != 4
                    or not all(type(x) is int and abs(x) <= 1000000 for x in scores)):
                raise ValueError
            order = sorted(range(4), key=lambda s: (-scores[s], s))
            row.update(scores=scores, score=scores[seat], rank=order.index(seat) + 1,
                       gap=scores[order[2]] - scores[order[3]])
            if any(k in record and record[k] != row[k] for k in ("score", "rank", "gap")):
                raise ValueError
        if records.setdefault(uuid, row) != row:
            raise ValueError
    if not records:
        raise ValueError
    key = paipu_store.account_key(uid)
    if not key:
        raise ValueError
    catalog = dict(account_key=key, room_id=room, game_mode=mode, as_of=as_of,
                   records=sorted(records.values(), key=lambda x: (-x["start_time"], x["uuid"])))
    # Optional aggregate only. Do not apply a historic total to a rolling window.
    stats = data.get("summary_200")
    if isinstance(stats, dict) and len(records) >= 200:
        fields = ("hands", "won", "lost", "opens", "loss_open")
        if (stats.get("ids") == [r["uuid"] for r in catalog["records"][:200]]
                and all(type(stats.get(k)) is int and stats[k] >= 0 for k in fields)
                and 200 <= stats["hands"] <= 20000
                and stats["won"] + stats["lost"] <= stats["hands"]
                and stats["loss_open"] <= min(stats["lost"], stats["opens"])
                and stats["opens"] <= stats["hands"]):
            catalog["summary_200"] = {k: stats[k] for k in fields}
    return catalog


def share_ref(catalog):
    """The optional public link suffix is used only in explicit replay links."""
    try:
        if PATH.stat().st_size <= 8 * 1024 * 1024:
            for row in json.loads(PATH.read_text(encoding="utf-8-sig")):
                ref = row.get("share_ref")
                if (isinstance(ref, str) and re.fullmatch(r"a[0-9]{1,14}", ref)
                        and (_catalog(row) == catalog or (catalog.get("rolling") and
                             all(_catalog(row)[k] == catalog[k] for k in ("room_id","game_mode","account_key"))))):
                    return ref
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    return ""


def load():
    """A corrupt optional snapshot must never block the actual replay library."""
    try:
        if PATH.stat().st_size > 8 * 1024 * 1024:
            raise ValueError
        data = json.loads(PATH.read_text(encoding="utf-8-sig"))
        if not isinstance(data, list):
            raise ValueError
        result = [_catalog(row) for row in data]
        if len({(r["account_key"], r["room_id"], r["game_mode"]) for r in result}) != len(result):
            raise ValueError
        return {"study_catalogs": result}
    except FileNotFoundError:
        return {"study_catalogs": []}
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return {"study_catalogs": [], "study_catalog_error": "本机对局目录无法核对，以下仅统计已入库牌谱。"}


# Keep the sync cursor independent from individual file imports. Only the view
# of recent games combines the three sources. The archive itself is immutable.
def _native_rows(entries):
    from sync_catalog import OWNER, row, Invalid
    account = paipu_store.account_key(OWNER)
    seen, conflict = {}, set()
    for e in entries:
        if (e.get("category") != "majsoul" or e.get("source") != "majsoul"
                or e.get("ruleset") != "mjsoul" or e.get("game_mode") != "4p-red-half"
                or e.get("account_key") != account or e.get("room_id") != 12
                or e.get("seat_detected") is not True or e.get("converted")):
            continue
        try:
            scores = {s["seat"]: s["score"] for s in e["seats"]}
            if len(e["seats"]) != 4:
                continue
            r = row(dict(uuid=e["ms_uuid"], seat=e["pov_seat"], start_time=e["start_time"],
                         scores=[scores[i] for i in range(4)]))
            if r["scores"][r["seat"]] != e.get("score"):
                continue
        except (KeyError, TypeError, Invalid):
            continue
        if seen.setdefault(r["uuid"], r) != r:
            conflict.add(r["uuid"])
    return [v for k, v in seen.items() if k not in conflict]


from functools import lru_cache


@lru_cache(maxsize=2)
def _indexed(path, stamp, size):
    return _native_rows(paipu_store.list_entries("majsoul"))


def combine(records, entries=None):
    from sync_catalog import merge
    if entries is None:
        try:
            p = paipu_store.INDEX_PATH
            info = p.stat()
            local = _indexed(str(p), info.st_mtime_ns, info.st_size)
        except FileNotFoundError:
            local = []
    else:
        local = _native_rows(entries)
    # A local conflict must not replace a known slot or shift the window.
    known = {r["uuid"] for r in records}
    return merge(records, [r for r in local if r["uuid"] not in known])


def current(entries=None):
    """Return the same confirmed Jade South slots for all consumers, including missing games."""
    import account_sync
    from sync_catalog import OWNER, Invalid, when
    doc = load()
    def target(c):
        return (c["account_key"], c["room_id"], c["game_mode"]) == (account_sync.ACCOUNT, 12, "4p-red-half")
    old = next((c for c in doc["study_catalogs"] if target(c)), None)
    try:
        records, checked = account_sync.catalog(12, entries=entries)
        if not records:
            return doc
        stamp = max(when(records[0]["start_time"])[:10], when(checked)[:10] if checked else "",
                    old["as_of"] if old else "")
        live = _catalog(dict(account_id=OWNER, room_id=12, game_mode="4p-red-half",
                             as_of=stamp, records=records))
    except (Invalid, ValueError, KeyError, TypeError, OSError):
        return dict(doc, study_catalog_error=doc.get("study_catalog_error") or
                    "同步清单未能核对。正在显示历史快照，请到雀魂同步检查。")
    live["rolling"] = True
    if old and live["records"][:200] == old["records"][:200] and "summary_200" in old:
        live["summary_200"] = old["summary_200"]
    return dict(doc, study_catalogs=[live, *(c for c in doc["study_catalogs"] if not target(c))])
