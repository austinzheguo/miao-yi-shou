"""Follow the next Jade South games after a submitted training set."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime

import account_sync
import analysis_cache
import august_course
import coach_records as records
import growth_report as growth
import jade_course as jade
import miai_review
from mahjong_engine import MiaiModel
from sync_catalog import Invalid


def sessions(cards, lessons):
    """A dated legacy record is never assigned a guessed time of day."""
    with records.db() as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        times = dict(c.execute("SELECT session,submitted FROM practice_clock")) if "practice_clock" in tables else {}
        rows = jade.history_from(c) if "jade_answers" in tables else []
        older = c.execute("""SELECT session,day,mode,focus,level,grade FROM attempts
            WHERE scope=? AND version=? AND mode IN ('august','august_fresh','august_check')""",
            (august_course.SCOPE, records._VERSION)).fetchall()
    units = {card["board_hash"]:u["id"] for u in json.loads(august_course.COURSE.read_text(encoding="utf-8-sig"))
             for card in u["cards"]}
    groups = {}

    def add(session, day, topic, grade):
        if topic not in lessons:
            return
        when = times.get(session)
        key = (topic,day,when)
        group = groups.setdefault(key,dict(topic=topic,day=day,when=when,n=0,good=0))
        group["n"] += 1
        group["good"] += int(grade=="ok")
    for r in rows:
        add(r["session"],r["day"],cards.get(r["item"],{}).get("topic"),r["grade"])
    for sid,day,mode,focus,level,grade in older:
        add(sid,day,units.get(level,focus) if mode=="august" else focus,grade)
    return sorted(groups.values(),key=lambda g:(g["day"], g["when"] or 0),reverse=True)


def windows(catalog, anchor, size):
    before, after = [], []
    for g in catalog:
        start = g["start_time"]
        when = anchor["when"]
        a,b = (start,when) if when else (datetime.fromtimestamp(start).date().isoformat(),anchor["day"])
        if a < b:
            before.append(g)
        elif a > b:
            after.append(g)
    # Keep missing games in place. A later available replay cannot take their slot.
    return before[:size], list(reversed(after))[:size]


def section(games, summaries, key):
    result = dict(games=len(games), ready=0, n=0, bad=0, examples=[])
    for game in games:
        summary = summaries.get(game["uuid"])
        if not summary:
            continue
        result["ready"] += 1
        counts = summary["counts"].get(key,{})
        result["n"] += counts.get("n",0)
        result["bad"] += counts.get("bad",0)
        for x in summary.get("examples",{}).get(key,{}).values():
            if x.get("event") and len(result["examples"]) < 3:
                result["examples"].append(dict(ref=game["uuid"][-12:], hand=x["hand"],
                    event=x["event"],label=x["label"],turn=x["turn"]))
    return result


def compare(anchor, catalog, summaries, size):
    before,after = [section(g,summaries,anchor["topic"]) for g in windows(catalog,anchor,size)]
    enough = all(r["ready"]==size and r["n"]>=20 for r in (before,after))
    diff = None
    if before["n"] and after["n"]:
        diff = 100*(after["bad"]/after["n"] - before["bad"]/before["n"])
    # A modest priority nudge, never a grade change. This is descriptive,
    # not a causal estimate or a significance test on correlated decisions.
    review = bool(enough and anchor["n"]>=3 and anchor["good"]>=anchor["n"]*.75
                  and diff >= 0 and after["bad"]/after["n"] >= .10)
    return dict(before=before,after=after,delta=diff,ready=enough,review=review)


def reinforce(stats, slots, cards):
    """Use only already computed summaries. Never issue new questions here."""
    try:
        anchors = sessions(cards, stats)
        if not anchors:
            return
        catalog,_ = account_sync.catalog(12)
        ready = {s.entry["ms_uuid"]:s.summary for s in slots
                 if s.entry and s.summary and s.summary.get("primary")==MiaiModel.tag}
        seen=set()
        for a in anchors:
            k=a["topic"]
            if k in seen:
                continue
            status=compare(a,catalog,ready,20)
            if not status["ready"]:
                continue
            seen.add(k)
            if status["review"]:
                stats[k]["weight"] *= 1.15
                stats[k]["followup"] = True
    except (Invalid, ValueError, KeyError, OSError):
        # An unavailable sync catalog must not prevent a pinned set opening.
        return


def report():
    import adaptive_plan as plan
    pins, _, _ = plan._state()
    cards=dict(jade.book()[0])
    for group in pins.values():
        cards.update((r["index"],r) for r in group)
    anchors=sessions(cards,plan.LESSONS)
    catalog,_=account_sync.catalog(12)
    needed={g["uuid"]:g for a in anchors for window in windows(catalog,a,50) for g in window}
    entries=account_sync.find_matches(12,list(needed.values())) if needed else {}
    ledgers=analysis_cache.get_many(list(entries.values()))
    summaries={}
    for uid,entry in entries.items():
        data=ledgers.get(entry["id"])
        if not data or data.get("primary") != MiaiModel.tag:
            continue
        try:
            rec=needed[uid]
            miai_review.identity_for_digest(entry,data["digest"],rec)
            if data["pov_seat"]!=rec["seat"]:
                continue
            rounds={r["round_idx"]:r for r in data["rounds"]}
            summary={"counts":defaultdict(lambda:dict(n=0,bad=0)), "examples":defaultdict(dict)}
            for d in data["decisions"]:
                if d.get("pending_teacher") or d.get("primary")!=MiaiModel.tag:
                    continue
                h=d["round_idx"]
                for tag in growth._tags(d,rounds[h],rec["seat"],12):
                    if tag not in plan.LESSONS:
                        continue
                    c=summary["counts"][tag]
                    c["n"]+=1
                    c["bad"]+=int(d["is_bad"])
                    if d["is_bad"]:
                        summary["examples"][tag].setdefault(h,dict(hand=h,event=d["ev_idx"],
                            label=rounds[h]["label"],turn=d["turn"]))
            summaries[uid]=summary
        except (KeyError, TypeError, ValueError, Invalid):
            continue
    for anchor in anchors:
        anchor["periods"] = {str(n):compare(anchor,catalog,summaries,n) for n in (20,50)}
    return dict(topics={k:t[0] for k,t in plan.LESSONS.items()}, anchors=anchors, total=len(catalog))
