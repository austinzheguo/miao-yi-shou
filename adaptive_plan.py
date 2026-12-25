"""Recompute unopened Jade South packs. Never change an issued pack or a grade."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date
from threading import Lock
from time import monotonic
import hashlib
import json

import analysis_cache
import august_course
import coach_records as records
import growth_report as growth
import jade_course as jade
import paipu_store
import study_catalog
import review_reasons

LESSONS = {k: (title, guide) for k, title, guide in jade.TOPICS.values()}
LESSONS.update({
    "open": ("开门后押退", "先说清自己的役和打点，再检查还要推几张危险牌、下一巡能不能退出。"),
    "call": ("第一声鸣牌", "先选鸣或不鸣。若要鸣，把用哪两张、鸣后切什么、靠什么役和牌说完整。"),
    "place": ("南三南四顺位", "先算追上一位和守住当前顺位各需要多少点，再比较自摸、直击和流局。"),
})
SHORT = dict(guard="立直防守", riichi="立直取舍", threat="多副露", open="开门押退",
             call="首鸣", place="南场顺位")
FOLLOW_UP = {
    "guard":"按最近六切找新增现物。上巡能暂时通过的牌，这巡对每家立直者还安全吗？",
    "riichi":"从现在的手牌重新算待牌、振听和打点。上一次没立，这次有没有足以改选的信息？",
    "threat":"看最近六切和各家副露。上巡推过一张，这巡拿什么收益换下一次风险？",
    "open":"重新数副露后的有效进张和余下巡数。对手加速后，自己还有几张牌可以退？",
    "call":"之前放过的鸣牌机会不决定这一声。先找成役路线，再比较吃碰后留下的搭子与安全牌。",
    "place":"把剩余巡数和当前点差放在一起。临近流局，争听牌、避免放铳各能保住什么顺位？",
}
# All IDs fit both SQLite INTEGER and JavaScript Number. Legacy IDs 1..200 stay intact.
def _item(digest, hand, event):
    return 1000 + int(records.digest(digest, hand, event)[:12], 16)


def _hand(ref):
    return ref["digest"], ref["hand"]


def _pins(c, *, create=False):
    if not create and not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jade_packs'").fetchone():
        return {}
    c.execute("""CREATE TABLE IF NOT EXISTS jade_packs(
        scope TEXT NOT NULL, step INTEGER NOT NULL, manifest TEXT NOT NULL,
        PRIMARY KEY(scope,step))""")
    return {step: json.loads(data) for step, data in c.execute(
        "SELECT step,manifest FROM jade_packs WHERE scope=?", (jade.SCOPE,))}


def _state():
    with records.db() as c:
        jade._table(c)
        c.execute("BEGIN")
        pins = _pins(c)
        rows = jade.history_from(c)
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='jade_extra'").fetchone():
            pins[0]=[json.loads(r[0]) for r in c.execute(
                "SELECT ref FROM jade_extra WHERE scope=?", (jade.SCOPE,))]
        old = list(c.execute("""SELECT mode,focus,level,grade,day FROM attempts
            WHERE scope=? AND version=? AND mode IN ('august','august_fresh','august_check')
            ORDER BY rowid""", (august_course.SCOPE, records._VERSION)))
    return pins, rows, old


def _signals(rows, old, cards, originals):
    # Only the latest attempt at each position supplies evidence. Repeating one
    # familiar question cannot swamp the whole course or multiply the backlog.
    key_to_unit = {r["board_hash"]:u["id"] for u in originals for r in u["cards"]}
    recent = defaultdict(dict)
    def put(k, key, day, grade, marked=False):
        if k not in LESSONS:
            return
        recent[k].pop(key, None)
        recent[k][key] = day, grade, marked
    for n, (mode, focus, level, grade, day) in enumerate(old):
        key = level if mode == "august" else (mode, n)
        put(key_to_unit.get(level, focus), key, day, grade)
    for r in rows:
        if r.get("verified_later"):
            put(cards[r["item"]]["topic"], r["item"], r["day"], "ok")
        else:
            put(cards[r["item"]]["topic"], r["item"], r["day"], r["grade"], r["marked"] or jade.step_miss(r))
    result = {}
    for k in LESSONS:
        recent24 = sorted(recent[k].values(), key=lambda t:t[0])[-24:]
        result[k] = dict(practiced=len(recent24), mistakes=sum(g=="bad" for _,g,_ in recent24),
                         close=sum(g=="mid" for _,g,_ in recent24),
                         marked=sum(bool(m) for _,_,m in recent24),
                         unresolved=sum(g!="ok" or bool(m) for _,g,m in recent24))
    return result


def priorities(scenes, training):
    """Use rates per opportunity, not raw counts or the chance of ever erring."""
    result = {}
    for k in LESSONS:
        a, t = scenes[k], training[k]
        first = a["first"]
        later_n, later_bad = a["n"]-first["n"], a["bad"]-first["bad"]
        # 20 virtual opportunities keep thin samples from dominating. Later
        # choices get their own denominator (not all subsequent turns are errors).
        base = (first["bad"]+2)/(first["n"]+20)
        later = (later_bad+20*base)/(later_n+20)
        risk = .65*base + .35*later
        if a["hands"] < 20 or a["bad_games"] < 2:
            risk = min(.05, risk)
        errors = t["mistakes"]+.5*t["close"]+.3*t["marked"]
        weight = .025 + risk*(1+6/(6+t["practiced"]))*.5 + .35*errors/(6+t["practiced"])
        result[k] = dict(title=LESSONS[k][0], first=first["n"], bad=first["bad"],
                         later=later_n, later_bad=later_bad, weight=weight, **t)
    return result


def _sources():
    entries = paipu_store.list_entries("majsoul")
    doc = study_catalog.current(entries)
    groups, _ = growth._scopes(entries, doc["study_catalogs"])
    kind = "catalog" if any(c.get("rolling") for c in doc["study_catalogs"]) else "local"
    slots = next((g["games"] for g in groups if g["kind"]==kind and g["room"]==12
                  and g["key"]==growth._AUGUST), [])
    return slots


def _candidates(slots, ledgers, excluded, originals, cues=None):
    saved=review_reasons.historical() if cues is not None else {}
    pools = defaultdict(list)
    blocked = {(c["source"], c["pov"], c["round_idx"]) for u in originals for c in u["cards"]}
    for ix, s in enumerate(slots[:200]):
        if not s.summary:
            continue
        source = august_course._reference(s.entry)
        ledger = ledgers[s.entry["id"]]
        rounds = {r["round_idx"]:r for r in ledger["rounds"]}
        seen = set()
        for row in ledger["decisions"]:
            if ledger.get("primary") and not row.get("primary"):
                continue
            hand, ev = row["round_idx"], row["ev_idx"]
            digest = ledger["digest"]
            if (digest, hand) in excluded or source and (*source,hand) in blocked:
                continue
            for k in growth._tags(row, rounds[hand], s.seat, 12):
                if k not in LESSONS:
                    continue
                first = (hand,k) not in seen
                seen.add((hand,k))
                if row["kind"] not in ("reach","call","dahai","pass"):
                    continue
                # Avoid a win, special draw or kan as the leading alternative.
                if k=="place" and row["topic"] not in ("discard","pressure"):
                    continue
                if k=="riichi" and row["best_idx"] in (42,43,44,45):
                    continue
                if not row["is_bad"] and not row["is_best"]:
                    continue
                if not row["is_bad"] and not first and row["kind"]=="pass":
                    continue
                ref = dict(index=_item(digest,hand,ev), digest=digest, hand=hand, event=ev, seat=s.seat,
                           topic=k, turn=row["turn"], start=s.start, dynamic=True, initial=first)
                if cues is not None and row["is_bad"]:
                    cue=row.get("review_cue") or saved.get(digest+"."+str(s.seat),{}).get(f"{hand}.{ev}")
                    if cue in review_reasons.TITLES:
                        cues[ref["index"]]=cue
                pools[k].append((ref, row["is_bad"], first, ix, row["q_loss"], row["kind"]))
    return pools


def _locked(pins, rows, cards):
    locked = {}
    for n, refs in pins.items():
        locked[n] = []
        for ref in refs:
            i = ref["index"]
            if ref.get("dynamic") and i != _item(ref["digest"],ref["hand"],ref["event"]):
                raise ValueError("无法核对已开组的原谱编号。请检查训练备份。")
            if cards.setdefault(i, ref) != ref:
                raise ValueError("题目来源冲突，已保留原训练记录。")
            locked[n].append(i)
    submitted = defaultdict(list)
    for r in rows:
        if r["item"] not in cards:
            raise ValueError("已答题的原谱引用缺失。请检查训练备份。")
        if r["step"]:
            submitted[r["step"],r["session"]].append(r["item"])
    for (n,_),ids in submitted.items():
        if locked.setdefault(n,ids) != ids or len(ids)!=(4 if n<=24 else 3):
            raise ValueError("同一组已有不同题目，已停止自动排课。")
    return locked


def _allocate(cards, locked, rows, pools, stats, available, visible=frozenset(), cues=None):
    plan = dict(locked)
    used = {_hand(cards[i]) for group in locked.values() for i in group}
    previous = {}
    for r in rows:
        previous[r["item"]] = r
    scheduled = Counter()
    latest_day = {}
    submitted = {r["step"] for r in rows}
    in_progress = {i for n,ids in locked.items() if n not in submitted for i in ids}
    for n, ids in locked.items():
        for i in ids:
            latest_day[i] = max(latest_day.get(i,0),(n+1)//2)
        if n<=24:
            scheduled[cards[ids[0]]["topic"]] += 1
    days, chosen, game_count = defaultdict(set), {}, Counter()
    for n, ids in locked.items():
        days[(n+1)//2].update(cards[i]["digest"] for i in ids)
        game_count.update(cards[i]["digest"] for i in ids)
    # Controls and disagreements are interleaved, never in a fixed answer slot.
    # A whole hand is held out, even if it matched several different skills.
    for k, items in pools.items():
        items.sort(key=lambda it: (it[3]//20, -min(it[4],4), it[0]["index"]))
    order = sorted(stats, key=lambda k:-stats[k]["weight"])
    def choose(k, day, bad, initial, local, before):
        pool = pools.get(k, ())
        def cost(it):
            ref, wrong, first, age, gap, action = it
            # Never use the diagnosis to choose holdouts or replace a control.
            focus=stats[k].get("cue",{})
            match=(day<13 and bad and wrong and cues and focus and
                   cues.get(ref["index"])==focus["code"])
            bonus=(.85 if focus.get("miss") else .42) if match else 0
            return (-bonus + int(wrong!=bad)*10 + int(first!=initial)*1.3 + game_count[ref["digest"]]*.8
                    + age/95 - min(gap,3)*.16 + .45*(action=="pass"))
        options = (it for it in pool if _hand(it[0]) not in used and it[0]["digest"] not in local
                   and (day<13 or _hand(it[0]) not in visible)
                   and it[0]["index"] not in before)
        item = min(options,key=cost,default=None)
        return item[0] if item else None

    # Allocate holdouts first. Training cannot exhaust them, and each exam
    # samples all six topics without exposing the order in the calendar.
    for n in [25,26,27,28,*range(1,25)]:
        if n in locked:
            continue
        day = (n+1)//2
        local = set(days[day])
        exam = day>=13
        if exam:
            keys = sorted(LESSONS,key=lambda k:records.digest("exam",day,k))
            topics = keys[0:3] if n%2 else keys[3:]
        else:
            other = plan.get(n+1 if n%2 else n-1)
            avoid = cards[other[0]]["topic"] if other else ""
            ranked = sorted((k for k in order if pools.get(k)),
                            key=lambda k:(k==avoid, (scheduled[k]+.7)/stats[k]["weight"]))
            if not ranked:
                continue
            topics = [ranked[0]]*4
        picked = []
        if not exam:
            # At most one spaced correction per group. Never draw a review
            # from a later day just because the user trained out of order.
            backlog = [i for i,r in previous.items() if jade.outstanding(r)
                       and i in available and cards[i]["topic"]==topics[0]
                       and 0<latest_day.get(i,0)<=day-2 and i not in chosen
                       and cards[i]["digest"] not in local and i not in in_progress]
            if backlog:
                i = min(backlog, key=lambda i:(latest_day[i],previous[i]["day"],i))
                picked.append(cards[i])
                local.add(cards[i]["digest"])
        for pos,k in enumerate(topics[len(picked):],len(picked)):
            x = stats[k]
            # Emphasize the weaker decision phase, periodically training the
            # other one as a contrast. The guide below reflects actual pulls.
            later = (x["later_bad"]+2)/(x["later"]+20) > (x["bad"]+2)/(x["first"]+20)
            if scheduled[k]%3==2:
                later = not later
            initial = pos%2==0 if exam else (pos!=2) != later
            wrong = (pos+n)%3!=0 if exam else pos!=3
            ref = choose(k,day,wrong,initial,local,previous)
            if not ref and exam:
                ref = next((r for alt in order if (r:=choose(alt,day,wrong,initial,local,previous))),None)
            if not ref:
                break
            picked.append(ref)
            local.add(ref["digest"])
        if len(picked)!=len(topics):
            continue
        picked.sort(key=lambda r: records.digest(n,r["index"]))
        plan[n] = []
        for ref in picked:
            i = ref["index"]
            if cards.setdefault(i, ref)!=ref:
                raise ValueError("题目标识冲突，请重新核对原谱。")
            chosen[i] = n
            plan[n].append(i)
            used.add(_hand(ref))
            game_count[ref["digest"]] += 1
        days[day] = local
        if not exam:
            scheduled[topics[0]] += 1
    return plan


@dataclass
class Schedule:
    cards: dict
    plan: dict
    rows: list
    library: dict
    locked: dict
    stats: dict
    ready: int
    window: int
    newest: int
    fallback: set
    primary: int = 0
    choices: dict | None = None
    sources: dict | None = None
    cues: dict | None = None

    def practice(self, topic):
        import secrets
        if topic not in LESSONS and topic!="mix":
            raise ValueError("请选择有效的训练主题。")
        keys=list(LESSONS) if topic=="mix" else [topic]*4
        rng=secrets.SystemRandom()
        rng.shuffle(keys)
        used={_hand(ref) for ref in self.cards.values()}
        ids=[]
        for n,key in enumerate(keys[:4]):
            pool=[r for r in self.choices.get(key,()) if _hand(r[0]) not in used]
            # Include controls. A question appearing here is not itself a hint.
            options=[r for r in pool if r[1]==(n%3!=2)] or pool
            if not options:
                continue
            focus=self.stats.get(key,{}).get("cue",{}).get("code")
            if n==0 and focus and self.cues:
                options=[it for it in options if it[1] and self.cues.get(it[0]["index"])==focus] or options
            ref=dict(rng.choice(options[:32])[0],practice=True)
            i=ref["index"]
            ids.append(i)
            self.cards[i]=ref
            self.library[i]=self.sources[ref["digest"],ref["seat"]]
            used.add(_hand(ref))
        if not ids:
            raise ValueError("此主题暂时没有新题。可重练之前的错题，或同步更多玉南牌谱。")
        rng.shuffle(ids)
        title,guide=LESSONS.get(topic,("实战混练","先判断这手的关键问题，再决定怎样打。"))
        return ids,title,guide

    def freeze(self, step):
        if step in self.locked:
            return
        refs = [self.cards[i] for i in self.plan[step]]
        with records.db() as c:
            c.execute("BEGIN IMMEDIATE")
            jade._table(c)
            pins = _pins(c,create=True)
            if step in pins:
                if pins[step]!=refs:
                    raise ValueError("此组已在另一窗口打开，请从训练计划重新进入。")
                return
            if set(pins)-set(self.locked) or c.execute(
                "SELECT COUNT(*) FROM jade_answers WHERE scope=?", (jade.SCOPE,)).fetchone()[0]!=len(self.rows):
                raise ValueError("训练进度刚刚更新，请返回计划再打开这一组。")
            c.execute("INSERT INTO jade_packs VALUES(?,?,?)",
                      (jade.SCOPE,step,json.dumps(refs,ensure_ascii=False,separators=(",",":"))))

    def describe(self, menu):
        used = set()
        first = {}
        for r in self.rows:
            first.setdefault(r["item"],r)
        breakdown = [dict(title=title,first=jade._summary(
            [r for i,r in first.items() if self.cards[i]["topic"]==k])) for k,(title,_) in LESSONS.items()]
        menu["adaptive"] = dict(primary=self.primary,ready=self.ready, window=self.window, newest=self.newest,
                                scores=self.stats, fallback=len(self.fallback), breakdown=breakdown)
        for d in menu["days"]:
            exam = d["day"]>=13
            for s in d["steps"]:
                n = s["step"]
                ids = self.plan[n]
                s.update(locked=n in self.locked, fallback=n in self.fallback)
                if not exam:
                    k = self.cards[ids[0]]["topic"]
                    mixed = any(self.cards[i]["topic"]!=k for i in ids)
                    later = sum(self.cards[i].get("initial") is False for i in ids)
                    initial = sum(self.cards[i].get("initial") is True for i in ids)
                    focus = "后续判断" if later>initial else "首次判断" if initial>later else "综合判断"
                    guide = FOLLOW_UP[k] if later>initial else LESSONS[k][1]
                    s.update(skill="" if mixed else k, label="混练" if mixed else LESSONS[k][0],
                             emphasis=focus if not mixed and (later or initial) else "",
                             guide="先判断场景再选牌，交卷后对照原谱。" if mixed else guide,
                             revisit=len(set(ids)&used))
                used.update(ids)
            if exam:
                d.update(short="盲测",title="独立盲测",guide="独立作答，写下理由。整组交卷后再看专题与实战讲解。")
            else:
                active = next((s for s in d["steps"] if not s["done"]),d["steps"][0])
                k = active["skill"]
                d.update(short=SHORT.get(k,"混练"), title=active["label"], skill=k,
                         guide=active["guide"])
        return menu


def snapshot():
    pins, rows, old = _state()
    fixed, original_plan, _ = jade.book()
    cards = dict(fixed)
    for ref in pins.pop(0,[]):
        i=ref["index"]
        if i!=_item(ref["digest"],ref["hand"],ref["event"]) or i in cards:
            raise ValueError("无法核对额外实战练习，请检查训练备份。")
        cards[i]=ref
    locked = _locked(pins,rows,cards)
    slots = _sources()
    # Beyond the rolling window load only the digests needed for existing
    # assignments and the original library. Don't decompress an entire career.
    wanted = {r["digest"] for r in cards.values()}
    available = {}
    to_read = [s for s in slots[:200] if s.entry]
    for s in slots[200:]:
        if not s.entry:
            continue
        try:
            if hashlib.sha256(analysis_cache.source_bytes(s.entry)).hexdigest() in wanted:
                to_read.append(s)
        except (ValueError, OSError, KeyError):
            continue
    import training_model as teacher
    records_by_uuid=teacher.catalog()
    ledgers = analysis_cache.get_many([s.entry for s in to_read])
    for s in to_read:
        data = ledgers.get(s.entry["id"])
        if not data or data.get("pov_seat")!=s.seat:
            continue
        try:
            effective=teacher.ledger(s.entry,data,records_by_uuid)
            s.summary = growth._summary(s,data,12,effective)
            ledgers[s.entry["id"]]=effective
        except (KeyError,ValueError,TypeError,IndexError,AttributeError,OverflowError):
            continue
        s.status = "ready"
        available[data["digest"],s.seat] = s.entry, data
    original = json.loads(august_course.COURSE.read_text(encoding="utf-8-sig"))
    window = slots[:200]
    primary=sum(bool(s.summary and s.summary.get("primary")) for s in window)
    if primary:
        # Pending replays remain available to pinned sessions. Do not pool
        # raw Q differences with policy weights in automatic assignments.
        for s in window:
            if s.summary and not s.summary.get("primary"):
                s.summary=None
                s.status="pending"
    period = growth._period(window)
    # Keep historical results in progress, without treating a different rubric as current evidence.
    import transfer_report
    excluded = {_hand(r) for r in cards.values()}
    cues={}
    pools = _candidates(window,ledgers,excluded,original,cues)
    def library():
        return {i:available[r["digest"],r["seat"]] for i,r in cards.items()
                if (r["digest"],r["seat"]) in available}
    if rows:
        import review_queue
        try:
            review_queue.join_history(rows,cards,library())
        except (OSError, ValueError, KeyError):
            pass  # Keep the original schedule usable if optional review data is unavailable.
    if primary:
        with records.db() as c:
            old = c.execute("""SELECT a.mode,a.focus,a.level,a.grade,a.day FROM attempts a
                JOIN session_teacher t USING (session,pos) WHERE scope=? AND version=?
                AND a.mode IN ('august','august_fresh','august_check') AND t.model=? AND t.rubric=?
                ORDER BY a.rowid""",(august_course.SCOPE,records._VERSION,jade.MiaiModel.tag,jade.SCORE_VERSION)).fetchall() if c.execute(
                "SELECT 1 FROM sqlite_master WHERE name='session_teacher'").fetchone() else []
    evidence=[r for r in rows if jade.current(r)] if primary else rows
    stats = priorities(period["scenes"],_signals(evidence,old,cards,original))
    transfer_report.reinforce(stats,window,cards)
    review_reasons.weight(stats,pools,[r for r in evidence if not r.get("verified_later")],cards,cues)
    visible = {(sample["stamp"],sample["hand"]) for scope in (window,window[:50])
               for key in ("examples","first_examples")
               for group in growth._examples(scope,key).values() for sample in group if sample.get("stamp")}
    plan = _allocate(cards,locked,rows,pools,stats,library(),visible,cues)
    fallback = set(original_plan)-set(plan)
    plan = {n:plan.get(n,ids) for n,ids in original_plan.items()}
    return Schedule(cards,plan,rows,library(),locked,stats,period["ready"],len(window),
                    period["newest"],fallback,primary,pools,available,cues)


# Reuse a read-only analysis between the dashboard and starting a drill.
# Copy per-request state (not the large ledgers). Source hashes are still
# verified by jade.build and durable assignments by Schedule.freeze.
_recent = None
_recent_lock = Lock()


def _stamp():
    base = paipu_store.REPLAYS_DIR
    files = ("index.json", "study_progress.json", "training.sqlite3", "training.sqlite3-wal",
             "move_analysis.sqlite3", "move_analysis.sqlite3-wal", "review-cues-2612-v1.json",
             "account-sync/history-12.json", "miai-c-2612", "majsoul")
    def stat(path):
        try:
            info=path.stat()
        except FileNotFoundError:
            return None
        return info.st_mtime_ns, info.st_size
    return (str(base),date.today(),stat(study_catalog.PATH),tuple(stat(base/f) for f in files))


def for_training():
    global _recent
    with _recent_lock:
        stamp=_stamp()
        if _recent is None or _recent[0]!=stamp or monotonic()-_recent[1]>45:
            _recent=None
            plan=snapshot()
            if stamp==_stamp():
                _recent=(stamp,monotonic(),plan)
        else:
            plan=_recent[2]
        return replace(plan, cards=dict(plan.cards), library=dict(plan.library),
                       rows=[dict(r) for r in plan.rows])
