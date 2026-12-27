"""Private, opt-in PIN verifier. No persisted sessions, temporary codes or plaintext."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
from time import monotonic

from fastapi import HTTPException


def private_file():
    # Keep it out of the project, replay archives and any browser-accessible path.
    root = Path(__file__).resolve().parent
    tag = hashlib.sha256(os.fsencode(os.path.normcase(root))).hexdigest()[:20]
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local and Path(local).is_absolute() else Path.home()/".local"/"share"
    return base/"MiaoYiShou"/tag/"phone-pin.json"


def valid(value):
    return isinstance(value, str) and re.fullmatch("[0-9]{6,12}", value) is not None


def derive(pin, salt):
    return hashlib.scrypt(pin.encode("ascii"), salt=salt, n=2**17, r=8, p=1,
                          dklen=32, maxmem=192*1024*1024)


@dataclass(frozen=True, repr=False)
class Record:
    generation: str = ""
    salt: bytes = b""
    digest: bytes = b""
    damaged: bool = False

    def accepts(self, pin):
        return bool(self.digest and valid(pin) and
                    secrets.compare_digest(derive(pin, self.salt), self.digest))

    @classmethod
    def create(cls, pin):
        generation = secrets.token_hex(16)
        if pin is None:
            return cls(generation)  # Disabling also invalidates previous setup permissions.
        salt = secrets.token_bytes(16)
        return cls(generation, salt, derive(pin, salt))


class Store:
    def __init__(self, path):
        self.path = path
        self.lock = asyncio.Lock()
        self.failed = self.blocked = 0
        self._key = secrets.token_bytes(32)
        self._issued = set()

    def load(self):
        if self.path is None:
            return Record()
        try:
            with self.path.open("rb") as f:
                raw = f.read(1025)
                if len(raw) > 1024:
                    raise ValueError
                data = json.loads(raw)
            if (not isinstance(data, dict) or data.get("format") != "scrypt-v1"
                    or set(data) != {"format", "generation", "salt", "digest"}
                    or not re.fullmatch("[a-f0-9]{32}", data["generation"])):
                raise ValueError
            salt, digest = bytes.fromhex(data["salt"]), bytes.fromhex(data["digest"])
            if (len(salt), len(digest)) not in ((16, 32), (0, 0)):
                raise ValueError
            return Record(data["generation"], salt, digest)
        except FileNotFoundError:
            return Record()
        except (OSError, ValueError, TypeError, RecursionError):
            return Record(damaged=True)

    def save(self, before, record):
        from paipu_store import file_lock
        path = self.path
        if path is None:
            raise OSError
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="ascii", dir=path.parent,
                                             prefix=".pin-", delete=False) as f:
                tmp = Path(f.name)
                json.dump(dict(format="scrypt-v1", generation=record.generation,
                               salt=record.salt.hex(), digest=record.digest.hex()), f)
                f.flush()
                os.fsync(f.fileno())
            with file_lock(path):
                if self.load() != before:
                    raise HTTPException(409, "设置已更新，请重新打开面板。")
                os.replace(tmp, path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)

    def temporary(self, pin):
        # In-memory only. Remember consumed temporary codes, including the one used to enroll.
        return hmac.digest(self._key, pin.encode("ascii"), "sha256")

    async def issue(self):
        async with self.lock:
            self.check_limit()
            while True:
                pin = f"{secrets.randbelow(1_000_000):06d}"
                tag = self.temporary(pin)
                if tag in self._issued:
                    continue
                record = self.load()
                if record.digest and await asyncio.to_thread(record.accepts, pin):
                    continue
                if record == self.load():
                    self._issued.add(tag)
                    return pin

    def check_limit(self):
        if monotonic() < self.blocked:
            raise HTTPException(429, "尝试次数过多，请等一分钟再试。")

    def incorrect(self, access):
        self.failed += 1
        if self.failed >= 5:
            self.blocked = monotonic()+60
            self.failed = 0
            if access:
                access.code = ""
            raise HTTPException(429, "已暂停一分钟，一次性码已失效。")
        raise HTTPException(403, "配对码不正确或已失效。")

    async def control(self, op, data, access, req, device=None):
        """Desktop authority comes only from the loopback control route. Recheck after slow work."""
        phone = device is not None
        def authorize():
            if phone and access.session(req) is not device:
                raise HTTPException(401, "授权已失效，请重新配对。")

        async with self.lock:
            authorize()
            record = self.load()
            enabled = bool(record.digest)
            initial = not phone or (device.setup == record.generation and not record.damaged)
            if op == "pin-status":
                return dict(configured=enabled, damaged=record.damaged, canSet=enabled or initial)
            if op not in ("pin-set", "pin-reset", "pin-disable") or (phone and op != "pin-set"):
                raise HTTPException(403, "请在电脑本机管理。")
            if op == "pin-disable":
                if data.get("confirm") is not True:
                    raise HTTPException(400, "请确认关闭固定码。")
                pin = None
            else:
                self.check_limit()
                if op == "pin-set" and (record.damaged or (not enabled and not initial)):
                    raise HTTPException(403, "请用电脑新生成的一次性码配对，或在电脑重置。")
                pin = data.get("pin")
                if not valid(pin) or pin != data.get("confirm"):
                    raise HTTPException(400, "请两次输入相同的 6 至 12 位数字。")
                if self.temporary(pin) in self._issued:
                    raise HTTPException(400, "请另设专用固定码，不能使用一次性码。")
                if op == "pin-set" and enabled:
                    old = data.get("old")
                    if not await asyncio.to_thread(record.accepts, old):
                        self.incorrect(access)
                    if old == pin:
                        raise HTTPException(400, "新码不能与原固定码相同。")
                elif op == "pin-set" and "old" in data:
                    raise HTTPException(409, "设置已更新，请重新打开面板。")
            updated = await asyncio.to_thread(Record.create, pin)
            authorize()
            self.save(record, updated)
            return dict(configured=bool(updated.digest))
