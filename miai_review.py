"""Offline Miai C on completed four-player Jade South replays.

The unit of comparison is one concrete legal decision at a verified event
prefix. A cache is disposable, separate from saved practice history.
"""
from __future__ import annotations

from collections import Counter
import gzip
import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile
import zlib

import analysis_cache as cache
import paipu_store
from mahjong_engine import MiaiModel, mjai_to_deaka
import review_paipu as rp
from sync_catalog import Invalid, OWNER, validate

ENGINE = Path(__file__).resolve().parent / "weights" / "miai-c-2612"
WEIGHT = "riichi-4p-2612.safetensors"
CHECKSUMS = {
    WEIGHT: "00c647edef44bccef45b5df36ee5f2181fc6070bd26253968461dcb3892bae04",
    "libmikiri_c.dll": "05fbaa7621ad20c2f4413835cef278db6d99e83e970a221d30c8d3fa6fce783e",
    "mikiri-cli.exe": "bb3a63ba9df9982b2ea309442700778f39973a077a33664dda84ab32c0c50e8c",
    "mikiri.json": "7ddfeddcaea83c9843156706a66daade9a5738d6dc29e87ae626b3480c0a3871",
}
MODEL = "Miai C 2612"
VERSION = 1


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def check_engine():
    if any(sha((ENGINE / name).read_bytes()) != expected for name, expected in CHECKSUMS.items()):
        raise Invalid("本地 Mikiri 引擎或 Miai C 权重校验失败，请检查安装文件。")


def events_for(game, seat):
    if game.get("game_mode") != "4p-red-half" or game.get("ruleset") != "mjsoul":
        raise Invalid("仅支持已完结的雀魂四麻半庄。")
    yield {"type": "start_game", "id": seat}
    for rd in game["rounds"]:
        # The acting player's own discard frame is never an input to
        # their decision. The response frame must already include the reveal.
        events = rd["events"]
        for i, ev in enumerate(events):
            if ev["type"] == "dora" and rp.reaction_marker(events, i):
                continue
            if ev["type"] == "dahai" and (marker := rp.reaction_marker(events, i+1)):
                yield dict(marker)
            frame = ev.copy()
            if ev["type"] == "start_kyoku":
                frame["tehais"] = [hand if i == seat else ["?"] * 13 for i, hand in enumerate(ev["tehais"])]
            elif ev["type"] == "tsumo" and ev["actor"] != seat:
                frame["pai"] = "?"
            yield frame
    yield {"type": "end_game"}


def infer(game, seat):
    frames = list(events_for(game, seat))
    return run_frames(frames, seat)


def run_frames(frames, seat, *, east=False, timeout=600):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    proc = subprocess.run([str(ENGINE / "mikiri-cli.exe"), "--model", str(ENGINE / WEIGHT),
                           "--seat", str(seat), "--bot", "C", "--analyze", "--top-k", "64",
                           *(["--east-only"] if east else [])],
                          cwd=ENGINE, encoding="utf-8", capture_output=True, creationflags=flags,
                          input="".join(json.dumps(ev) + "\n" for ev in frames), timeout=timeout)
    lines = proc.stdout.splitlines()
    if proc.returncode or len(lines) != len(frames):
        raise Invalid("Miai 推理未完整返回，本场未写入。")
    return {i: choices for i, line in enumerate(lines) if (choices := json.loads(line)["top_k"])}


def action(move):
    kind = move["type"]
    if kind in ("none", "hora", "ryukyoku"):
        return (kind,)
    if kind == "ankan":
        return (kind, mjai_to_deaka(move["consumed"][0]))
    if kind == "reach_dahai":
        kind = "reach"
    if kind in ("chi", "pon"):
        return (kind, move["pai"], tuple(sorted(move["consumed"])))
    if kind in ("dahai", "reach", "daiminkan", "kakan"):
        return (kind, move["pai"])
    raise Invalid("遇到无法识别的模型动作。")


class Public:
    """Derived facts from public discards and own concealed hand only."""

    def __init__(self, events, seat):
        self.events, self.seat = events, seat
        self.cursor = 0
        self.rivers = [set() for _ in range(4)]
        self.accepted = set()
        self.hand = events[0]["tehais"][seat].copy()

    def advance(self, end):
        for ev in self.events[self.cursor:end]:
            actor = ev.get("actor")
            if actor == self.seat:
                self.hand = cache._hand_after(self.hand, ev)
            if ev["type"] == "reach_accepted" and actor != self.seat:
                self.accepted.add(actor)
            if ev["type"] == "dahai":
                tile = mjai_to_deaka(ev["pai"])
                self.rivers[actor].add(tile)
                for rival in self.accepted:
                    self.rivers[rival].add(tile)
        self.cursor = end

    def enrich(self, opt):
        if opt["type"] not in ("dahai", "reach"):
            return
        tile = opt["tile"]
        if self.accepted:
            opt["safe"] = all(mjai_to_deaka(tile) in self.rivers[i] for i in self.accepted)
        if self.hand and tile in self.hand:
            hand = self.hand.copy()
            hand.remove(tile)
            opt["after"] = cache._shape(hand)


