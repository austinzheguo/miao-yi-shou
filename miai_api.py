"""Local-only refresh and read API for verified, completed games."""
from __future__ import annotations

from functools import lru_cache
import json
import logging
import threading

from fastapi import APIRouter, Depends, HTTPException, Response

import account_sync as sync
import miai_review as review
import paipu_store
from sync_catalog import Invalid, when

router = APIRouter(prefix="/api/miai", dependencies=[Depends(sync.guard)])
log = logging.getLogger(__name__)


def window(ref=""):
    records, _ = sync.catalog(12)
    selected = records[:200]
    if ref and not any(r["uuid"].endswith(ref) for r in selected):
        older = [r for r in records if r["uuid"].endswith(ref)]
        if len(older) == 1:
            selected = older
    return selected, sync.find_matches(12, selected)


def pending(record, entries):
    entry = entries.get(record["uuid"])
    if not entry:
        raise Invalid("缺少本人原谱")
    raw = review.cache.source_bytes(entry)
    return entry, raw, review.identity(entry, raw, record)


@lru_cache(maxsize=220)
def _bundle(key, modified, size):
    doc = review.read(key)
    if not doc:
        raise Invalid("待补算")
    from training_model import turn_grade
    for row in doc["turns"]:
        row["grade"] = turn_grade(row)
        # Column order shared with miai.js. Weights and gaps come from the same policy.
        row["options"] = [[o["label"], o["prob"], o["gap"], o["type"], o.get("safe"), o.get("after")]
                          for o in row["options"]]
    del doc["key"]
    return encode(doc)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


@router.get("/library")
def library(ref: str = "", single: bool = False):
    if single and not ref:
        raise HTTPException(400, "单场复盘需要指定牌谱。")
    if ref and (len(ref) != 12 or any(c not in "0123456789abcdef" for c in ref)):
        raise HTTPException(400, "无效的牌谱编号。")
    try:
        records, entries = window(ref)
    except (OSError, ValueError):
        raise HTTPException(503, "无法核对本机玉南目录。请先查看雀魂同步。") from None
    # Single-game requests receive the lightweight chooser without loading
    # unrelated logs or unpacking their policies.
    extra = b""
    if single:
        selected = [r for r in records if r["uuid"].endswith(ref)]
        if len(selected) != 1:
            raise HTTPException(409, "牌谱编号不存在或重复，请从牌谱库重新选择。")
        choices = [dict(ref=r["uuid"][-12:], at=when(r["start_time"]),
                        present=r["uuid"] in entries) for r in records]
        extra = b',"choices":' + encode(choices)
        records = selected
    parts = []
    for record in records:
        info = dict(at=when(record["start_time"]), ref=record["uuid"][-12:], seat=record["seat"])
        payload = b"null"
        try:
            entry, raw, key = pending(record, entries)
            info.update(id=entry["id"], stamp=review.sha(raw))
            stat = review.location(key).stat()
            payload = _bundle(key, stat.st_mtime_ns, stat.st_size)
        except Invalid as exc:
            info["issue"] = str(exc)
        except FileNotFoundError:
            info["issue"] = "待补算"
        except (OSError, ValueError, KeyError, TypeError):
            info["issue"] = "请核对原谱与 Miai C 评分"
        parts.append(encode(info)[:-1] + b',"data":' + payload + b'}')
    return Response(b'{"games":[' + b','.join(parts) + b'],"job":' + encode(worker.status()) + extra + b'}',
                    media_type="application/json")


class Worker:
    def __init__(self):
        self.lock = threading.RLock()
        self.pause = threading.Event()
        self.job = dict(running=False, message="", issues=[])
        self.refresh_again = False
        self.closing = False

    def status(self):
        with self.lock:
            return dict(self.job, issues=self.job["issues"][:])

    def start(self, *, automatic=False):
        with self.lock:
            if self.job["running"]:
                if automatic and not self.pause.is_set():
                    self.refresh_again = True
            elif not self.closing:
                self.pause.clear()
                self.job = dict(running=True, message="正在核对模型与本机玉南目录", issues=[], done=0, reused=0)
                threading.Thread(target=self._run, name="miai-review", daemon=True).start()
            return self.status()

    def stop(self, *, closing=False):
        with self.lock:
            self.closing |= closing
            self.refresh_again = False
            self.pause.set()
            if self.job["running"]:
                self.job["message"] = "已请求暂停，将完成当前牌谱。"
            return self.status()

    def _run(self):
        try:
            review.check_engine()
            root = paipu_store.REPLAYS_DIR / "miai-c-2612"
            root.mkdir(parents=True, exist_ok=True)
            with paipu_store.file_lock(root / "worker"):
                records, entries = window()
                for i, record in enumerate(records, 1):
                    if self.pause.is_set():
                        break
                    at = when(record["start_time"])
                    try:
                        entry, raw, key = pending(record, entries)
                        if review.read(key):
                            with self.lock:
                                self.job["reused"] += 1
                            continue
                        with self.lock:
                            if self.pause.is_set():
                                break
                            self.job["message"] = f"正在复盘第 {i} / {len(records)} 场 · {at}"
                        review.analyze(record, entry, raw, key)
                        with self.lock:
                            self.job["done"] += 1
                    except Exception as exc:
                        reason = str(exc) if isinstance(exc, Invalid) else "本场核验失败，保留原评分。"
                        log.warning("Miai review at %s: %s", at, type(exc).__name__)
                        with self.lock:
                            self.job["issues"].append(at + " · " + reason)
            msg = "已暂停，可继续补算。" if self.pause.is_set() else "本次核对结束。"
        except Exception as exc:
            msg = str(exc) if isinstance(exc, Invalid) else "未能启动本机复盘，请核对引擎文件和目录权限。"
        with self.lock:
            self.job.update(running=False, message=msg)
            if self.refresh_again:
                self.refresh_again = False
                self.start()


worker = Worker()


def after_sync():
    if (review.ENGINE / review.WEIGHT).is_file():
        worker.start(automatic=True)


@router.get("/status")
def status():
    return worker.status()


@router.post("/refresh")
def refresh():
    return worker.start()


@router.post("/pause")
def pause():
    return worker.stop()
