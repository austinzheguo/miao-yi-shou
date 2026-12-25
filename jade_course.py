"""Two weeks of POV-only exercises from the pinned Jade South replays."""
from __future__ import annotations

from datetime import date
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3

from mahjong_engine import MiaiModel
from move_scoring import SCORE_VERSION
import analysis_cache
import coach_records as records
import growth_report
import move_diagnosis
import replay_intake
import review_paipu

SCOPE = records.digest("jade14-v1", records._VERSION, replay_intake._OWNER)
TOPICS = {
    "A": ("guard", "门清对立直", "逐家找现物。再找第二张候选，数清各自切后会少哪些进张。"),
    "B": ("riichi", "立直取舍", "先定切牌和待牌，再说默听的役。缴棒以后，能否承受下一张危险牌？"),
    "C": ("threat", "多副露压力", "指出已亮出的役与宝牌。对手刚打了什么？现在有哪些能兼顾速度的退路？"),
}
DAYS = [
    ("各家现物的交集", "按立直顺序逐家核对，报出至少两张候选。"),
    ("为安全付出几枚", "同向听再比进张。检查对子、指示牌与已见的边张。"),
    ("四位时怎样继续攻", "先说追分需要多少点，再决定要不要退向听。"),
    ("默听能否荣和", "报出役、待牌和未见枚数。赤牌和宝牌本身不能提供役。"),
    ("换一次雀头", "换切后重新拆牌。分开评估切牌与立直宣言。"),
    ("追立前先算点差", "先问宣言牌能否过，再算缴棒后的顺位和多一番的价值。"),
    ("谁已亮出打点", "说明场风、自风、三元牌与明面宝牌。副露多不等于已听牌。"),
    ("每巡更新退路", "看最近六切。对方刚打的牌能否代替你原先准备拆掉的牌？"),
    ("收手还是保形", "深巡数未见和牌张，落后时找保住有价值两面的安全牌。"),
    ("混练 · 找第二选择", "先说哪张最想切，再列一张能改变风险或待牌的候选。"),
    ("混练 · 改变条件", "说出一条足以让自己改选的新信息，标记犹豫题，下一天再做。"),
    ("混练 · 算顺位收益", "看看庄家和点差。先找能达到目标的最低得点。"),
    ("盲测 · 上半场", "独立选牌，写下理由。先不提示专题，交卷后再核对。"),
    ("盲测 · 下半场", "独立作答。复盘时对照当时的理由，找出遗漏的信息。"),
]


@lru_cache(maxsize=1)
def book():
    path = Path(__file__).parent / "courses" / "jade14.json"
    raw = json.loads(path.read_text(encoding="utf8"))
    cards = {int(k): v for k, v in raw["cards"].items()}
    plan = {}
    for day, series in enumerate(raw["days"], 1):
        half = len(series) // 2
        plan[day * 2-1], plan[day * 2] = series[:half], series[half:]
    return cards, plan, raw["extra"]


def _table(c):
    c.execute("""CREATE TABLE IF NOT EXISTS jade_answers(
      scope TEXT NOT NULL, session TEXT NOT NULL, pos INTEGER NOT NULL, day TEXT NOT NULL,
      step INTEGER NOT NULL, item INTEGER NOT NULL, chosen INTEGER NOT NULL,
      grade TEXT NOT NULL, gap REAL NOT NULL, marked INTEGER NOT NULL, reason TEXT NOT NULL,
      PRIMARY KEY(scope,session,pos))""")


def history():
    with records.db() as c:
        _table(c)
        return history_from(c)


def history_from(c):
    cur = c.cursor()
    cur.row_factory = sqlite3.Row
    rows = [dict(r) for r in cur.execute(
        "SELECT * FROM jade_answers WHERE scope=? ORDER BY rowid", (SCOPE,))]
    if rows and c.execute("SELECT 1 FROM sqlite_master WHERE name='session_teacher'").fetchone():
        models = {(s,p):(m,v) for s,p,m,v in c.execute("SELECT * FROM session_teacher")}
        for r in rows:
            if info := models.get((r["session"], r["pos"])):
                r["primary"],r["teacher_version"] = info
    if rows and c.execute("SELECT 1 FROM sqlite_master WHERE name='jade_cues'").fetchone():
        cues={(s,p):t for s,p,t in c.execute("SELECT session,pos,tag FROM jade_cues WHERE scope=?",(SCOPE,))}
        for r in rows:
            if tag:=cues.get((r["session"],r["pos"])):
                r["cue"]=tag
    if rows and c.execute("SELECT 1 FROM sqlite_master WHERE name='jade_reasoning'").fetchone():
        saved={(s,p):detail for s,p,detail in c.execute(
            "SELECT session,pos,detail FROM jade_reasoning WHERE scope=?",(SCOPE,))}
        for r in rows:
            if detail:=saved.get((r["session"],r["pos"])):
                r["reasoning"]=json.loads(detail)
    return rows


