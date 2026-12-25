"""Blind decision drills. Only public actions go to the question. Explain after submission."""

from board_utils import _ukeire_for_hand
from intent_analyzer import count_visible_tiles, compute_discard_ukeire
from jade_lesson import ron_table
from mahjong_engine import TILE_CN, TILE_NAMES_37, mjai_to_deaka as norm, is_near_best

CHAIR = ("自己", "下家", "对家", "上家")
CALL = ("chi", "pon", "daiminkan")
WIND = dict(东="E", 南="S", 西="W", 北="N")


def _tile(t):
    return TILE_CN.get(t, t)


def _name(o):
    if o["mjai_type"] in ("reach", "dahai"):
        return ("立直切" if o["mjai_type"]=="reach" else "切") + _tile(o["pai"])
    if o["mjai_type"]=="pon" and len(set(o["consumed"]))==1:
        return "碰"+_tile(o["pai"])
    if o["mjai_type"] in ("chi","pon"):
        action="吃" if o["mjai_type"]=="chi" else "碰"
        return "用"+"、".join(map(_tile,o["consumed"]))+action+_tile(o["pai"])
    return o["label"].split(" (")[0]


def _after_call(b, m):
    """Visible, legal post-call cuts, preserving red fives and forbidding kuikae."""
    if m["mjai_type"] not in ("chi","pon"):
        return []
    hand=list(b["human_hand"])
    for t in m["consumed"]:
        if t not in hand:
            return []
        hand.remove(t)
    take=norm(m["pai"])
    forbidden={take}
    if m["mjai_type"]=="chi":
        a,c=sorted(int(t[0]) for t in m["consumed"])
        if c==a+1:
            forbidden.update(str(n)+take[1] for n in (a-1,c+1) if 1<=n<=9)
    return list(dict.fromkeys(t for t in hand if norm(t) not in forbidden))


def placement(b):
    """A public, repeatable hypothetical payment. No dependence on action ranks."""
    if not (b.get("round_label","").startswith(("南3局","南4局"))
            and b.get("seat_ranks") and b["seat_ranks"][0] in (3,4)
            and len(b.get("scores",[]))==4):
        return None
    fourth=b["seat_ranks"].index(4)
    dealer=(b.get("seat_winds") or [""]*4)[fourth]=="东"
    choices=(1500,3900,5800,12000) if dealer else (1000,2000,3900,8000)
    # Pick one of the closest realistic payments around the actual gap.
    third,last=sorted(b["scores"],reverse=True)[2:]
    gap=third-last
    nearest=sorted(choices,key=lambda n:abs(gap-2*n))
    if gap==2*nearest[0] or "live_left" not in b:
        return nearest[0] if gap==2*nearest[0] else 3900
    return nearest[(b["live_left"]+b.get("honba",0))%2]


def prompts(q):
    # The tile names are already visible. Never send a ranking or the original choice.
    cuts={str(i):_after_call(q["board"],o) for i,o in enumerate(q["actions"])
          if o["mjai_type"] in ("chi","pon")}
    if cuts:
        q["post_call"]=cuts
    if amount:=placement(q["board"]):
        q["swing_points"]=amount


def _shape(o):
    n=o.get("shanten")
    if type(n) is not int or n<0:
        return ""
    seen=[_tile(t["pai"])+"×"+str(t["rem"]) for t in o.get("effective_tiles",[]) if t.get("rem",0)>0]
    waits="、".join(seen[:5])+("等" if len(seen)>5 else "")
    return ("听牌" if n==0 else f"{n} 向听")+f"，未见 {o.get('ukeire',0)} 枚"+("（"+waits+"）" if waits else "")


def _conditional(m, top):
    gap=max(0,top["q"]-m["q"])
    desc=f"你选{_name(m)}，{_shape(m)}。"
    if top["action_idx"]!=m["action_idx"] and gap<.005:
        desc+=f"与同路线的{_name(top)}评分接近，本步不必纠结先后。"
    elif top["action_idx"]!=m["action_idx"]:
        desc+=f"同一路线优先{_name(top)}，{_shape(top)}。路线内训练差 {gap:.2f}。"
    return desc, is_near_best(gap)


