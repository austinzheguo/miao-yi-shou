"""Isolate the native model in one serial worker.

Only masked view prefixes cross the pipe. The parent owns the game and can
rebuild the worker even if a CUDA or projector call aborts the native process.
"""
from __future__ import annotations

import atexit
from collections import OrderedDict
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import uuid
import weakref


def _read(stream, replies):
    try:
        for line in stream:
            replies.put(line)
    finally:
        replies.put(None)


class Client:
    def __init__(self):
        self.lock = threading.RLock()
        self.proc = None
        self.retired = queue.SimpleQueue()
        self.closing = False
        self.serial = False
        atexit.register(self.close)

    def _receive(self):
        try:
            raw = self.replies.get(timeout=90)
        except queue.Empty as exc:
            raise TimeoutError("Miai C 推理超时") from exc
        if not raw:
            raise BrokenPipeError("Miai C 推理进程退出")
        reply = json.loads(raw)
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply["result"]

    def _start(self):
        self.replies = queue.SimpleQueue()
        self.proc = subprocess.Popen(
            [sys.executable, "-B", "-X", "faulthandler", "-u", str(Path(__file__).resolve()),
             *(["--serial"] if self.serial else [])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=Path(__file__).resolve().parent,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=_read, args=(self.proc.stdout, self.replies),
                         daemon=True, name="MiaiResults").start()
        if self._receive() != "ready":
            raise ValueError("Miai C 无法启动。")

    def _stop(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            # Only the unresponsive worker created by this instance.
            proc.terminate()
            proc.wait(timeout=5)
        proc.stdout.close()

    def close(self):
        with self.lock:
            self.closing = True
            self._stop()

    def call(self, kind, views=(), east=False, width=1):
        rows = []
        for view in views:
            if not view.events:
                raise ValueError("缺少可见牌局历史。")
            if getattr(view, "_worker_opening", None) is not view.events[0]:
                previous = getattr(view, "_worker_token", None)
                if previous:
                    self.retired.put(previous)
                view._worker_opening = view.events[0]
                view._worker_token = uuid.uuid4().hex
                weakref.finalize(view, self.retired.put, view._worker_token)
            rows.append((view._worker_token, view.seat, view.events))
        with self.lock:
            if self.closing:
                raise RuntimeError("Miai C 正在关闭。")
            dead = []
            while True:
                try:
                    dead.append(self.retired.get_nowait())
                except queue.Empty:
                    break
            msg = json.dumps([kind, rows, east, width, dead], separators=(",", ":")).encode()+b"\n"
            for attempt in range(2):
                try:
                    if self.proc is not None and self.proc.poll() is not None:
                        self._stop()
                    if self.proc is None:
                        self._start()
                    self.proc.stdin.write(msg)
                    self.proc.stdin.flush()
                    return self._receive()
                except (OSError, json.JSONDecodeError):
                    # Retry a broken child using the eager model and complete
                    # histories. Do not loop on unsupported multiprocessing.
                    self.serial = True
                    self._stop()
                    if attempt:
                        raise
                except ValueError:
                    if kind == "start":
                        self._stop()
                    raise


def serve():
    # Reserve stdout for JSON before loading native libraries with banners.
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb", buffering=0) as pipe:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())

        def send(data):
            pipe.write(json.dumps(data, separators=(",", ":"), allow_nan=False).encode()+b"\n")

        try:
            import miai_policy as ai
            if not ai.available():
                raise ValueError("缺少可用模型或显卡。")
            ai._gpu()
            send({"result": "ready"})
        except Exception as exc:
            send({"error": str(exc)})
            return
        from miai_projection import ProjectionPool
        pool = ProjectionPool(ai.engine.ENGINE / "libmikiri_c.dll")
        histories = OrderedDict()
        serial = "--serial" in sys.argv
        if not serial:
            try:
                pool.start()
            except (OSError, RuntimeError):
                serial = True
        atexit.register(pool.close)
        for raw in sys.stdin.buffer:
            rows, streams = [], []
            try:
                kind, rows, east, width, retired = json.loads(raw)
                for token in retired:
                    pool.retire(token, histories.pop(token, None))
                if kind == "trace":
                    if len(rows) > 1 and not serial:
                        result = ai.score_frames(pool.histories(rows, east))
                    else:
                        result = ai.trace([(seat,events) for _,seat,events in rows], east)
                    send({"result":result})
                    continue
                if kind == "trim":
                    ai.release_scratch()
                parallel = not serial and kind in ("prime", "rollout")
                for token, seat, events in rows:
                    s = histories.pop(token, None)
                    if (s is None or s.opening != events[0] or s.cursor > len(events)
                            or hasattr(s, "lane") != parallel):
                        pool.retire(token, s)
                        s = (pool.stream if parallel else ai.Stream)(seat, east, events[0])
                    if not parallel:
                        s.append(events)
                    histories[token] = s
                    streams.append(s)
                if parallel:
                    pool.prepare(streams, rows)
                # A dropped prefix only costs a replay on its next use.
                while len(histories) > 96:
                    pool.retire(*histories.popitem(last=False))
                if kind == "prime":
                    ai._run(streams[::width])
                    for i, s in enumerate(streams):
                        if i % width:
                            src = streams[i - i % width]
                            s.position, s.cache, s.top = src.position, src.cache, src.top
                            s.frames.clear()
                elif kind in ("rank", "rollout"):
                    ai._run(streams, rollout=parallel)
                send({"result": [v.top for v in streams] if kind in ("rank", "rollout") else True})
            except (OSError, EOFError):
                # Exit the isolated worker. The parent retries only after
                # replacing it, with complete original masked prefixes.
                break
            except Exception as exc:
                for token, *_ in rows:
                    pool.retire(token, histories.pop(token, None))
                send({"error": str(exc)})
            finally:
                streams.clear()
                s = src = None
        pool.close()


if __name__ == "__main__":
    serve()
