"""Strictly typed match metadata shared by the server and isolated login process."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from player_profile import OWNER
ROOMS = {9: "金南", 12: "玉南", 16: "王座南"}
LIMITS = (50, 200, 500, 0)
UUID = re.compile(r"(?:\d{6}-)?[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", re.ASCII)
MAX_BYTES = 24 * 1024 * 1024
CN = timezone(timedelta(hours=8))


class Invalid(ValueError):
    """User-facing messages here contain only constant text."""


def row(record):
    key, start, seat, scores = (record.get(k) for k in ("uuid", "start_time", "seat", "scores"))
    if not (type(key) is str and UUID.fullmatch(key) and type(start) is int and 1483228800 <= start < 4102444800
            and type(seat) is int and 0 <= seat <= 3 and type(scores) is list and len(scores) == 4
            and all(type(v) is int and abs(v) <= 10**6 for v in scores) and sum(scores) == 100000):
        raise Invalid("对局编号、开局时间、座位或终局分数异常，保留原目录。")
    return dict(uuid=key, start_time=start, seat=seat, scores=scores)


def merge(*groups):
    existing = {}
    for group in groups:
        for record in group:
            item = row(record)
            if existing.setdefault(item["uuid"], item) != item:
                raise Invalid("同一对局的座位、时间或分数发生冲突，已保留原目录。")
    return sorted(existing.values(), key=lambda r: (-r["start_time"], r["uuid"]))


def game_row(game, room):
    if game.config.meta.mode_id != room:
        return None
    players = {p.seat: p.account_id for p in game.accounts}
    scores = {p.seat: p.part_point_1 for p in game.result.players}
    if not (game.config.category == 2 and game.config.mode.mode == 2 and game.end_time >= game.start_time
            and len(game.accounts) == len(game.result.players) == len(set(players.values())) == 4
            and players.keys() == scores.keys() == set(range(4)) and OWNER in players.values()):
        raise Invalid("段位场清单未能核实四人南规则、本人身份或终局信息。")
    return row(dict(uuid=game.uuid.lower(), start_time=game.start_time,
                    seat=next(i for i, a in players.items() if a == OWNER),
                    scores=[scores[i] for i in range(4)]))


def validate(raw, match, room):
    try:
        if not 0 < len(raw) <= MAX_BYTES:
            raise Invalid("单场原谱不能超过 24 MiB。")
        d = json.loads(raw)
        h = d["head"]
        meta = h["config"]["meta"]
        modes = [meta[k] for k in ("modeId", "mode_id") if k in meta]
        players = {p["seat"]: p["accountId"] for p in h["players"]}
        scores = {p["seat"]: p["partPoint1"] for p in h["finalResults"]}
        if (room in ROOMS and d["uuid"] == h["uuid"] == match["uuid"]
                and h["accountId"] == players[match["seat"]] == OWNER
                and len(h["players"]) == len(h["finalResults"]) == len(set(players.values())) == 4
                and players.keys() == scores.keys() == set(range(4))
                and [scores[i] for i in range(4)] == match["scores"]
                and h["startTime"] == match["start_time"] and modes and all(m == room for m in modes)
                and h["config"]["category"] == 2 and h["config"]["mode"]["mode"] == 2
                and d["roundCount"] == len(d["rounds"]) > 0 and d["actionCount"] == len(d["actions"]) > 0):
            return
    except (KeyError, IndexError, TypeError, ValueError, RecursionError):
        pass
    raise Invalid("原谱与清单的房间、场次、本人座位、终局分数或事件不符，已停止。")


def when(seconds):
    return datetime.fromtimestamp(seconds, CN).strftime("%Y-%m-%d %H:%M:%S")
