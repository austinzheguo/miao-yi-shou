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
                        and _catalog(row) == catalog):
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