def _threats(b):
    declared={i for i in range(1,4) if b["riichi_declared"][i]}
    opened={i for i in range(1,4) if sum(m.get("type") in (*CALL,"kakan") for m in b["melds"][i])>=2}
    return declared,opened


def _rivals(seats):
    return "、".join(CHAIR[s] for s in sorted(seats)) or "无"


def _safe(b, move, declared, opened):
    river={s for s in declared|opened if any(norm(d["pai"])==norm(move["pai"]) for d in b["discards"][s])}
    # Only a riichi player's subsequent passed tiles are permanent evidence.
    return river | (declared & set(move.get("genbutsu_vs") or []))


def _role(b,m,role,t):
    melds=[*b["melds"][0],dict(type=m["mjai_type"],tiles=[*m["consumed"],m["pai"]])]
    values={"P","F","C",WIND.get(b["seat_winds"][0]),WIND.get(b["round_label"][0])}
    secured=next((x["tiles"][0] for x in melds if x["type"]!="chi" and x["tiles"][0] in values),None)
    hand=list(b["human_hand"])
    for tile in [*m["consumed"],t]:
        hand.remove(tile)
    secured=secured or next((x for x in hand if x in values and hand.count(x)>=3),None)
    note=""
    if m["pai"] in WIND.values() and m["pai"] not in values:
        note=f"这是{b['round_label'][0]}场，你坐{b['seat_winds'][0]}。{_tile(m['pai'])}是客风，碰它本身没有役。"
    if secured:
        return note+f"已有{_tile(secured)}的役牌刻子或杠子，保留它就有役。宝牌本身不能起和。"
    if role=="value":
        pairs=sorted({x for x in hand if x in values and hand.count(x)==2})
        if not pairs:
            return note+"这一切后连役牌对子也没有。若指望靠碰役牌成役，还得先凑对子，不能把这声当作已经有役。"
        visible=count_visible_tiles(b)
        unseen="、".join(f"{_tile(x)}还未见{4-visible[TILE_NAMES_37.index(x)]}枚" for x in pairs)
        return note+"保留的役牌对子中，"+unseen+"。对子本身还没有役，未见也不等于一定能碰到。"
    locked=[norm(p) for x in melds for p in x["tiles"]]
    if role=="simple":
        bad=next((p for p in locked if len(p)==1 or p[0] in "19"),None)
        return note+f"副露中已固定{_tile(bad)}，无法走断幺九。" if bad else "副露部分符合断幺九，仍需排掉手里的幺九和字牌，听牌时逐张检查是否有役。"
    if role=="flush":
        colors={p[1] for p in locked if len(p)==2}
        if len(colors)>1:
            return note+"副露已经跨花色，不能靠混一色或清一色和牌。"
        if colors:
            remove=[p for p in hand if len(norm(p))==2 and p[1] not in colors]
            return note+f"要做混一色，还要清掉其他花色 {len(remove)} 张。对照牌山剩余巡数，并检查这些牌对各家是否安全。"
        return note+"已经固定字牌，无法清一色。混一色要清掉目标花色之外的数牌，先数需要几巡。"
    return note+"没有已经确定的役牌刻子。先列出这声之后仍可成立的役，再判断提速是否值得。"


