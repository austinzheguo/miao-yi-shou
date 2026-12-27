"""Opt-in account sync, independent of the frozen training catalog and answer store."""
from __future__ import annotations

from move_scoring import decision_counts

import json
import os
from pathlib import Path
from queue import Queue
import subprocess
import tempfile
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request

import analysis_cache
import paipu_store
import replay_intake
import study_catalog
from mahjong_engine import MiaiModel, Q_BAD_MIN
from puzzle_gen import get_puzzle_bank
from sync_catalog import Invalid, LIMITS, MAX_BYTES, OWNER, ROOMS, merge, validate, when

APP = Path(__file__).resolve().parent
CLIENT = APP.parent / "玉南批量补谱"
PYTHON = CLIENT / ".venv" / "Scripts" / "python.exe"
LOGIN = APP / "sync_login.py"
ACCOUNT = paipu_store.account_key(OWNER) or "unconfigured"


def available():
    return bool(OWNER) and all(p.is_file() for p in (PYTHON, LOGIN, CLIENT/"cn_client.py", CLIENT/"native_format.py",
                                     CLIENT/"main.py", CLIENT/"batch.py"))


def folder():
    return paipu_store.REPLAYS_DIR / "account-sync" / ACCOUNT


def staged(match):
    return folder() / (match["uuid"] + ".json")