def save(token, step, results, marks, notes, *, extra=()):
    """Keep a retry idempotent, including the original reason and hesitation."""
    sid = records.digest(token)
    rows = [(r["jade"]["index"], r["chosen"], r["grade"], r["gap"], int(m), n)
            for r, m, n in zip(results, marks, notes, strict=True)]
    with records.db() as c:
        _table(c)
        c.execute("BEGIN IMMEDIATE")
        old = c.execute("""SELECT item,chosen,grade,gap,marked,reason FROM jade_answers
            WHERE scope=? AND session=? ORDER BY pos""", (SCOPE, sid)).fetchall()
        if old:
            if old != rows:
                raise ValueError("本组已经交卷，请回到计划查看第一次提交的答案。")
            return
        today = date.today().isoformat()
        records.mark_teacher(c,sid,results)
        c.execute("""CREATE TABLE IF NOT EXISTS jade_reasoning(
            scope TEXT,session TEXT,pos INTEGER,detail TEXT NOT NULL,
            PRIMARY KEY(scope,session,pos))""")
        c.executemany("INSERT INTO jade_reasoning VALUES(?,?,?,?)",
            [(SCOPE,sid,i,json.dumps(r["reasoning"],ensure_ascii=False))
             for i,r in enumerate(results) if r.get("reasoning")])
        c.execute("""CREATE TABLE IF NOT EXISTS jade_cues(
            scope TEXT, session TEXT, pos INTEGER, tag TEXT NOT NULL,
            PRIMARY KEY(scope,session,pos))""")
        c.executemany("INSERT INTO jade_cues VALUES(?,?,?,?)",
            [(SCOPE,sid,i,r["cue"]) for i,r in enumerate(results) if r.get("cue")])
        if extra:
            c.execute("""CREATE TABLE IF NOT EXISTS jade_extra(
                scope TEXT, item INTEGER, ref TEXT NOT NULL, PRIMARY KEY(scope,item))""")
            for ref in extra:
                c.execute("INSERT OR IGNORE INTO jade_extra VALUES(?,?,?)",
                          (SCOPE,ref["index"],json.dumps(ref,ensure_ascii=False)))
                stored = c.execute("SELECT ref FROM jade_extra WHERE scope=? AND item=?",
                                   (SCOPE,ref["index"])).fetchone()[0]
                if json.loads(stored)!=ref:
                    raise ValueError("练习内容已变化，请刷新训练页。")
        c.executemany("INSERT INTO jade_answers VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      ((SCOPE, sid, i, today, step, *r) for i, r in enumerate(rows)))


def _summary(rows):
    return dict(n=len(rows), good=sum(r["grade"] == "ok" for r in rows),
                bad=sum(r["grade"] == "bad" for r in rows), marked=sum(r["marked"] for r in rows))


def step_miss(r):
    return any(m.get("passed") is False for m in r.get("reasoning",{}).get("rows",[]))


def outstanding(r):
    return not r.get("verified_later") and (r["grade"]!="ok" or r["marked"] or step_miss(r))


def current(r):
    return r.get("primary")==MiaiModel.tag and r.get("teacher_version")==SCORE_VERSION


def current_answers(c):
    """Read-only references for the current scoring rules, including frozen drills."""
    tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"jade_answers","session_teacher"} <= tables:
        return [],{}
    rows=[r for r in history_from(c) if current(r)]
    if not rows:
        return [],{}
    cards=dict(book()[0])
    for table,column in (("jade_packs","manifest"),("jade_extra","ref")):
        if table in tables:
            for (data,) in c.execute(f"SELECT {column} FROM {table} WHERE scope=?",(SCOPE,)):
                obj=json.loads(data)
                for ref in obj if table=="jade_packs" else [obj]:
                    cards[ref["index"]]=ref
    return rows,cards


