"""Library actions. Only full archives can contain untrusted private fields."""
import base64
import hashlib
import json
import sqlite3
from contextlib import closing

import paipu_store
from review_paipu import TILE_NAMES_37, load_paipu_bytes

FORMAT = "miao-replay-1"
LIMIT = 24 * 1024 * 1024


def label(e):
    return " · ".join(str(v) for v in (e.get("time_str"), e.get("title") or e.get("room"),
                       e.get("pov_name"), e["id"][-8:]) if v)


def _pinned(digest):
    path = paipu_store.REPLAYS_DIR / "training.sqlite3"
    if not path.exists():
        return 0, 0
    groups = cards = 0
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, field in (("jade_packs", "manifest"), ("jade_extra", "ref")):
            if table not in tables:
                continue
            for (value,) in db.execute(f"SELECT {field} FROM {table}"):
                refs = json.loads(value)
                if isinstance(refs, dict):
                    refs = [refs]
                n = sum(ref.get("digest") == digest for ref in refs)
                groups += bool(n)
                cards += n
    return groups, cards


def impact(entry, raw, items, progress):
    digest = hashlib.sha256(raw).hexdigest()
    try:
        groups, cards = _pinned(digest)
    except (sqlite3.Error, ValueError, AttributeError, TypeError) as exc:
        raise ValueError("无法核对训练题组") from exc
    return dict(ok=True, label=label(entry), digest=digest, groups=groups, cards=cards,
                mistakes=len(items), reviewed=sum(k in progress for k, _ in items))


def export(meta, raw, mode, seat):
    if meta["category"] != "majsoul" or seat not in range(4):
        raise ValueError("只能导出整场牌谱。")
    if mode == "full":
        if len(raw) > LIMIT:
            raise ValueError("文件过大")
        return dict(format=FORMAT, seat=seat, sha256=hashlib.sha256(raw).hexdigest(),
                    content=base64.b64encode(raw).decode("ascii"))
    # Build from typed primitives, never recursively redact a private object.
    # No initial hands, draws, ura, names, IDs, scores, links or wall order.
    game = load_paipu_bytes(raw)
    rounds = []
    for rd in game["rounds"]:
        actions = []
        for event in rd["events"]:
            kind = event["type"]
            if kind not in ("dahai", "chi", "pon", "daiminkan", "reach", "dora", "start_kyoku"):
                continue
            if kind in ("dora", "start_kyoku"):
                marker = event.get("dora_marker")
                if marker in TILE_NAMES_37:
                    actions.append(dict(type="dora", tile=marker))
                continue
            actor = event.get("actor")
            if type(actor) is not int or actor not in range(4):
                continue
            row = dict(type=kind, seat=actor)
            if kind != "reach":
                if event.get("pai") not in TILE_NAMES_37:
                    continue
                row["tile"] = event["pai"]
                if kind != "dahai":
                    row["shown"] = [v for v in event.get("consumed", []) if v in TILE_NAMES_37]
            actions.append(row)
        rounds.append(dict(number=len(rounds) + 1, actions=actions))
    return dict(format="miao-public-actions-1", rounds=rounds)


def unpack(doc):
    seat = doc.get("seat")
    if type(seat) is not int or seat not in range(4) or not isinstance(doc.get("content"), str):
        raise ValueError("整场备份缺少有效的座位或原谱。")
    raw = base64.b64decode(doc["content"], validate=True)
    if not raw or len(raw) > LIMIT or hashlib.sha256(raw).hexdigest() != doc.get("sha256"):
        raise ValueError("整场备份损坏，请重新导出。")
    return raw, seat