def _call(b,m,answers,add,shanten):
    if m["mjai_type"]=="daiminkan":
        add("杠后路线","大明杠后先摸岭上牌。未知补牌不能预设固定下一切。")
        return
    valid=_after_call(b,m)
    cut=answers.get("cut")
    if cut not in valid:
        add("鸣后下一切","无法核对食替限制或剩余手牌，本步不计。")
        return
    hand=list(b["human_hand"])
    for x in m["consumed"]:
        hand.remove(x)
    vis=count_visible_tiles(b)
    cache={}
    def evaluate(t):
        cards=hand.copy()
        cards.remove(t)
        n,tiles,left=_ukeire_for_hand(cards,vis,cache=cache)
        return n,-left,t,tiles
    n,neg,_,types=evaluate(cut)
    fast=min(map(evaluate,valid))
    change=shanten-n if isinstance(shanten,int) else None
    diff="" if change is None else "，向听数不变" if not change else ("，减少" if change>0 else "，增加")+str(abs(change))+" 向听"
    after="听牌" if n==0 else str(n)+" 向听"
    text=f"{_name(m)}后切{_tile(cut)}，{after}{diff}。未见进张 {-neg} 枚"
    if types:
        text+="，如"+"、".join(_tile(TILE_NAMES_37[k]) for k in sorted(types)[:4])
    if fast[:2]<(n,neg):
        text+=f"。只看速度，切{_tile(fast[2])}可到 {fast[0]} 向听、未见 {-fast[1]} 枚"
    add("鸣后牌形",text+"。这里按向听和未见张比较，不代表模型另评了下一切。")
    role=answers.get("role")
    plan={"simple":"断幺九","value":"役牌","flush":"混一色或清一色","other":"其他或待定"}.get(role)
    fixed=[norm(t) for x in b["melds"][0] for t in x["tiles"]]+[norm(t) for t in [*m["consumed"],m["pai"]]]
    blocked=((role=="simple" and any(len(t)==1 or t[0] in "19" for t in fixed))
             or (role=="flush" and len({t[1] for t in fixed if len(t)==2})>1))
    message=_role(b,m,role,cut)
    if blocked:
        message=("已固定的副露或杠子含幺九字牌，不能做断幺九。" if role=="simple"
                 else "已固定两种以上花色，混一色和清一色都不成立。")
    add("成役检查",(f"你计划走{plan}。" if plan else "")+message,False if blocked else None)


def _dama(b, m, response, add):
    if not response or not m or b["melds"][0] or not isinstance(m.get("shanten"),int):
        return
    labels={"break":"已经拆听","dead":"听牌但待牌全见","all":"每种待牌都有役",
            "some":"部分待牌有役","no":"都没有役"}
    detail=""
    if m["shanten"]>0:
        verdict="break"
        detail="先比较重新听牌的速度和能换来的打点，不能把拆听算作默听。"
    else:
        waits=ron_table(b,m)
        if any(not w["reach"] for w in waits):
            return  # Scoring library cannot substantiate this particular comparison.
        wins=sum(bool(w["dama"]) for w in waits)
        verdict="dead" if not waits else "no" if not wins else "all" if wins==len(waits) else "some"
        detail="，".join(_tile(w["tile"])+("有"+"、".join(w["yaku"]) if w["dama"] and w["yaku"] else
                       "有役" if w["dama"] else "无役") for w in waits[:5])
        if detail:
            detail+=("等" if len(waits)>5 else "")+"。"
        if verdict in ("some","no"):
            detail+="立直可补役。默听自摸另有门前清自摸和，仍要分开看。"
    add("默听有役判断",f"你选「{labels[response]}」。{_name(m)}后{labels[verdict]}。"+detail,response==verdict)


