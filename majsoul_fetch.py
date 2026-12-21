"""Parse official replay links locally without downloading any record."""
from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass

GAME_HOSTS = {
    "game.maj-soul.com", "game.maj-soul.net",
    "game.mahjongsoul.com", "mahjongsoul.game.yo-star.com",
}
GAME_ID = re.compile(
    r"(?P<uuid>(?:[0-9]{6}-)?[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})"
    r"(?:_(?:a|s)?[0-9]{1,16})?(?:_[0-3])?", re.I | re.ASCII,
)


@dataclass(frozen=True)
class Share:
    uuid: str
    url: str


class FetchError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def parse_share(raw: str) -> Share:
    """Strip common share prefixes, quotes and escapes. Never fetch the pasted URL."""
    invalid = FetchError("请粘贴有效的雀魂官方牌谱链接，或包含「雀魂牌谱」的完整分享文字。", 400)
    if len(raw) > 4096:
        raise invalid
    text = raw.strip(" \n\t\r“”‘’「」『』\"'<>。")
    text = re.sub(r"^雀魂牌[譜谱]\s*[:：]\s*", "", text, flags=re.I)
    text = text.strip(" \n\t\r“”‘’「」『』\"'<>。").replace("\\:", ":").replace("\\/", "/")
    if any(c.isspace() or ord(c) < 32 for c in text) or "\\" in text:
        raise invalid
    if "://" not in text:
        text = "https://" + text
    try:
        url = urllib.parse.urlsplit(text)
        values = urllib.parse.parse_qs(url.query, keep_blank_values=True).get("paipu", [])
    except ValueError:
        raise invalid from None
    if (url.scheme not in {"https", "http"} or url.netloc.lower() not in GAME_HOSTS
            or url.path not in {"", "/", "/1/", "/1", "/index.html", "/1/index.html"}
            or len(values) != 1):
        raise invalid
    match = GAME_ID.fullmatch(values[0])
    if not match:
        raise invalid
    host = url.netloc.lower()
    base = "/1/" if host in {"game.maj-soul.com", "game.maj-soul.net"} else "/"
    return Share(match["uuid"].lower(), f"https://{host}{base}?paipu={values[0]}")
