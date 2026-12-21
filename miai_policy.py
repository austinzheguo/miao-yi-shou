"""Miai C for live bots and paired simulations. No global per-seat history."""
from __future__ import annotations

import json
import logging
import math
import os
import random
import tempfile
import threading
from functools import lru_cache


from mahjong_engine import (DIFFICULTY_PRESETS,TILE_NAMES_37,_action_id,
                          riichienv_action_to_idx,tile136_to_mjai,mjai_to_deaka)
import miai_review as engine

LOG=logging.getLogger(__name__)
_client=None
_lock=threading.RLock()


@lru_cache(maxsize=1)
def _library():
    from mikiri_binding import MikiriLibrary
    engine.check_engine()
    return MikiriLibrary(engine.ENGINE/"libmikiri_c.dll")


@lru_cache(maxsize=1)
def _gpu():
    _library()
    from miai_cuda import Actor
    return Actor(engine.ENGINE/engine.WEIGHT)


@lru_cache(maxsize=1)
def available():
    try:
        if _client is not None:
            return bool(_client.call("start"))
        import torch
        return bool(torch.cuda.is_available() and torch.cuda.get_device_capability()[0]>=8 and _library())
    except (RuntimeError,ImportError,ValueError,OSError,AttributeError,engine.Invalid):
        return False


def activate(folder=None):
    threading.Thread(target=warm, daemon=True, name="MiaiWarmup").start()


def start_worker():
    global _client
    from miai_worker import Client
    if _client is None:
        _client=Client()
        available.cache_clear()


def stop_worker():
    global _client
    if _client is not None:
        _client.close()
        _client=None
        available.cache_clear()


def current(field):
    return "miai"


def status():
    ready=available()
    return dict(opponent="miai",rollout="miai",available=ready,
                notice="" if ready else "Miai C 未就绪，请检查显卡与本机模型文件。")


def warm():
    if available() and _client is None:
        with _lock:
            _gpu()


def review_prefixes(views,east):
    """Score each causal prefix once per seat, even in a long replay."""
    tails={}
    for v in views:
        if v.seat in tails and v.events[:len(tails[v.seat].events)]!=tails[v.seat].events:
            raise ValueError("复盘时出现非连续的牌局事件。")
        tails[v.seat]=v
    batch=list(tails.values())
    if _client is not None:
        traces=_client.call("trace",batch,east)
    else:
        traces=trace([(v.seat,v.events) for v in batch],east)
    scores=dict(zip(tails,traces,strict=True))
    return [scores[v.seat].get(str(getattr(v,"decision_end",len(v.events)))) for v in views]


def score_frames(batches):
    """Read trace frames in seat order, identical to the one-seat path."""
    from types import SimpleNamespace
    result = []
    for cells, actions in batches:
        stream = SimpleNamespace(position=0, cache=None,
                                 frames=[SimpleNamespace(cells=c) for c in cells])
        scores = {}
        if stream.frames:
            with _lock:
                logits = _gpu().advance([stream])
            for (at, legal), row in zip(actions, logits, strict=True):
                if legal:
                    scores[str(at)] = sorted([(float(row[k]), m) for k,m in legal], key=lambda p:-p[0])
        result.append(scores)
    return result


def trace(histories,east):
    """Keep logs masked. Ignore frames with no available decision."""
    result=[]
    for seat,events in histories:
        history=Stream(seat,east,events[0])
        positions=[]
        for at,raw in enumerate(events,1):
            frame=history.projector.apply(json.loads(raw))
            if frame is not None:
                history.frames.append(frame)
                positions.append(at)
        actions={}
        if positions:
            with _lock:
                logits=_gpu().advance([history])
            for at,frame,row in zip(positions,history.frames,logits,strict=True):
                if frame.actions:
                    actions[str(at)]=sorted([(float(row[k]),m) for k,m in frame.actions],key=lambda p:-p[0])
        result.append(actions)
    return result


class Stream:
    def __init__(self,seat,east,opening):
        self.projector=_library().new_projector(players=4,seat=seat,east_only=east,bot="C")
        self.projector.apply(dict(type="start_game",id=seat))
        self.opening=opening
        self.cursor=0
        self.frames=[]
        self.position=0
        self.cache=None
        self.top=None

    def append(self,events):
        for s in events[self.cursor:]:
            f=self.projector.apply_json(s)
            if f is not None:
                self.frames.append(f)
            self.cursor+=1


def _matches(m,legal):
    kind=m["type"]
    idx=_action_id(m)
    for a in legal:
        if riichienv_action_to_idx(a)!=idx:
            continue
        if kind in ("chi","pon"):
            if sorted(m["consumed"])!=sorted(tile136_to_mjai(t) for t in a.consume_tiles):
                continue
        if idx==42:
            tid=a.tile if a.tile is not None else a.consume_tiles[0]
            if mjai_to_deaka(m.get("pai") or m["consumed"][0])!=mjai_to_deaka(tile136_to_mjai(tid)):
                continue
        return True
    return False


def select(state,ranked,difficulty,legal):
    """Apply the difficulty to concrete legal actions, never to Q scores."""
    allowed=[]
    preset=DIFFICULTY_PRESETS[difficulty]
    sample=preset["epsilon"]>0 and random.random()<preset["epsilon"]
    for score,action in ranked:
        move=action
        if action["type"]=="reach_dahai":
            move=dict(action,type="reach")
        if not _matches(move,legal):
            continue
        allowed.append((score,move))
        if not sample or move["type"]=="hora":
            break
    if not allowed:
        raise ValueError("Miai C 未返回与当前牌面一致的合法动作。")
    best,move=allowed[0]
    if sample and len(allowed)>1 and move["type"]!="hora":
        weights=[math.exp((s-best)/preset["temp"]) for s,_ in allowed]
        cutoff=sum(weights)*preset["top_p"]
        for n in range(1,len(allowed)+1):
            if sum(weights[:n])>=cutoff:
                move=random.choices(allowed[:n],weights[:n])[0][1]
                break
    return remember(state,move)


