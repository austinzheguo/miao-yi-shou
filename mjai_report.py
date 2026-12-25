"""Import a user's existing mjai.ekyu.moe report as plain Tenhou 6 data.

The KillerDucky viewer reads ?data=/report/...json. Classic reports include
one JSON textarea per hand. No page scripts, iframes or external assets run.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.parse import parse_qs, urlsplit

from majsoul_fetch import GAME_ID


_HOST = "mjai.ekyu.moe"
_PATH = re.compile(r"/report/[A-Za-z0-9_-]{1,128}\.(?:json|html?)")
_LIMIT = 24 * 1024 * 1024
_TILES = {*range(11, 20), *range(21, 30), *range(31, 40), *range(41, 48), 51, 52, 53}
_BAD_URL = "请粘贴 mjai.ekyu.moe 的 KillerDucky 检讨结果链接，或该站的 JSON / HTML 报告链接。"
_TOO_LARGE = "检讨报告超过 24 MiB，已停止导入。"
_NO_LOG = "报告没有逐局牌谱。请用 KillerDucky 结果链接、报告 JSON 或经典界面保存的完整 HTML。"
_BAD_LOG = "报告中的四人牌谱不完整或格式不正确，请重新保存完整的检讨报告。"


def parse_report_url(raw: str) -> str:
    """Rebuild a fixed-origin report URL. Never follow arbitrary data URLs."""
    if not isinstance(raw, str) or len(raw) > 4096:
        raise ValueError(_BAD_URL)
    text = raw.strip(" \t\n\r“”‘’「」<>\"'")
    if re.search(r"[\x00-\x20\x7f\\]", text):
        raise ValueError(_BAD_URL)
    try:
        url = urlsplit(text)
        query = parse_qs(url.query, keep_blank_values=True, max_num_fields=32)
    except ValueError:
        raise ValueError(_BAD_URL) from None
    if url.scheme != "https" or url.netloc.lower() != _HOST:
        raise ValueError(_BAD_URL)
    path = url.path
    if path in ("/killerducky", "/killerducky/", "/killerducky/index.html"):
        values = query.get("data", [])
        if len(values) != 1 or not values[0].endswith(".json"):
            raise ValueError(_BAD_URL)
        path = values[0]
    if not _PATH.fullmatch(path):
        raise ValueError(_BAD_URL)
    return "https://" + _HOST + path


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_report(raw_url: str) -> dict:
    """Read one report from the review site. Never submit a new review."""
    request = urllib.request.Request(parse_report_url(raw_url), headers={
        "Accept": "application/json, text/html",
        "Accept-Encoding": "identity",
        "User-Agent": "Meow-Dojo-Miai/4.1.0",
    })
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=20) as response:
            raw = response.read(_LIMIT + 1)
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (404, 410):
            raise ValueError("检讨报告已过期或不存在，请检查结果链接或导入本地副本。") from None
        if exc.code == 429:
            raise ValueError("检讨网站暂时限流，请稍后再试。") from None
        raise ValueError("检讨网站未提供该报告，请检查链接或导入本地副本。") from None
    except (OSError, HTTPException):
        raise ValueError("无法下载检讨报告，请检查网络或导入本地副本。") from None
    return extract_report(raw)


class _Classic(HTMLParser):
    """Only textareas carry hand data. Read the seat from inert iframe metadata."""
    def __init__(self):
        super().__init__()
        self.hands = []
        self.seats = set()
        self.current = None

    def handle_starttag(self, tag, attrs):
        if tag == "textarea":
            if self.current is not None or len(self.hands) >= 100:
                raise ValueError(_BAD_LOG)
            self.current = []
        elif tag == "iframe":
            src = dict(attrs).get("src") or ""
            match = re.match(r"https://tenhou\.net/5/\?tw=([0-3])(?:#|&|$)", src)
            if match:
                self.seats.add(int(match[1]))

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == "textarea" and self.current is not None:
            self.hands.append(_json("".join(self.current)))
            self.current = None


def _json(text: str):
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("报告中的 JSON 无法解析，请检查文件是否完整。") from None


def _ints(items, count):
    return (isinstance(items, list) and len(items) == count
            and all(type(n) is int and abs(n) <= 1_000_000 for n in items))


def _check_hand(row):
    # The replay converter checks detailed tile, call and turn semantics.
    if (not isinstance(row, list) or len(row) != 17
            or not _ints(row[0], 3) or not _ints(row[1], 4)
            or not 0 <= row[0][0] < 16 or any(x < 0 for x in row[0][1:])):
        raise ValueError(_BAD_LOG)
    if not row[2]:
        raise ValueError("缺少宝牌指示牌，请更换完整报告。")
    for i in (2, 3, 4, 7, 10, 13):
        tiles = row[i]
        if (not isinstance(tiles, list) or (i == 2 and not tiles)
                or (len(tiles) > 5 if i < 4 else len(tiles) != 13)
                or any(type(n) is not int or n not in _TILES for n in tiles)):
            raise ValueError(_BAD_LOG)
    for moves in row[5:16:3] + row[6:16:3]:
        if not isinstance(moves, list) or len(moves) > 100:
            raise ValueError(_BAD_LOG)
        for v in moves:
            if type(v) is int and (v in _TILES or v in (0, 60)):
                continue
            if not isinstance(v, str) or not re.fullmatch(r"[0-9cpmkar]{2,9}", v):
                raise ValueError(_BAD_LOG)
    result = row[16]
    if (not isinstance(result, list) or not 1 <= len(result) <= 7
            or not isinstance(result[0], str) or not 1 <= len(result[0]) <= 80):
        raise ValueError(_BAD_LOG)
    if result[0] == "和了":
        if len(result) not in (3, 5, 7):
            raise ValueError(_BAD_LOG)
        for delta, detail in zip(result[1::2], result[2::2]):
            if (not _ints(delta, 4) or not isinstance(detail, list) or not 2 <= len(detail) <= 64
                    or any(type(v) is not int or not 0 <= v <= 3 for v in detail[:2])
                    or not all(type(v) is int or isinstance(v, str) and len(v) <= 256 for v in detail)):
                raise ValueError(_BAD_LOG)
    elif len(result) > 1 and (len(result) != 2 or not _ints(result[1], 4)):
        raise ValueError(_BAD_LOG)


def _merge(parts, seat):
    if not isinstance(parts, list) or not parts:
        raise ValueError(_NO_LOG)
    if len(parts) > 100:
        raise ValueError(_BAD_LOG)
    result = {"log": []}
    for part in parts:
        if not isinstance(part, dict):
            raise ValueError(_BAD_LOG)
        names, hands = part.get("name"), part.get("log")
        if (not isinstance(names, list) or len(names) != 4
                or not all(isinstance(n, str) and len(n) <= 128 for n in names)
                or names != result.get("name", names)
                or not isinstance(hands, list) or len(hands) != 1):
            raise ValueError(_BAD_LOG)
        result["name"] = names
        _check_hand(hands[0])
        result["log"].append(hands[0])
    rule = parts[0].get("rule")
    if isinstance(rule, str):
        rule = {"disp": rule}
    if isinstance(rule, dict):
        result["rule"] = {key: rule[key] for key in ("disp", "aka", "aka51", "aka52", "aka53", "doraCount", "dora_count")
                          if type(rule.get(key)) in (str, int, bool) and len(str(rule[key])) <= 128}
    scores = parts[-1].get("sc")
    if scores is not None:
        if (not isinstance(scores, list) or len(scores) != 8
                or any(type(x) not in (int, float) or not abs(x) <= 1_000_000 for x in scores)):
            raise ValueError(_BAD_LOG)
        result["sc"] = scores
    if seat is not None:
        if type(seat) is not int or not 0 <= seat <= 3:
            raise ValueError("检讨报告中的玩家座位无效。")
        result["_target_actor"] = seat
    try:
        json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except ValueError:
        raise ValueError(_BAD_LOG) from None
    return result


def clean_record(data: dict) -> dict:
    """Keep just the replay fields, never any service metadata or external grades."""
    names, hands = data.get("name"), data.get("log")
    if not isinstance(hands, list) or not 1 <= len(hands) <= 100:
        raise ValueError(_BAD_LOG)
    parts = [{"log": [hand], "name": names} for hand in hands]
    parts[0]["rule"] = data.get("rule")
    parts[-1]["sc"] = data.get("sc")
    return _merge(parts, data.get("_target_actor"))


def extract_report(raw_bytes: bytes) -> dict:
    """Extract only the replay. Existing grades and all reviewer markup are discarded."""
    if not isinstance(raw_bytes, bytes) or not raw_bytes:
        raise ValueError(_NO_LOG)
    if len(raw_bytes) > _LIMIT:
        raise ValueError(_TOO_LARGE)
    try:
        text = raw_bytes.decode("utf-8-sig").lstrip()
    except UnicodeDecodeError:
        raise ValueError("检讨报告需要使用 UTF-8 编码。") from None
    if text.startswith("<"):
        page = _Classic()
        try:
            page.feed(text)
            page.close()
        except (AssertionError, ValueError, RecursionError):
            raise ValueError(_BAD_LOG) from None
        if page.current is not None or len(page.seats) > 1:
            raise ValueError(_BAD_LOG)
        return _merge(page.hands, next(iter(page.seats), None))
    data = _json(text)
    if not isinstance(data, dict):
        raise ValueError(_NO_LOG)
    if "log" in data and "split_logs" not in data:
        return clean_record(data)
    parts = data.get("split_logs")
    replay = _merge(parts, data.get("player_id"))
    # Some reviewers suppress the log ID. Never derive one from player names.
    for candidate in (data.get("log_id"), parts[0].get("ref")):
        if isinstance(candidate, str) and (match := GAME_ID.fullmatch(candidate)):
            replay["_ms_uuid"] = match["uuid"].lower()
            break
    return replay
