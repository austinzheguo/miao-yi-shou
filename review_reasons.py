"""Public decision evidence shared by reviews, submitted drills and scheduling.

The tokens describe observable differences. They neither grade the decision
nor attempt to recover a hidden hand or an intention.
"""
from collections import Counter
import json
from functools import lru_cache

from mahjong_engine import mjai_to_deaka as face
from move_diagnosis import _threats

TITLES = {
    "substitute":"同向听换现物", "window":"刚通过的牌", "multiple":"多家安全覆盖",
    "quality":"一向听的兑现", "defend":"退守的进攻代价", "exposed":"副露与役牌",
    "riichi":"立直与听口", "call":"鸣牌与成役", "place":"顺位与点差",
    "efficiency":"向听与进张", "value":"宝牌与牌形", "wait":"振听与选待",
    "push":"继续押牌的代价", "shape":"牌形取舍", "other":"特殊动作",
}


def passing(events, seat):
    # Only an uninterrupted previous discard before our draw qualifies.
    # Never treat an older discard, a call, or a replacement draw as one.
    i = len(events) - 1
    if i < 1 or events[i]["type"] != "tsumo" or events[i]["actor"] != seat:
        return None
    i -= 1
    if events[i]["type"] == "reach_accepted":
        i -= 1
    if i >= 0 and events[i]["type"] == "dahai" and events[i]["actor"] == (seat-1) % 4:
        return events[i]["pai"]
    return None


def coverage(board, opt, recent):
    if opt.get("mjai_type") not in ("reach","dahai") or not opt.get("pai"):
        return set(),set()
    p = face(opt["pai"])
    safe = set(opt.get("genbutsu_vs") or [])
    for s, river in enumerate(board.get("discards",[])[1:4],1):
        if any(face(r["pai"]) == p for r in river):
            safe.add(s)
    now = {1,2,3}-safe if recent and face(recent)==p else set()
    return safe,now


def bonus(board, o):
    t=o.get("pai")
    return (int(t.endswith("r"))+sum(face(t)==face(d) for d in board.get("dora_tiles",[]))) if t else 0


def classify(board, a, b, recent=None, place=False):
    actions = {a["mjai_type"],b["mjai_type"]}
    if actions & {"chi","pon","daiminkan"}:
        return "call"
    if "reach" in actions:
        return "riichi"
    if actions != {"dahai"}:
        return "other"
    ri,threat = _threats(board)
    sa,ta = coverage(board,a,recent)
    sb,tb = coverage(board,b,recent)
    A,B = (sa|ta)&threat,(sb|tb)&threat
    x,y = a.get("shanten"),b.get("shanten")
    u,v = a.get("ukeire"),b.get("ukeire")
    good = all(type(n) is int for n in (x,y,u,v))
    if b.get("discard_furiten") != a.get("discard_furiten") and x==y==0:
        return "wait"
    if B>A and good and x==y and v>=u and bonus(board,b)<=bonus(board,a):
        return "substitute"
    if B>A and tb & threat:
        return "window"
    if len(threat)>1 and A!=B:
        return "multiple"
    if A>B and good and (x>y or x==y and v>u):
        return "defend"
    if place:
        return "place"
    if bonus(board,a)!=bonus(board,b):
        return "value"
    if good and x==1 and (y>1 or (threat and u<=12)):
        return "quality"
    if len(threat)>1:
        return "multiple"
    if threat:
        return "push" if ri else "exposed"
    if x==y==0:
        return "wait"
    if good and (x!=y or u!=v):
        return "efficiency"
    return "shape"


def annotate(pz,events,seat):
    opts=pz["all_legal"]
    recent=passing(events,seat)
    return dict(recent=recent,tags={str(o["action_idx"]):classify(pz["board"],o,opts[0],recent,
                pz.get("stage")=="avoid_four") for o in opts[1:]})


def position(events,seat,d):
    """Build only the visible prefix. The cached policy already chose its order."""
    import board_utils as bu
    import intent_analyzer as ia
    from miai_review import Public
    end=d["ev_idx"]
    if not 0<end<=len(events):
        raise ValueError("原谱时点已变更")
    pre=events[:end]
    b=bu.rotate_kyoku_state(bu.reconstruct_kyoku_state(pre),seat)
    if d.get("reaction_dora"):
        marker=d["reaction_dora"]
        b["dora_markers"].append(marker)
        b["dora_tiles"].append(bu.dora_from_marker(marker))
    public=Public(pre,seat)
    public.advance(end)
    vis=ia.count_visible_tiles(b)
    choices=[]
    for i,r in enumerate(d["options"]):
        o=dict(label=r["label"],mjai_type=r["type"],pai=r.get("tile"),action_idx=i,
               is_actual=i==d["actual_pos"],miai_prob=r["prob"],q_diff=r["gap"],q=-r["gap"])
        if o["mjai_type"] in ("reach","dahai"):
            t=o["pai"]
            if t not in b["human_hand"]:
                raise ValueError("切牌与原谱不一致")
            info=ia.compute_discard_ukeire(b,t,True,vis,include_furiten=True)
            o.update(info,effective_tiles=info.pop("tiles"),genbutsu_vs=[
                (s-seat)%4 for s in public.accepted if face(t) in public.rivers[s]])
        choices.append(o)
    if (choices[0]["label"]!=d["best_label"] or
            choices[d["actual_pos"]]["label"]!=d["actual_label"]):
        raise ValueError("评分来源不一致")
    pz=dict(board=b,all_legal=choices,turn=d["turn"],primary=d["primary"],
            stage="avoid_four" if d.get("avoid_four") else d.get("topic"))
    pz["lens"]=annotate(pz,pre,seat)
    return pz


def tag_row(events,seat,d):
    if not d.get("is_bad") or not d.get("options") or d.get("pending_teacher"):
        return None
    if d["topic"] in ("riichi","call"):
        return d["topic"]
    if d.get("avoid_four") and d["topic"]!="pressure":
        return "place"
    if d["topic"]!="pressure":
        return None
    # Only compare the two relevant moves while indexing newly synced games.
    try:
        slim=dict(d,actual_pos=1,options=[d["options"][0],d["options"][d["actual_pos"]]])
        return position(events,seat,slim)["lens"]["tags"].get("1")
    except (KeyError,IndexError,TypeError,ValueError):
        return None


@lru_cache(maxsize=2)
def _read_index(path,mtime):
    data=json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data,dict) else {}


def historical():
    # Optional first-install backfill. New replays store their own event tag.
    import paipu_store
    path=paipu_store.REPLAYS_DIR/"review-cues-2612-v1.json"
    try:
        return _read_index(path,path.stat().st_mtime_ns)
    except (OSError,ValueError):
        return {}


def weight(stats, pools, rows, cards, cues):
    latest={}
    for r in rows:
        latest.pop(r["item"],None)
        latest[r["item"]]=r
    for k,s in stats.items():
        freq=Counter()
        for ref,wrong,*_ in pools.get(k,()):
            if wrong:
                tag=cues.get(ref["index"])
                if tag in TITLES:
                    freq[tag]+=1
        recent=[r for i,r in latest.items() if cards[i]["topic"]==k][-24:]
        weak=Counter(r.get("cue") for r in recent if r["grade"]!="ok" and r.get("cue") in TITLES)
        ranked=sorted(freq,key=lambda c:(-weak[c],-freq[c],c))
        if not ranked:
            continue
        tag=ranked[0]
        scale=min(.15, .04*weak[tag])
        s["weight"]*=1+scale
        s["cue"]=dict(code=tag,title=TITLES[tag],cases=freq[tag],miss=weak[tag],boost=round(scale*100))
