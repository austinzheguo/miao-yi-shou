"""Persistent personal mistake queue. One foreground-first Miai C worker per installation."""
from __future__ import annotations

import contextlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt

import account_sync
import analysis_cache
import coach
import coach_records
import intent_analyzer
import miai_api
import miai_review
import paipu_store
import review_paipu
import transfer_report
from board_utils import replay_env_to_steps
from puzzle_gen import get_puzzle_bank
from rollout_control import Pilot, ROLLOUTS
from sync_catalog import Invalid

log=logging.getLogger(__name__)
router=APIRouter(prefix="/api/lab", dependencies=[Depends(account_sync.guard)])
VERSION="paired-5.9-1"
LOCK=threading.RLock()


def path():
    return paipu_store.REPLAYS_DIR/"batch_miai.sqlite3"


def dump(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(",",":"))


@contextlib.contextmanager
def db():
    with LOCK, contextlib.closing(sqlite3.connect(path(),timeout=3)) as c, c:
        c.row_factory=sqlite3.Row
        c.execute("""CREATE TABLE IF NOT EXISTS job(
            id TEXT PRIMARY KEY, info TEXT NOT NULL, state TEXT NOT NULL,
            checkpoint TEXT, result TEXT, message TEXT NOT NULL DEFAULT '',
            modified INTEGER NOT NULL)""")
        c.execute("CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY,paused INTEGER NOT NULL)")
        c.execute("INSERT OR IGNORE INTO settings VALUES(1,0)")
        c.execute("CREATE TABLE IF NOT EXISTS recheck(id INTEGER PRIMARY KEY,enabled INTEGER NOT NULL)")
        c.execute("INSERT OR IGNORE INTO recheck VALUES(1,0)")
        yield c


@contextlib.contextmanager
def single_runner():
    # Protect against a second desktop process trying to resume the same DB.
    with path().with_suffix(".lock").open("a+b") as f:
        f.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True


class Selection(BaseModel):
    entry: str = Field(min_length=1,max_length=96)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    hand: StrictInt = Field(ge=1,le=999)
    event: StrictInt = Field(ge=1,le=9999)
    trial: str | None = Field(default=None,min_length=1,max_length=128)


class Batch(BaseModel):
    items: list[Selection] = Field(min_length=1,max_length=30)
    horizon: Literal["hand","match"]="hand"
    limit: Literal[4,10,50,100,200]=ROLLOUTS


class Command(BaseModel):
    action: Literal["pause","resume","remove","retry"]
    key: str = Field(default="",max_length=64)


def source(entry,raw,record):
    ledger=analysis_cache.get(entry,raw)
    if not ledger or ledger.get("primary")!=miai_review.MODEL or ledger.get("pov_seat")!=entry["pov_seat"]:
        raise ValueError("请先用 Miai C 重新评分。")
    ident=miai_review.identity_for_digest(entry,ledger["digest"],record)
    return ledger,ident


def decision(ledger,hand,event,*,trial=False):
    d=next((r for r in ledger["decisions"] if r["round_idx"]==hand and r["ev_idx"]==event),None)
    if not d or (not trial and not d.get("is_bad")) or d.get("pending_teacher") or not d.get("primary") or not d.get("options"):
        raise ValueError("本巡已不属于已核对的恶手，请刷新列表。")
    return d


def resolve(batch):
    records,_=account_sync.catalog(12)
    refs={r["uuid"]:r for r in records}
    # Read the multi-megabyte index once per request. A worker verifies
    # the live entry again before computing each result.
    index={e["id"]:e for e in paipu_store.list_entries("majsoul")}
    inputs={}
    for sel in batch.items:
        if sel.entry not in inputs:
            entry=index[sel.entry]
            raw=analysis_cache.source_bytes(entry)
            rec=refs.get(entry["ms_uuid"])
            if not rec:
                raise ValueError("未在本人玉南目录中找到这场对局。")
            ledger,ident=source(entry,raw,rec)
            inputs[sel.entry]=entry,ledger,ident
        entry,ledger,ident=inputs[sel.entry]
        if ledger["digest"]!=sel.digest:
            raise ValueError("原谱已更新，请重新选题。")
        d=decision(ledger,sel.hand,sel.event,trial=bool(sel.trial))
        rd=next(r for r in ledger["rounds"] if r["round_idx"]==sel.hand)
        info=dict(entry=sel.entry,hand=sel.hand,event=sel.event,identity=ident,
                  at=entry["start_time"],ref=entry["ms_uuid"][-12:],version=VERSION,
                  label=rd["label"],turn=d["turn"],topic=d["topic"],avoid=d["avoid_four"],
                  actual=d["actual_label"],best=d["best_label"],horizon=batch.horizon,limit=ROLLOUTS)
        if sel.trial:
            options=[o for o in d["options"] if o["label"]==sel.trial]
            if len(options)!=1 or sel.trial==d["best_label"]:
                raise ValueError("只能复核本巡另一种合法动作。")
            if sel.trial!=d["actual_label"] or not d["is_bad"]:
                info.update(trial=True,original=info["actual"],actual=sel.trial)
        yield coach_records.digest(info),dict(info,digest=ledger["digest"])