def atomic(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def history_path(room):
    return folder() / f"history-{room}.json"


def checkpoint():
    """Persist the interrupted selection only. Never resume a connection at startup."""
    try:
        state = json.loads((folder()/"progress.json").read_bytes())
        if state["room"] in ROOMS and state["limit"] in LIMITS:
            return dict(room=state["room"], limit=state["limit"], stage="paused", running=False,
                        restored=True, issues=[], checked=0, planned=0, skipped=0, received=0, target=0, done=0,
                        message="上次同步未结束。可继续本机复盘，只有补缺谱才需要重新登录。")
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def catalog(room, incoming=None, *, entries=None, cursor=False):
    path = history_path(room)
    original = study_catalog.load()
    if original.get("study_catalog_error"):
        raise Invalid("原课程清单无法读取。请检查本机目录，现有数据已保留。")
    base = next((c["records"] for c in original["study_catalogs"] if c["account_key"] == ACCOUNT
                 and c["room_id"] == room and c["game_mode"] == "4p-red-half"), [])
    checked = 0
    previous = []
    if path.exists():
        try:
            doc = json.loads(path.read_bytes())
            if (doc["room"] != room or doc["account"] != ACCOUNT or type(doc["checked"]) is not int
                    or not 0 < doc["checked"] < 10**10):
                raise ValueError
            checked = doc["checked"]
            previous = merge(doc["records"])
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise Invalid("历史同步清单损坏，已停止写入。原训练目录不受影响。") from None
    records = merge(base, previous, incoming or [])
    if incoming is not None:
        checked = int(time.time())
        data = dict(room=room, account=ACCOUNT, checked=checked, records=merge(previous, incoming))
        atomic(path, json.dumps(data, separators=(",", ":")).encode())
    if room == 12 and not cursor:
        records = study_catalog.combine(records, entries)
    return records, checked


def find_matches(room, records):
    cat = dict(account_key=ACCOUNT, room_id=room, game_mode="4p-red-half", as_of="", records=records)
    return replay_intake._matches(cat)


def snapshot(room, limit, *, subset=None):
    records, checked = catalog(room)
    if subset is not None:
        records = [r for r in records if r["uuid"] in subset]
    records = records[:limit or None]
    entries = find_matches(room, records)
    occupied = {str(e.get(k)).lower() for e in paipu_store.list_entries("majsoul")
                for k in ("ms_uuid", "report_key") if e.get(k) and paipu_store.real_match(e)}
    ledgers = analysis_cache.get_many(entries.values())
    import training_model as teacher
    by_uuid={r["uuid"]:r for r in records} if room==12 else {}
    rows = []
    for index, record in enumerate(records, 1):
        uid = record["uuid"]
        entry = entries.get(uid)
        scores, seat = record["scores"], record["seat"]
        order = sorted(range(4), key=lambda i: (-scores[i], i))
        row = dict(index=index, at=when(record["start_time"]), seat=seat, rank=order.index(seat)+1,
                   score=scores[seat], status="missing")
        if entry:
            row.update(status="pending", entry_id=entry["id"])
            val = ledgers.get(entry["id"])
            if val:
                projected=teacher.ledger(entry,val,by_uuid)
                row.update(status="ready", hands=len(val["rounds"]), primary=projected.get("primary"),
                           **decision_counts(projected["decisions"]))
        elif uid in occupied:
            row["status"] = "conflict"
        elif staged(record).is_file():
            row["status"] = "saved"
        rows.append(row)
    return dict(rows=rows, checked=when(checked) if checked else "", room=room, limit=limit,
                model=teacher.TAG if any(r.get("primary") for r in rows) else MiaiModel.tag, bad=Q_BAD_MIN, available=available()), list(zip(records, rows)), entries


def make_child():
    return subprocess.Popen([str(PYTHON), "-I", "-B", str(LOGIN)], cwd=str(APP),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Manager:
    def __init__(self):
        self.on_jade_complete = None
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.job = dict(running=False, stage="idle", message="")
        self.thread = self.proc = self.importer = None

    def status(self):
        with self.lock:
            if self.job["stage"] == "idle" and (previous := checkpoint()):
                return previous
            return {**self.job, "issues": list(self.job.get("issues", []))}

    def update(self, **changes):
        with self.lock:
            self.job.update(changes)

    def increment(self, field):
        with self.lock:
            self.job[field] += 1

    def start(self, room, limit, source):
        with self.lock:
            if self.job["running"]:
                raise HTTPException(409, "已有同步任务在运行，请等待或暂停。")
            if source != "local" and not available():
                raise HTTPException(409, "未找到同目录下的玉南批量补谱组件。仍可继续本机复盘。")
            replay_intake.reserve_sync(True)
            self.cancel.clear()
            self.job = dict(running=True, room=room, limit=limit, source=source, stage="check",
                            message="核对原谱、本人视角和已有 Miai C 记录…", issues=[], stopping=False,
                            checked=0, skipped=0, target=0, received=0, planned=0, done=0,
                            current="", connected=False, started=when(int(time.time())))
            self.thread = threading.Thread(target=self.run, args=(room, limit, source),
                                           name="account-sync", daemon=True)
            try:
                self.thread.start()
            except BaseException:
                replay_intake.reserve_sync(False)
                self.job["running"] = False
                raise
            return self.status()

    def send(self, payload):
        with self.lock:
            if self.proc and not self.cancel.is_set():
                self.proc.stdin.write(json.dumps(payload).encode("ascii") + b"\n")
                self.proc.stdin.flush()

    def pause(self):
        with self.lock:
            if self.job["running"]:
                self.cancel.set()
                self.job["stopping"] = True
                if self.proc:
                    try:
                        self.proc.stdin.close()
                    except OSError:
                        pass
            return self.status()

    def prepare(self, room, limit, tasks, source, subset=None):
        doc, pairs, entries = snapshot(room, limit, subset=subset)
        need, ready, pending, conflicts = [], 0, [], []
        for match, item in pairs:
            state = item["status"]
            if state == "missing":
                if source != "local":
                    need.append(match)
            elif state == "conflict":
                conflicts.append(item["at"] + " 已有不同视角或未核实的记录，已保留。")
            elif state == "ready":
                ready += 1
            else:
                pending.append((room, match, entries.get(match["uuid"])))
        self.update(checked=len(pairs), skipped=ready, target=len(need), planned=len(need)+len(pending),
                    issues=conflicts[:20])
        for item in pending:
            tasks.put(item)
        return need

    def process(self, tasks):
        while True:
            item = tasks.get()
            if item is None:
                return
            if self.cancel.is_set():
                continue
            room, match, entry = item
            stamp = when(match["start_time"])
            self.update(current=stamp)
            path = staged(match)
            try:
                if entry:
                    raw = analysis_cache.source_bytes(entry)
                    with get_puzzle_bank().pause_background():
                        analysis_cache.analyze(entry, raw, cancel=self.cancel.is_set)
                else:
                    if path.stat().st_size > MAX_BYTES:
                        raise Invalid("原谱超过大小上限。")
                    raw = path.read_bytes()
                    validate(raw, match, room)
                    entry = self.importer(raw, match)
                if (entry.get("ms_uuid", "").lower() != match["uuid"] or entry.get("pov_seat") != match["seat"]
                        or not analysis_cache.get(entry, raw)):
                    raise Invalid("本场缓存未就绪，请继续本机复盘。")
                # Only retire a byte-identical staged file after both commits.
                if path.exists() and path.read_bytes() == raw and analysis_cache.source_bytes(entry) == raw:
                    path.unlink()
                self.increment("done")
            except analysis_cache.Cancelled:
                pass
            except Exception as exc:
                reason = str(exc) if isinstance(exc, Invalid) else "复盘未完成，请核对原谱或模型后继续本机复盘。"
                with self.lock:
                    self.job["issues"].append(stamp + " " + reason)
            finally:
                self.update(current="")

    def online(self, room, limit, source, tasks, known):
        base, _ = catalog(room, cursor=True)
        # For a covered window stop paging only on a full metadata match with
        # its newest known game. Unlimited history always requests every page.
        anchor = base[0] if source == "server" and limit and len(base) >= limit else None
        self.update(stage="login", message="请在独立登录窗口中确认本次同步。")
        with self.lock:
            if self.cancel.is_set():
                return
            proc = self.proc = make_child()
        try:
            plan = dict(room=room, limit=limit, source=source)
            if anchor:
                plan.update(anchor=anchor, known=[m["uuid"] for m in base[:limit]])
            self.send(plan)
            remaining = None
            while True:
                line = proc.stdout.readline(8*1024*1024)
                if not line.endswith(b"\n"):
                    raise Invalid("登录组件已退出。已保存的原谱可在本机继续复盘。")
                msg = json.loads(line)
                kind = msg["kind"]
                if kind == "error":
                    raise Invalid(msg["message"][:240])
                if kind == "paused":
                    self.cancel.set()
                    break
                if kind == "status":
                    self.update(message=msg["message"][:240])
                elif kind == "history" and remaining is None:
                    self.update(stage="download", message="核对本人场次，自动跳过已完成的复盘…", connected=True)
                    if source == "server":
                        rows = merge(msg["rows"])
                        if limit and len(rows) > limit:
                            raise Invalid("服务器返回了超出选择范围的清单。")
                        if not rows and catalog(room)[0]:
                            raise Invalid("服务器未返回这个房间的历史记录，保留本机清单。可改用按本机清单补谱。")
                        catalog(room, rows)
                        active = merge(rows, base[:limit])[:limit] if anchor in rows else rows
                        known = self.prepare(room, limit, tasks, source, {r["uuid"] for r in active})
                    remaining = list(reversed(known))
                    self.send(dict(ids=[m["uuid"] for m in known]))
                elif kind == "replay" and remaining:
                    match = remaining.pop()
                    if msg["uuid"] != match["uuid"] or not 0 < msg["size"] <= MAX_BYTES:
                        raise Invalid("返回的原谱顺序或大小异常，已停止。")
                    raw = proc.stdout.read(msg["size"])
                    validate(raw, match, room)
                    atomic(staged(match), raw)
                    self.increment("received")
                    tasks.put((room, match, None))
                elif kind == "done" and remaining == []:
                    break
                else:
                    raise Invalid("登录组件的数据与当前任务不符，已停止。")
        finally:
            with self.lock:
                self.proc = None
            try:
                proc.stdin.close()
            except OSError:
                pass
            proc.stdout.close()
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            self.update(connected=False)

    def execute(self, room, limit, source):
        tasks = Queue()
        worker = threading.Thread(target=self.process, args=(tasks,), name="account-miai", daemon=True)
        worker.start()
        try:
            known = None if source == "server" else self.prepare(room, limit, tasks, source)
            if source == "server" or known:
                self.online(room, limit, source, tasks, known)
        finally:
            self.update(stage="analyze", message="本机 Miai C 正在逐巡复盘，已结束网络阶段。")
            tasks.put(None)
            worker.join()

    def run(self, room, limit, source):
        error = ""
        try:
            folder().mkdir(parents=True, exist_ok=True)
            with paipu_store.file_lock(folder()/"sync.json"):
                marker = folder()/"progress.json"
                atomic(marker, json.dumps(dict(room=room, limit=limit)).encode())
                # Never open the login UI when local storage cannot be trusted.
                catalog(room)
                paipu_store.list_entries("majsoul")
                self.execute(room, limit, source)
                if not self.cancel.is_set():
                    marker.unlink(missing_ok=True)
        except Invalid as exc:
            error = str(exc)
        except Exception:
            error = "同步中断，请检查本机文件、可用空间或登录组件。已完成的场次会自动跳过。"
        finally:
            with self.lock:
                if self.cancel.is_set():
                    stage, msg = "paused", "已暂停。已保存的原谱可以继续本机复盘。"
                elif error:
                    stage, msg = "error", error
                elif self.job["issues"]:
                    stage, msg = "warning", "本批处理结束，部分场次需核对。已保留原记录。"
                elif not self.job["planned"]:
                    stage = "done"
                    msg = ("本机没有待复盘的原谱。" if source == "local" else
                           "本次范围没有需要补谱或复盘的场次。")
                else:
                    stage, msg = "done", "原谱已就绪。Miai C 在本机继续分析，完成后可在「逐巡」对照两套建议。"
                self.job.update(running=False, stage=stage, message=msg, stopping=False, current="", connected=False)
                replay_intake.reserve_sync(False)
        if room == 12 and stage in ("done", "warning") and self.on_jade_complete:
            self.on_jade_complete()


manager = Manager()


def shutdown():
    manager.pause()
    if manager.thread:
        manager.thread.join(timeout=12)


def guard(request: Request):
    # Only reviewed read/analysis paths pass the LAN allowlist. No account control.
    if (request.scope.get("miao.phone") and request.headers.get("x-dojo-sync") == "1"
            and request.url.path.startswith(("/api/lens/", "/api/miai/", "/api/lab/", "/api/account-sync/turns/"))):
        return
    host = request.headers.get("host", "")
    port = request.scope.get("server", ("", 0))[1]
    origin = request.headers.get("origin")
    if (not request.client or request.client.host not in ("127.0.0.1", "::1")
            or host not in (f"127.0.0.1:{port}", f"localhost:{port}")
            or request.headers.get("x-dojo-sync") != "1"
            or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
            or ((origin or request.method != "GET") and origin != "http://"+host)):
        raise HTTPException(403, "仅允许从本机喵之一手的同步页操作。")


router = APIRouter(prefix="/api/account-sync", dependencies=[Depends(guard)])


def scope(room, limit):
    if room not in ROOMS or limit not in LIMITS:
        raise HTTPException(400, "请选择支持的四人南房间及场次范围。")


@router.get("/catalog")
def library(room: int = 12, limit: int = 200):
    scope(room, limit)
    try:
        doc = snapshot(room, limit)[0]
        doc["job"] = manager.status()
        return doc
    except Invalid as exc:
        raise HTTPException(409, str(exc)) from None
    except (OSError, ValueError):
        raise HTTPException(409, "无法核对本机牌谱，请检查牌谱目录和索引。") from None


@router.get("/turns/{entry_id}")
def turns(entry_id: str, room: int = 12):
    scope(room, 0)
    try:
        records = catalog(room)[0]
    except Invalid as exc:
        raise HTTPException(409, str(exc)) from None
    entry = next((e for e in find_matches(room, records).values() if e["id"] == entry_id), None)
    if not entry:
        raise HTTPException(404, "本场记录已变更，请刷新同步页。")
    ledger = analysis_cache.get_many([entry]).get(entry_id)
    if not ledger:
        raise HTTPException(409, "请先完成本场逐巡复盘。")
    import training_model as teacher
    ledger=teacher.ledger(entry,ledger)
    return dict(primary=ledger.get("primary"),rounds=ledger["rounds"], decisions=ledger["decisions"],
                topics=replay_intake._TOPICS, stamp=ledger["digest"])


@router.get("/status")
def status():
    return manager.status()


@router.post("/start")
async def start(request: Request):
    try:
        if request.headers.get("content-type") != "application/json" or int(request.headers.get("content-length", 999)) > 120:
            raise ValueError
        data = await request.json()
        if (type(data) is not dict or set(data) != {"room", "limit", "source"}
                or type(data["room"]) is not int or type(data["limit"]) is not int
                or data["source"] not in ("server", "saved", "local")):
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(400, "只接受房间、场数和同步方式。") from None
    scope(data["room"], data["limit"])
    return manager.start(**data)


@router.post("/pause")
def pause():
    return manager.pause()
