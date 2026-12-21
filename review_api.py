"""On-demand public review. Never creates a game, puzzle ticket or model job."""
from fastapi import APIRouter, Depends, HTTPException
import account_sync
import analysis_cache
from functools import lru_cache
from pathlib import Path
import json


@lru_cache(maxsize=1)
def examples():
    path=Path(__file__).with_name("courses")/"review_ten.json"
    return json.loads(path.read_text(encoding="utf-8"))

import coach
import miai_review
import review_paipu
import review_reasons
from shape_review import ShapeRequest, _KIND, _shanten, _progress, _tenpai_choices
from study_lab import Selection

router=APIRouter(prefix="/api/lens",dependencies=[Depends(account_sync.guard)])


@router.post("/turn")
def turn(sel:Selection):
    try:
        entry,raw,_,_=coach._read(sel.entry)
        ledger=analysis_cache.get(entry,raw)
        if (not ledger or ledger["digest"]!=sel.digest or ledger.get("primary")!=miai_review.MODEL
                or ledger["pov_seat"]!=entry["pov_seat"]):
            raise ValueError
        d=next(d for d in ledger["decisions"] if
               (d["round_idx"],d["ev_idx"])==(sel.hand,sel.event))
        if not d.get("primary") or not d.get("options") or d.get("pending_teacher"):
            raise ValueError
        game=review_paipu.load_paipu_bytes(raw)
        events=next(r["events"] for r in game["rounds"] if r["idx"]==sel.hand)
        p=review_reasons.position(events,entry["pov_seat"],d)
        p.update(chosen=d["actual_pos"],grade="bad" if d["is_bad"] else "ok" if d["is_best"] else "mid")
        lesson=examples().get(f"{sel.digest}.{sel.hand}.{sel.event}")
        if lesson and (d["options"][0].get("tile"),d["options"][d["actual_pos"]].get("tile"))==(lesson["b"],lesson["a"]):
            p["example"]=lesson
        return p
    except (KeyError,ValueError,IndexError,OSError,TypeError,StopIteration) as exc:
        raise HTTPException(409,"原谱或评分已变化，请刷新逐巡复盘，核对该巡后重试。") from exc


@router.post("/paths")
def paths(req:ShapeRequest):
    """Also inspect draws exclusive to one branch, including 1-shanten vs 2."""
    seen=req.visible()
    left=[4-seen[k] for k in range(34)]
    river={_KIND[d.pai]:"river" for d in req.rivers[0]}
    result={}
    for cut in (req.first,req.second):
        held=req.hand.copy()
        held.remove(cut)
        hand=[_KIND[t] for t in held]
        if _shanten(hand)!=1:
            continue
        sources={**river,_KIND[cut]:"now"}
        rows=[]
        for tile in _progress(hand,1,left,sources):
            k=_KIND[tile["pai"]]
            after=left.copy()
            after[k]-=1
            choices=_tenpai_choices(held,k,after,sources)
            if choices:
                rows.append(dict(tile,choices=choices))
        result[cut]=rows
    return result
