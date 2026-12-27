"""One local scoring queue. Reading the library never starts work."""
import threading
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, StrictBool

import paipu_store
from mahjong_engine import MiaiModel
from move_scoring import SCORE_VERSION
from replay_settlement import LEDGER_VERSION


def eligible(e):
    return (paipu_store.real_match(e) and not e.get("trashed_at")
            and type(e.get("pov_seat")) is int and e["pov_seat"] in range(4)
            and (e.get("seat_detected") is True or e.get("seat_confirmed") is True)
            and (e.get("ledger_version"), e.get("score_version"), e.get("model_tag"))
            != (LEDGER_VERSION, SCORE_VERSION, MiaiModel.tag))


class Selection(BaseModel):
    ids: list[str]
    confirmed: StrictBool


class Stop(BaseModel):
    job: str


class Queue:
    def __init__(self):
        self.lock = threading.Lock()
        self.busy = threading.Lock()
        self.thread = None
        self.state = dict(job="", active=False, stopping=False, total=0, results=[])

    def status(self):
        with self.lock:
            return dict(self.state, results=list(self.state["results"]))

    def start(self, req, score):
        ids = list(dict.fromkeys(req.ids))
        if not req.confirmed or not ids or len(ids) > 5000:
            raise HTTPException(400, "请先确认本次重新评分的范围，每批最多 5000 场。")
        if not self.busy.acquire(False):
            raise HTTPException(409, "已有评分任务，请等待完成。")
        try:
            selected = set(ids)
            rows = {e["id"] for e in paipu_store.list_entries("majsoul")
                    if e["id"] in selected and eligible(e)}
            if len(rows) != len(ids):
                raise HTTPException(409, "所选旧雀魂谱已变化或缺失，请刷新列表后确认。")
            with self.lock:
                self.state = dict(job=uuid4().hex, active=True, stopping=False, total=len(ids), results=[])
                self.thread = threading.Thread(target=self._run, args=(ids, score),
                                               name="replay-rescore", daemon=True)
                self.thread.start()
        except BaseException:
            with self.lock:
                self.state["active"] = False
            self.busy.release()
            raise
        return self.status()

    def _run(self, ids, score):
        try:
            for key in ids:
                with self.lock:
                    if self.state["stopping"]:
                        break
                error = ""
                try:
                    score(key)
                except HTTPException as exc:
                    error = exc.detail if isinstance(exc.detail,str) else "需在详情里确认座位后单场重评。"
                except (OSError, EOFError):
                    error = "原谱读取或保存失败，请检查文件和磁盘。"
                except Exception:
                    error = "本机评分失败，请检查模型后重试。"
                with self.lock:
                    self.state["results"].append(dict(id=key, error=error))
        finally:
            with self.lock:
                self.state["active"] = False
                self.busy.release()

    def stop(self, job):
        with self.lock:
            if job != self.state["job"]:
                raise HTTPException(409, "任务已变化，请刷新进度。")
            if self.state["active"]:
                self.state["stopping"] = True
        return self.status()

    def shutdown(self):
        with self.lock:
            thread = self.thread
            self.state["stopping"] = True
        if thread and thread.is_alive():
            thread.join()


queue = Queue()