def build(info,bank):
    entry,raw,_,_=coach._read(info["entry"])
    record=next((r for r in account_sync.catalog(12)[0] if r["uuid"]==entry["ms_uuid"]),None)
    if record is None:
        raise ValueError("本人牌谱目录已更新。")
    ledger,ident=source(entry,raw,record)
    if info["identity"]!=ident or info["version"]!=VERSION:
        raise ValueError("牌谱或模型版本已变，请重新加入。")
    d=decision(ledger,info["hand"],info["event"],trial=info.get("trial",False))
    game=review_paipu.load_paipu_bytes(raw)
    pz=coach._position(bank,game,entry["pov_seat"],d)
    actual=coach._actual(pz,d)
    if info.get("trial"):
        choices=[o for o in pz["all_legal"] if o["label"]==info["actual"]]
        if (len(choices)!=1 or choices[0]["label"]==info["best"]
                or info["original"]!=d["actual_label"]):
            raise ValueError("试切与本巡合法选择不符。")
        actual=choices[0]["action_idx"]
    moves=[pz["ranked"][0], next(o for o in pz["all_legal"] if o["action_idx"]==actual)]
    if [o["label"] for o in moves]!=[info["best"],info["actual"]]:
        raise ValueError("重建动作与存档不一致。")
    r=pz["replay"]
    env,_,_,start=replay_env_to_steps(r["seed"],r["game_mode"],r["steps"],encode_seat=r["pov_seat"],
                                     init_state=r.get("init_state"),ruleset=r["ruleset"])
    return dict(base_env=env,kyoku_events=list(env.mjai_log[start:]),pov_seat=r["pov_seat"],
                board=pz["board"],ranked_options=moves,n_rollouts=info["limit"],
                perspective="public",ruleset=r["ruleset"],horizon=info["horizon"])


def reduce_result(report):
    rows=list(report.values())
    if len(rows)!=2 or rows[0]["n_rollouts"]!=rows[1]["n_rollouts"]:
        raise ValueError("配对结果不完整。")
    return dict(evidence=rows[0]["smart"],moves=[
        {k:r[k] for k in ("wins","deal_ins","mean_delta","counts","score_total") if k in r} for r in rows])


def maybe_review(c,info,result):
    # One optional, separately seeded follow-up. No recursive chaining and
    # no pooling of independent samples into the original paired result.
    if info.get("trial") or info.get("limit")!=50 or info.get("horizon")!="hand":
        return
    ev=result["evidence"]
    diff=ev["checks"][0] if ev["checks"] else None
    if not diff or ev["n"]<32 or diff["mean"]>=0:
        return
    if not c.execute("SELECT enabled FROM recheck WHERE id=1").fetchone()[0]:
        return
    if c.execute("SELECT count(*) FROM job WHERE state='waiting'").fetchone()[0]>=100:
        return
    def key(n):
        return coach_records.digest({**{k:v for k,v in info.items() if k!="digest"},"limit":n})
    limit=ROLLOUTS
    if c.execute("SELECT id FROM job WHERE id=?",(key(limit),)).fetchone():
        return
    c.execute("INSERT OR IGNORE INTO job(id,info,state,modified) VALUES(?,?,'waiting',?)",
              (key(limit),dump(dict(info,limit=limit)),int(time.time())))


class Worker:
    def __init__(self):
        self.wake=threading.Event()
        self.closed=threading.Event()
        self.thread=None
        self.last=time.monotonic()
        self.active=None
        self.interrupt=threading.Event()
        self.reason=""
        self.lock=threading.Lock()
        self.requests=0

    def touch(self,change=0):
        with self.lock:
            self.last=time.monotonic()
            self.requests+=change

    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                self.wake.set()
                return
            self.closed.clear()
            if not path().is_file():
                return
            self.thread=threading.Thread(target=self._loop,name="Miai-idle",daemon=True)
            self.thread.start()

    def close(self):
        self.closed.set()
        self.wake.set()
        if self.thread:
            self.thread.join(8)

    def busy(self,bank):
        if self.requests or time.monotonic()-self.last < 6:
            return "前台操作中，空闲 6 秒后继续"
        if bank.foreground_busy() or miai_api.worker.status()["running"]:
            return "优先完成训练或复盘"
        return ""

    def _loop(self):
        while not self.closed.is_set():
            self.wake.clear()
            try:
                with single_runner() as owned:
                    if owned:
                        self._drain()
            except Exception:
                log.exception("后台精算暂不可用")
            self.wake.wait(4)

    def _drain(self):
        while not self.closed.is_set():
            with db() as c:
                if c.execute("SELECT paused FROM settings").fetchone()[0]:
                    return
                row=c.execute("SELECT * FROM job WHERE state='waiting' ORDER BY rowid LIMIT 1").fetchone()
                if not row:
                    return
                self.interrupt.clear()
                self.active=row["id"]
            key=row["id"]
            try:
                bank=get_puzzle_bank()
                def stop():
                    # Called at simulation ticks and before each priming step.
                    # Never sleep with the policy, queue, or puzzle bank locked.
                    while not self.closed.is_set() and not self.interrupt.is_set():
                        self.reason=self.busy(bank)
                        if not self.reason:
                            return False
                        self.interrupt.wait(.15)
                    return True

                def save(checkpoint, report, done):
                    result=reduce_result(report)
                    if done and not result["evidence"]["n"]:
                        raise ValueError("未获得有效配对。")
                    with db() as c:
                        if self.interrupt.is_set():
                            return
                        c.execute("""UPDATE job SET state=?, checkpoint=?, result=?, modified=?
                                  WHERE id=? AND state='waiting'""",(
                            "ready" if done else "waiting",dump(checkpoint) if checkpoint else None,
                            dump(result),int(time.time()),key))
                        if done:
                            maybe_review(c,info,result)
                if stop():
                    continue
                info=json.loads(row["info"])
                kwargs=build(info,bank)
                if stop():
                    continue
                pilot=Pilot(fixed=True,save=save,resume=json.loads(row["checkpoint"]) if row["checkpoint"] else None)
                value=pilot.run(intent_analyzer.analyze_puzzle_options,**kwargs,cancel_check=stop)
                if value is not None and not pilot.last:
                    raise ValueError("公开视角无法生成有效牌山。")
            except Exception as exc:
                log.warning("跳过无法精算的题目 %s",key[:10],exc_info=True)
                with db() as c:
                    if not self.interrupt.is_set():
                        message=str(exc)[:100] if isinstance(exc,ValueError) else "未能重建或推演，请核对原谱后重试。"
                        c.execute("UPDATE job SET state='failed',message=? WHERE id=?",(message,key))
            finally:
                self.active=None
                self.reason=""