def _due(latest):
    return [r for r in latest.values() if outstanding(r)]


def _library():
    # Identify matches by content, not by an ordinal in a potentially newer catalog.
    cards, _, _ = book()
    entries = replay_intake._matches(replay_intake._catalog())
    by_id = {e["id"]: e for e in entries.values()}
    ledgers = analysis_cache.get_many(by_id.values())
    pinned = {l["digest"]: (by_id[k], l) for k, l in ledgers.items()}
    return {i: pinned[ref["digest"]] for i, ref in cards.items()
            if ref["digest"] in pinned and
            pinned[ref["digest"]][1]["pov_seat"] == ref["seat"] ==
            pinned[ref["digest"]][0]["pov_seat"]}


def catalog(library, rows, schedule=None):
    cards, plan, extra = book()
    if schedule:
        cards, plan = schedule.cards, schedule.plan
    latest, first, by_step, repeats = {}, {}, {}, []
    for r in rows:
        item = r["item"]
        if item not in cards:
            continue
        latest[item] = r
        if item in first:
            repeats.append(r)
        else:
            first[item] = r
        if r["step"] in plan:
            by_step.setdefault(r["step"], []).append(r)
    steps = []
    for n, ids in plan.items():
        batch = by_step.get(n, [])
        complete = len(batch) >= len(ids)
        steps.append(dict(step=n, count=len(ids),
                          original=batch[0].get("primary","历史") if batch else None,
                          latest=batch[-1].get("primary","历史") if batch else None, ready=all(i in library for i in ids), done=complete,
                          first=_summary(batch[:len(ids)]), last=_summary(batch[-len(ids):])))
    days = [dict(title=title, guide=guide, day=j+1, steps=steps[2*j:2*j+2])
            for j, (title, guide) in enumerate(DAYS)]
    topics = []
    for code, (key, name, text) in TOPICS.items():
        pool = [i for i in extra[code] if i in library]
        stats = [r for i, r in first.items() if cards[i]["topic"] == key]
        topics.append(dict(code=code, title=name, guide=text, first=_summary(stats),
                           pool=len(pool), left=sum(i not in first for i in pool)))
    due = _due(latest)
    valid = [r for r in due if r["item"] in library]
    result = dict(days=days, topics=topics, ready=len(library), total=len(cards),
                completed=sum(s["count"] for s in steps if s["done"]),
                days_done=sum(all(s["done"] for s in d["steps"]) for d in days),
                next=next((s["step"] for s in steps if not s["done"]), None),
                first=_summary(list(first.values())), repeat=_summary(repeats),
                by_teacher=dict(miai=sum(current(r) for r in rows),
                                history=sum(not current(r) for r in rows)),
                exam=_summary([r for r in first.values() if r["step"]>=25]),
                review=len(valid), unavailable=len(due)-len(valid),
                due=sum(r["day"] < date.today().isoformat() for r in valid))
    steps={}
    for row in rows:
        if not current(row):
            continue
        for msg in row.get("reasoning",{}).get("rows",[]):
            if type(msg.get("passed")) is bool:
                line=steps.setdefault(msg["title"],dict(ok=0,n=0))
                line["n"]+=1
                line["ok"]+=int(msg["passed"])
    result["reasoning"]=steps
    result["steps_only"]=sum(r["grade"]=="ok" and not r["marked"] and step_miss(r) for r in valid)
    return schedule.describe(result) if schedule else result