def remember(state,move):
    state._selected=move
    idx=_action_id(move)
    kan=TILE_NAMES_37.index(move.get("pai") or move["consumed"][0]) if idx==42 else None
    return idx,kan


def batch_budget():
    """Limit parallel histories under Windows system commit pressure."""
    if os.name != "nt":
        return 16
    import ctypes
    # MEMORYSTATUSEX has two DWORDs then seven ULONGLONGs. The 4th
    # ULONGLONG is available commit (not the physical free-memory count).
    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32),
                    ("values", ctypes.c_uint64 * 7)]
    status = Status()
    status.size = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 8
    free_mb = status.values[3] // 1048576
    return 4 if free_mb < 3500 else 8 if free_mb < 5800 else 16


def release_scratch():
    """Drop large idle CUDA blocks, never active game histories or weights."""
    if _client is not None:
        try:
            _client.call("trim")
        except (OSError,RuntimeError,ValueError):
            LOG.warning("Miai worker cleanup skipped",exc_info=True)
        return
    if not _gpu.cache_info().currsize:
        return
    try:
        import torch
        with _lock:
            spare = torch.cuda.memory_reserved() - torch.cuda.memory_allocated()
            if spare > 384 * 1024 * 1024:
                torch.cuda.empty_cache()
    except Exception:
        LOG.warning("Miai CUDA cleanup skipped", exc_info=True)


def _run(streams, cancelled=None, *, rollout=False):
    # Variable length prefixes can be substantial when taking over a replay.
    # Bound scratch space and let a live game get the GPU between batches.
    pending=sorted((s for s in streams if s.frames),key=lambda s:len(s.frames),reverse=True)
    while pending:
        if cancelled and cancelled():
            return False
        width=len(pending[0].frames)
        size=max(1,min(20,128//width))
        group,pending=pending[:size],pending[size:]
        with _lock:
            actor = _gpu()
            logits = actor.rollout(group) if rollout else actor.advance(group)
            if len(group)>1:
                import torch
                if torch.cuda.memory_reserved() > 1700 * 1048576:
                    release_scratch()
        end=0
        for stream in group:
            end+=len(stream.frames)
            f=stream.frames[-1]
            moves=sorted(((float(logits[end-1,k]),m) for k,m in f.actions),key=lambda pair:-pair[0])
            if not all(math.isfinite(score) for score,_ in moves):
                raise ValueError("Miai C 权重输出异常。")
            stream.top=moves
            stream.frames.clear()
    return True


def _stream(view,east):
    # The masked, wall-free PlayerView history resets at each start_kyoku.
    events=view.events
    if not events:
        raise ValueError("缺少小局公开历史。")
    stream=getattr(view,"_miai",None)
    if stream is None or stream.opening is not events[0] or stream.cursor>len(events):
        stream=view._miai=Stream(view.seat,east,events[0])
    stream.append(events)
    return stream


class Policy:
    """A single game or rollout job; separate conditioning for East only."""
    def __init__(self,game_mode):
        self.east=game_mode=="4p-red-east"

    def prime(self,worlds,cancelled):
        # Same masked prefix for paired alternatives *within* one world.
        # Each branch owns its projector. Actor.advance never mutates the
        # old KV tensors, so a branch can share them until its first step.
        groups=[]
        if _client is not None:
            for world in worlds:
                if len(world)<2 or len(world[0]["states"][0].events)<10:
                    continue
                if cancelled and cancelled():
                    return False
                _client.call("prime",[g["states"][seat] for seat in range(4) for g in world],
                             self.east,len(world))
            return True
        for world in worlds:
            if len(world)<2 or len(world[0]["states"][0].events)<10:
                continue
            for seat in range(4):
                groups.append([_stream(g["states"][seat],self.east) for g in world])
        for i in range(0,len(groups),8):
            if cancelled and cancelled():
                return False
            chunk=groups[i:i+8]
            if not _run([group[0] for group in chunk],cancelled):
                return False
            for first,*siblings in chunk:
                for s in siblings:
                    s.position,s.cache,s.top=first.position,first.cache,first.top
                    s.frames.clear()
        return True

    def rank(self,views, *, rollout=False):
        if not views:
            return []
        if _client is not None:
            return _client.call("rollout" if rollout else "rank",views,self.east)
        streams=[_stream(view,self.east) for view in views]
        _run(streams)
        return [stream.top for stream in streams]

    def evaluate_batch_indices(self,items):
        streams=[]
        results=[None]*len(items)
        for i,(view,seat,difficulty,legal) in enumerate(items):
            if view.seat!=seat:
                raise ValueError("Miai C 视角不一致。")
            if view._declaring and view._reach_tile:
                move=dict(type="dahai",actor=seat,pai=view._reach_tile,
                          tsumogiri=getattr(view,"_miai_draw",False))
                if _matches(move,legal):
                    results[i]=remember(view,move)
                    continue
            streams.append((i,view))
        ranked = self.rank([view for _,view in streams], rollout=True)
        for (i,_),top in zip(streams,ranked,strict=True):
            view,_,difficulty,legal=items[i]
            results[i]=select(view,top,difficulty,legal)
            if view._selected["type"]=="reach":
                view._miai_draw=bool(view._selected.get("tsumogiri"))
        return results
