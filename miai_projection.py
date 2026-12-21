"""Process-isolated Mikiri event projection. Only masked MJAI enters these lanes.

Each native projector stays on one thread in one process until its game ends.
GPU tensors and model weights remain in the inference worker.
"""
from __future__ import annotations

import multiprocessing
import os
from types import SimpleNamespace


def _lane(pipe, library_path):
    from mikiri_binding import MikiriLibrary
    import numpy as np

    library = MikiriLibrary(library_path)
    active = {}
    try:
        while True:
            try:
                request = pipe.recv()
            except EOFError:
                break
            if request is None:
                break
            jobs, retired, trace = request
            for token in retired:
                active.pop(token, None)
            output = []
            try:
                for token, seat, east, start, events in jobs:
                    if start == 0:
                        projector = library.new_projector(players=4, seat=seat, east_only=east, bot="C")
                        projector.apply(dict(type="start_game", id=seat))
                    else:
                        cursor, projector = active[token]
                        if start != cursor:
                            raise ValueError("Miai C 视角进度不一致")
                    frames, actions = [], []
                    for at, raw in enumerate(events, start+1):
                        frame = projector.apply_json(raw)
                        if frame is not None:
                            frames.append(frame.cells)
                            if trace:
                                actions.append((at, frame.actions))
                            else:
                                actions = frame.actions
                    if token is not None:
                        active[token] = (start + len(events), projector)
                    output.append((np.stack(frames) if frames else (), actions))
                pipe.send((output, None))
            except Exception as exc:
                for token, *_ in jobs:
                    active.pop(token, None)
                pipe.send((None, str(exc)))
    finally:
        active.clear()
        pipe.close()


class ProjectionPool:
    def __init__(self, path, size=None):
        self.size = size or min(4, max(1, (os.cpu_count() or 2)-2))
        self.children = []
        self.path = path
        self.next = 0
        self.retired = [[] for _ in range(self.size)]

    def start(self):
        context = multiprocessing.get_context("spawn")
        try:
            for _ in range(self.size):
                parent, child = context.Pipe()
                process = context.Process(target=_lane, args=(child, self.path), daemon=True)
                process.start()
                child.close()
                self.children.append((parent, process))
        except Exception:
            self.close()
            raise

    def close(self):
        children, self.children = self.children, []
        for pipe, _ in children:
            pipe.close()
        for _, process in children:
            process.join(timeout=2)
            if process.is_alive():
                process.terminate()
                process.join(timeout=2)
            process.close()

    def _dispatch(self, groups, trace=False):
        if not self.children:
            self.start()
        todo = []
        for lane, jobs in enumerate(groups):
            if not jobs and not self.retired[lane]:
                continue
            pipe, _ = self.children[lane]
            pipe.send((jobs, self.retired[lane], trace))
            self.retired[lane].clear()
            todo.append((lane, pipe))
        # Drain every reply even if an invalid replay failed on one lane.
        error = None
        results = {}
        for lane, pipe in todo:
            if not pipe.poll(35):
                raise TimeoutError("Miai C 局面准备超时")
            data, message = pipe.recv()
            if message is not None:
                error = message
            results[lane] = data
        if error is not None:
            raise ValueError(error)
        return results

    def stream(self, seat, east, opening):
        lane = self.next % self.size
        self.next += 1
        return SimpleNamespace(opening=opening, seat=seat, east=east, lane=lane,
                               cursor=0, frames=[], position=0, cache=None, top=None)

    def retire(self, token, stream):
        if stream is not None and hasattr(stream, "lane"):
            self.retired[stream.lane].append(token)

    def prepare(self, streams, rows):
        jobs = [[] for _ in range(self.size)]
        order = [[] for _ in jobs]
        for s, (token, seat, events) in zip(streams, rows, strict=True):
            if s.cursor == len(events):
                continue
            jobs[s.lane].append((token, seat, s.east, s.cursor, events[s.cursor:]))
            order[s.lane].append((s, len(events)))
        for lane, data in self._dispatch(jobs).items():
            for (s, end), (cells, actions) in zip(order[lane], data, strict=True):
                s.cursor = end
                s.frames.extend(SimpleNamespace(cells=c) for c in cells)
                if len(cells):
                    s.frames[-1].actions = actions

    def histories(self, rows, east):
        jobs = [[] for _ in range(self.size)]
        for i, (_, seat, events) in enumerate(rows):
            jobs[i % self.size].append((None,seat,east,0,events))
        results = self._dispatch(jobs, trace=True)
        return [results[i % self.size][i // self.size] for i in range(len(rows))]