def select(req, library, rows, schedule=None):
    _, plan, more = book()
    if schedule:
        plan = schedule.plan
    saved = []
    # Dict order follows the latest attempt, even after same-day retries.
    latest = {}
    for r in rows:
        latest.pop(r["item"], None)
        latest[r["item"]] = r
    if req.kind in ("plan", "read"):
        if req.step not in plan:
            raise ValueError("请选择有效的训练日。")
        ids = plan[req.step]
        if req.kind == "read":
            saved = [r for r in rows if r["step"] == req.step][-len(ids):]
            if [r["item"] for r in saved] != ids:
                raise ValueError("这组尚未交卷，暂时没有可回看的答案。")
        day = (req.step+1)//2
        title = f"第 {day} 天 · 第 {2-req.step%2} 组"
        guide = DAYS[day-1][1]
        if schedule and day<=12:
            d = catalog(library,rows,schedule)["days"][day-1]
            s = d["steps"][(req.step-1)%2]
            title += " · "+s["label"]
            guide = s["guide"]
    elif req.kind == "focus" and schedule:
        ids,title,guide = schedule.practice(req.topic)
    elif req.kind == "extra":
        if req.topic not in more:
            raise ValueError("请选择加练专题。")
        available = [i for i in more[req.topic] if i in library]
        secrets.SystemRandom().shuffle(available)
        # A last small pack is kept independent of already-solved examples.
        ids = [i for i in available if i not in latest][:4] or available[:4]
        _, title, guide = TOPICS[req.topic]
    else:
        queue = [r for r in _due(latest) if r["item"] in library]
        queue.sort(key=lambda r:r["day"])
        ids = [r["item"] for r in queue[:4]]
        title, guide = "错题与犹豫题", "重新独立判断。交卷后查看上一次的选择和理由。"
    if not ids or any(i not in library for i in ids):
        raise ValueError("当前没有可练的题，或指定牌谱未就绪。请刷新计划或在玉南目录核对原谱。")
    return ids, saved, title, guide


def _signature(o):
    return o.get("pai", "") + ("!" if o["mjai_type"] == "reach" else "")


def build(bank, ids, library, rows, *, position, actual, saved=None, cards=None):
    if cards is None:
        cards, _, _ = book()
    puzzles = []
    for j, i in enumerate(ids):
        ref = cards[i]
        entry, ledger = library[i]
        raw = analysis_cache.source_bytes(entry)
        if (hashlib.sha256(raw).hexdigest() != ref["digest"] or ledger["digest"] != ref["digest"]
                or ledger["pov_seat"] != ref["seat"] or entry["pov_seat"] != ref["seat"]):
            raise ValueError("原谱或视角已变化，停止使用该手的讲解。")
        game = review_paipu.load_paipu_bytes(raw)
        if game.get("game_mode") != "4p-red-half" or game.get("ruleset") != "mjsoul":
            raise ValueError("原局不符合玉南四麻的规则。")
        hand, event, seat = ref["hand"], ref["event"], ref["seat"]
        rd = ledger["rounds"][hand-1]
        seq = [d for d in ledger["decisions"] if d["round_idx"] == hand and d["ev_idx"] <= event
               and ref["topic"] in growth_report._tags(d, rd, seat, 12)]
        if not seq or seq[-1]["ev_idx"] != event or seq[-1]["turn"] != ref["turn"]:
            raise ValueError("无法核对训练巡目或课题，请重新分析原谱。")
        row = seq[-1]
        if not row.get("options") and row.get("primary"):
            full=analysis_cache.get(entry,raw)
            row=next((d for d in (full or {}).get("decisions",[]) if
                d["round_idx"]==hand and d["ev_idx"]==event),row)
        pz = position(bank, game, seat, row)
        index = actual(pz, row)
        why = move_diagnosis.diagnose(pz, index)
        best = pz["all_legal"][0]
        played = next(o for o in pz["all_legal"] if o["action_idx"] == index)
        if (not why or abs(why["gap"]-row["q_loss"]) > .001 or
                best["label"]!=row["best_label"] or best["action_idx"]!=why["best_idx"]):
            raise ValueError("本题与原巡选择不符，请重新核对原谱。")
        if not ref.get("dynamic") and [_signature(played),_signature(best)]!=ref["signature"]:
            ref={k:v for k,v in ref.items() if k not in ("case","title","note","tip")}
        events = game["rounds"][hand-1]["events"][:event]
        trace = [dict(seat=(e["actor"]-seat)%4, pai=e["pai"], reach=events[n-1]["type"]=="reach",
                      draw=bool(e.get("tsumogiri"))) for n, e in enumerate(events) if e["type"]=="dahai"]
        prior = [r for r in rows if r["item"]==i]
        if saved:
            prior = prior[:prior.index(saved[j])]
        pz["_jade"] = dict(ref=ref, row=row, seq=seq, trace=trace, entry_id=entry["id"],
                           last=prior[-1] if prior else None, stamp=ledger["digest"],
                           delta=rd["deltas"][seat], won=rd["won"], dealt=rd["dealt_in"])
        puzzles.append(pz)
    return puzzles