def explain(pz, ids, answer, chosen):
    """Return observable comparisons and within-branch policy gaps. No change to the actual grade."""
    if not answer:
        return None
    b=pz["board"]
    moves=pz["all_legal"]
    by={o["action_idx"]:o for o in moves}
    top=max(moves,key=lambda o:o["q"])
    picked=by[chosen]
    lines=[]
    def add(title,text,passed=None):
        lines.append(dict(title=title,text=text,passed=passed))
    def selected(key,types):
        pos=answer.get(key)
        if type(pos) is int and 0<=pos<len(ids) and by[ids[pos]]["mjai_type"] in types:
            return by[ids[pos]]
        return None
    groups={k:[o for o in moves if o["mjai_type"] in family] for k,family in
            [("reach",("reach",)),("plain",("dahai",)),("method",CALL),("pass",("none",))]}
    best={k:max(g,key=lambda o:o["q"]) for k,g in groups.items() if g}
    kind=None
    if answer.get("swing") and (payment:=placement(b)):
        third,fourth=sorted(b["scores"],reverse=True)[2:]
        gap=third-fourth
        outcomes={"ahead":"四位反超","tie":"恰好同分","behind":"四位仍落后"}
        swing=payment*2
        result="ahead" if gap<swing else "tie" if gap==swing else "behind"
        add("直击点差",f"你选「{outcomes[answer['swing']]}」。原差 {third:,} − {fourth:,} ＝ {gap:,} 点。"
            f"直击 {payment:,} 点，一加一减，点差缩小 {swing:,} 点，{outcomes[result]}"+(f" {abs(gap-swing):,} 点。" if gap!=swing else "。")+
            f"若四位从一位或二位荣和，只能缩小 {payment:,} 点差距。这里不含本场和供托。",result==answer["swing"])
    if "reach" in best and "plain" in best:
        kind="riichi"
        for key,title,types in (("reach","立直切牌",("reach",)),("plain","不立直的切牌",("dahai",))):
            m=selected(key,types)
            if not m:
                continue
            text,ok=_conditional(m,best[key])
            add(title,text,ok)
        a,z=best["reach"],best["plain"]
        _dama(b,selected("plain",("dahai",)),answer.get("dama"),add)
        tile=(selected("reach",("reach",)) or a)["pai"]
        alt=next((o for o in groups["plain"] if o["pai"]==tile),None)
        if alt and alt.get("shanten")==0 and alt.get("effective_tiles") is not None:
            waits=ron_table(b,alt)
            if waits:
                text="；".join(f"{_tile(w['tile'])}余{w['left']}，"+(f"默听 {w['dama']}" if w["dama"] else "默听无役")+f" / 立直 {w['reach']} 点" for w in waits[:4])
                furiten=alt.get("discard_furiten")
                if furiten is None:
                    furiten=compute_discard_ukeire(b,tile,include_furiten=True).get("discard_furiten")
                if furiten:
                    text="存在舍牌振听，不能荣和。立直也不能解除振听。"
                else:
                    text+="。按普通荣和估算，不含一发、里宝牌、本场与供托。"
                    if all(w["dama"] for w in waits):
                        text+="两种都能荣和，立直要付 1,000 点并失去后续自由切牌的机会。"
                add("固定切"+_tile(tile),text)
        if z.get("shanten",0)>0:
            add("先分清路线",f"不立直路线首选{_name(z)}会拆听，保留改良空间。这里比较的是立直与拆听，不能称作立直与默听。")
        pair=("reach","plain")
    elif "method" in best and "pass" in best:
        kind="call"
        m=selected("method",CALL)
        if m:
            a=best["method"]
            gap=a["q"]-m["q"]
            if len(groups["method"])>1:
                add("鸣牌方式",f"你选{_name(m)}。只比较鸣法，首选{_name(a)}，训练差 {gap:.2f}。",is_near_best(gap))
            else:
                add("鸣牌方式",f"唯一鸣法是{_name(m)}。先检验下一切，再判断是否值得开门。")
            _call(b,m,answer,add,pz.get("shanten"))
        pair=("method","pass")
    elif "plain" in best:
        declared,opened=_threats(b)
        danger=declared|opened
        if danger:
            kind="pressure"
            mask=sum(1<<s for s in danger)
            if type(answer.get("rivals")) is int:
                marked={i for i in (1,2,3) if answer["rivals"] & (1<<i)}
                add("威胁识别",f"你标记了{_rivals(marked)}。立直家为{_rivals(declared)}，两副露以上为{_rivals(opened)}。副露数量不能证明听牌。",answer["rivals"]==mask)
            covered={norm(o["pai"]) for o in groups["plain"] if _safe(b,o,declared,opened)>=danger}
            faces="可确认的共同现物为"+"、".join(map(_tile,sorted(covered))) if covered else "手中没有可确认的共同现物"
            safe=answer.get("safe")
            if safe:
                add("共同现物",f"你的判断是「{_tile(safe) if safe!='none' else '没有共同现物'}」。{faces}。现物只排除对应对手的荣和，不能保证对其他家安全。",not covered if safe=="none" else norm(safe) in covered)
            if top["mjai_type"]=="dahai" and picked["mjai_type"]=="dahai":
                for o,label in [(picked,"你的切牌"),(top,"首选切牌")] if top!=picked else [(picked,"你的切牌与首选一致")]:
                    safe_to=_safe(b,o,declared,opened)
                    add(label,f"{_name(o)}，{_shape(o)}。"+(f"是{_rivals(safe_to)}的现物。" if safe_to else "")+("尚不能排除"+_rivals(danger-safe_to)+"荣和。" if danger-safe_to else "覆盖了本题标记的全部威胁，仍要留意其他家。"))
                if answer.get("intent")=="fold" and covered and norm(picked["pai"]) not in covered:
                    add("计划与行动","你希望弃和，手中有覆盖所有标记威胁的现物，这次却选择了尚未确认安全的牌。回看是否有理由额外承担风险。")
                elif answer.get("intent")=="push" and picked.get("shanten",0)>pz.get("shanten",0):
                    add("计划与行动","你选择继续进攻，这一切却增加了向听数。检查是否为了打点、改良或安全而主动降速。")
        else:
            kind="shape"
        if picked["mjai_type"]=="dahai" and type(answer.get("shape")) is int and isinstance(picked.get("shanten"),int):
            n=picked["shanten"]
            estimate=("听牌","一向听","二向听","三向听或以上")[answer["shape"]]
            add("切后向听",f"你预判{estimate}。{_name(picked)}后实际为{_shape(picked)}。", min(n,3)==answer["shape"])
    if kind in ("call","riichi"):
        a,z=(best[k] for k in pair)
        chosen_side=next((k for k in pair if picked in groups[k]),None)
        if chosen_side and top in groups[pair[0]]+groups[pair[1]]:
            policy=top["q"]-best[chosen_side]["q"]
            cost=best[chosen_side]["q"]-picked["q"]
            desc=f"你最终选{_name(picked)}。"
            if not is_near_best(policy):
                desc+=("关键在于是否鸣牌。" if kind=="call" else "关键在于是否立直。")
                desc+=f"对照{_name(top)}，即使在所选路线里取最优动作，仍有 {policy:.2f} 训练差。"
            elif not is_near_best(cost):
                desc+=f"路线可以保留，重点比较同一路线的{_name(best[chosen_side])}。"
            elif picked==top:
                desc+="与首选一致。"
            else:
                desc+="路线与具体动作分别看都很接近首选。"
            add("最后的取舍",desc+f"路线差 {policy:.2f} ＋ 路线内差 {cost:.2f} ＝ 总训练差 {policy+cost:.2f}（显示值经四舍五入，非点数）。",is_near_best(policy))
    if not kind or not lines:
        return None
    aim={"win":"打点和成役","tempo":"听牌速度","safe":"防守退路","place":"顺位条件"}.get(answer.get("aim"))
    intent={"fold":"弃和","turn":"迂回","push":"进攻"}.get(answer.get("intent"))
    if aim or intent:
        plan=" · ".join(x for x in (intent,aim) if x)
        check={"win":"检查副露后的役、默听有役与否以及跳档所需的番数。",
               "tempo":"先比较向听数，再数同一阶段的未见进张。",
               "safe":"检查这一切对哪家安全，并留好下一巡的退路。",
               "place":"把自摸、直击、横移分别代入点差，不要只看和牌点数。"}.get(answer.get("aim"),"")
        if answer.get("aim")=="tempo" and picked["mjai_type"]=="dahai":
            playable=[o for o in groups["plain"] if type(o.get("shanten")) is int and type(o.get("ukeire")) is int]
            if playable:
                speed=min(playable,key=lambda o:(o["shanten"],-o["ukeire"]))
                check=f"只按向听最少、进张最多排序，可{_name(speed)}，{_shape(speed)}。"
                if (picked.get("shanten"),picked.get("ukeire"))!=(speed["shanten"],speed["ukeire"]):
                    check+="你选择了较慢的牌形。再看看换来多少打点或安全性。"
                else:
                    check+="你保留了最高速度，仍要核对成役、牌形和风险。"
        if answer.get("aim")=="place" and b.get("scores") and b["seat_ranks"][0] in (3,4):
            gap=sorted(b["scores"])[1]-min(b["scores"])
            check=f"当前三四位差 {gap:,} 点。忽略本场和供托，四位直击三位需超过 {gap//2:,} 点才能严格反超，同分时还需核对起家顺序。"
        add("你的出发点",plan+"。"+check)
    return dict(kind=kind,rows=lines)