def from_ledger(game, ledger):
    """Derive the review and exercise queue from the exact same scored turns."""
    seat = ledger["pov_seat"]
    states = {r["idx"]: Public(r["events"],seat) for r in game["rounds"]}
    turns=[]
    for d in ledger["decisions"]:
        h,e=d["round_idx"],d["ev_idx"]
        state=states[h]
        state.advance(e)
        opts=[o.copy() for o in d["options"]]
        for opt in opts:
            state.enrich(opt)
        order=sorted(range(4),key=lambda i:(-d["scores"][i],i))
        margin=d["scores"][order[2]]-d["scores"][order[3]]
        delayed=(e<len(state.events) and state.events[e-1]["type"]=="dahai"
                 and state.events[e]["type"]=="dora")
        marker = rp.reaction_marker(state.events, e) if delayed else None
        verified = bool(marker and d.get("reaction_dora") == marker["dora_marker"]
                        and not d.get("pending_teacher"))
        if verified:
            delayed = False
        turns.append(dict(**({"reaction_dora":d["reaction_dora"]} if verified else {}),
            hand=h,event=e,turn=d["turn"],topic=d["topic"],avoid=d["avoid_four"],
            rank=order.index(seat)+1,margin=margin,open=d["melds"][seat],threats=len(state.accepted),
            sh=d["shanten"],actual=d["actual_pos"],best=0,options=opts,delayed=delayed,bad=d["is_bad"]))
    return dict(turns=turns,hands=[dict(label=r["label"],ben=r["ben"]) for r in ledger["rounds"]])


def identity(entry, raw, record):
    return identity_for_digest(entry, sha(raw), record)


def identity_for_digest(entry, digest, record):
    if (entry.get("converted") or entry.get("seat_detected") is False or entry.get("room_id") != 12
            or entry.get("ms_uuid") != record["uuid"] or entry.get("pov_seat") != record["seat"]
            or entry.get("start_time") != record["start_time"] or entry.get("score") != record["scores"][record["seat"]]
            or entry.get("account_key") != paipu_store.account_key(OWNER)):
        raise Invalid("这份原谱无法确认本人视角或玉南场次。")
    key = [VERSION, MODEL, CHECKSUMS, record, entry["id"], cache.signature_for_digest(entry, digest)]
    return sha(json.dumps(key, sort_keys=True).encode())


def location(key):
    return paipu_store.REPLAYS_DIR / "miai-c-2612" / (key + ".json.gz")


def save(key, result):
    path = location(key)
    path.parent.mkdir(exist_ok=True, parents=True)
    data = json.dumps(dict(key=key, **result), ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(gzip.compress(data, compresslevel=3))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def read(key):
    try:
        doc = json.loads(gzip.decompress(location(key).read_bytes()))
        if doc["key"] == key and doc["turns"] and doc["hands"]:
            return doc
    except (KeyError, ValueError, TypeError, OSError, EOFError, zlib.error):
        pass
    return None


def publish_scored(record, entry, raw, game, ledger):
    """Make one verified game available immediately after scoring.

    Use the exact stored POV ledger and masked decisions. The catalog, raw
    source and score identity must pass the same checks as a library rebuild.
    """
    key = identity(entry, raw, record)
    if (not ledger or ledger.get("digest") != sha(raw)
            or ledger.get("pov_seat") != entry["pov_seat"] or ledger.get("primary") != MODEL):
        raise Invalid("评分与原谱或座位不符。")
    if read(key):
        return
    validate(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw, record, 12)
    cache._verify(entry, ledger["decisions"])
    save(key, from_ledger(game, ledger))


def analyze(record, entry, raw, key):
    validate(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw, record, 12)
    ledger = cache.get(entry, raw)
    if not ledger:
        raise Invalid("请在雀魂同步页先完成 Miai C 逐巡复盘。")
    cache._verify(entry, ledger["decisions"])
    game = rp.load_paipu_bytes(raw)
    doc = from_ledger(game,ledger)
    save(key, doc)
    return doc