worker=Worker()


@router.get("/transfer")
def transfer():
    try:
        return transfer_report.report()
    except (ValueError,Invalid,OSError,sqlite3.Error) as e:
        raise HTTPException(409,"无法核对训练记录和本人玉南目录，请刷新后重试。") from e


@router.get("/queue")
def status():
    if not path().exists():
        return dict(paused=False, jobs=[],reason="")
    with db() as c:
        paused=bool(c.execute("SELECT paused FROM settings").fetchone()[0])
        jobs=[dict(id=r["id"],state=r["state"],info=json.loads(r["info"]),
                   active=r["id"]==worker.active and r["state"]=="waiting" and not paused,
                   result=json.loads(r["result"]) if r["result"] else None,message=r["message"])
              for r in c.execute("SELECT id,state,info,result,message FROM job ORDER BY rowid DESC")]
        return dict(paused=paused,jobs=jobs,auto=bool(c.execute("SELECT enabled FROM recheck").fetchone()[0]),reason=worker.reason if not paused else "")


def queue_key(c,key,info):
    """Preserve early-stopped legacy runs without treating them as full samples."""
    if info.get("limit") != ROLLOUTS:
        return key
    # Always prefer an existing replacement, including after removing the old row.
    replacement = coach_records.digest({"fixed_pairs":ROLLOUTS,"source":key})
    if c.execute("SELECT 1 FROM job WHERE id=?", (replacement,)).fetchone():
        return replacement
    row = c.execute("SELECT state,result FROM job WHERE id=?", (key,)).fetchone()
    if row and row["state"] == "ready":
        n = json.loads(row["result"] or "{}").get("evidence",{}).get("n")
        if n != ROLLOUTS:
            return replacement
    return key


@router.post("/add")
def add(batch:Batch):
    try:
        pairs=list(resolve(batch))
        with db() as c:
            added=sum(c.execute("""INSERT OR IGNORE INTO job(id,info,state,modified)
                VALUES(?,?,'waiting',?)""",(queue_key(c,k,v),dump(v),int(time.time()))).rowcount for k,v in pairs)
            if c.execute("SELECT count(*) FROM job WHERE state='waiting'").fetchone()[0]>100:
                raise HTTPException(409,"当前队列最多 100 题，待完成一些后再加入。")
        worker.start()
        return dict(added=added,existing=len(pairs)-added)
    except (KeyError, ValueError, Invalid, OSError) as exc:
        raise HTTPException(409,"有题目已变更或原谱不可用，请刷新逐巡复盘后重选。") from exc


@router.post("/control")
def control(cmd:Command):
    with db() as c:
        if cmd.action in ("pause","resume"):
            c.execute("UPDATE settings SET paused=?", (int(cmd.action=="pause"),))
            if cmd.action=="pause":
                worker.interrupt.set()
        elif cmd.action=="remove":
            if worker.active==cmd.key:
                worker.interrupt.set()
            c.execute("DELETE FROM job WHERE id=?",(cmd.key,))
        else:
            c.execute("UPDATE job SET state='waiting',message='' WHERE id=? AND state='failed'",(cmd.key,))
    worker.start()
    return {"ok":True}


class Recheck(BaseModel):
    enabled:bool


@router.post("/recheck")
def auto_review(settings:Recheck):
    with db() as c:
        c.execute("UPDATE recheck SET enabled=? WHERE id=1",(int(settings.enabled),))
    return {"ok":True}


@router.post("/activity")
def activity():
    worker.touch()
    return {"ok":True}
