"""Daily practice from existing verified records. One identity per archived POV decision."""
from datetime import date, timedelta
import sqlite3
from contextlib import closing
import analysis_cache
import jade_course as jade
import hashlib

from mahjong_engine import MiaiModel, Q_BAD_MIN
from move_scoring import SCORE_VERSION
from replay_settlement import LEDGER_VERSION
from review_topics import TOPICS
import paipu_store
import study_progress as progress
import study_catalog
from jade_course import outstanding, step_miss
from sync_catalog import OWNER


def event_key(entry, ref):
    if not entry or ref.get("seat")!=entry.get("pov_seat"):
        return None
    return next((key for key,b in items(entry)
                 if b["round_idx"]==ref["hand"] and b["ev_idx"]==ref["event"]), None)


def join_history(rows, cards, library):
    """Read old answers without moving them. Ignore historical model grades.
    First matching answer on a due day wins, including across the two ledgers.
    """
    saved = progress.read_all()
    recent = {}
    for r in rows:
        if r.get("primary") != MiaiModel.tag or r.get("teacher_version")!=SCORE_VERSION:
            continue
        i = r["item"]
        if i not in cards or i not in library:
            continue
        entry, ledger = library[i]
        ref = cards[i]
        if ledger.get("digest") != ref["digest"]:
            continue
        key = event_key(entry,ref)
        if key:
            recent[key]=r
    for key,r in recent.items():
        record=saved.get(key)
        if record and record["last"]>r["day"] and record["verdict"]=="ok" and not step_miss(r):
            r["verified_later"]=True
    return recent


def credit(questions, results):
    """Called only after the immutable answer set commits. No credit for arbitrary wall positions."""
    for question, result in zip(questions, results, strict=True):
        if result.get("primary")!=MiaiModel.tag or result.get("teacher_version")!=SCORE_VERSION:
            continue
        meta=question.get("_jade",{})
        if not meta.get("entry_id") or not meta.get("stamp"):
            continue
        try:
            with paipu_store.locked_entry_bytes(meta["entry_id"]) as (entry,raw):
                if hashlib.sha256(raw).hexdigest()!=meta["stamp"]:
                    continue
                key=event_key(entry,meta["ref"])
                if not key:
                    continue
                verdict="assisted" if result.get("marked") or (result["grade"]=="ok" and step_miss(result)) else result["grade"]
                record, changed=progress.record(key,verdict)
                result["review_due"]=record["due"]
                result["review_saved"]=changed
        except progress.StaleQuestion:
            result["review_early"]=True
        except (KeyError,ValueError,OSError):
            result["review_error"]=True


def _legacy(row):
    # Old drills have no record of which prompts were shown. Acknowledge the
    # attempt conservatively; never infer an independent streak retroactively.
    day=date.fromisoformat(row["day"])
    return dict(last=row["day"],due=(day+timedelta(days=1)).isoformat(),
                verdict="assisted",assisted=1,good=0,attempts=0,misses=0,streak=0)


def prior(entries, saved):
    """Read-only projection for the first launch. The first real review supersedes it."""
    path=paipu_store.REPLAYS_DIR/"training.sqlite3"
    if not path.is_file():
        return saved
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=.3)) as c:
            c.execute("BEGIN")
            rows,cards=jade.current_answers(c)
            if not rows:
                return saved
        tags={}
        for r in rows:
            if ref:=cards.get(r["item"]):
                tags[ref["digest"],ref["seat"],ref["hand"],ref["event"]]=r
        positions={k[1:] for k in tags}
        for entry in entries:
            if entry.get("source")!="majsoul":
                continue
            digest=None
            for key,bad in items(entry):
                pos=(entry["pov_seat"],bad["round_idx"],bad["ev_idx"])
                if key in saved or pos not in positions:
                    continue
                if digest is None:
                    try:
                        digest=hashlib.sha256(analysis_cache.source_bytes(entry)).hexdigest()
                    except (KeyError,OSError,ValueError):
                        break
                if r:=tags.get((digest,*pos)):
                    saved[key]=_legacy(r)
    except (KeyError,TypeError,ValueError,sqlite3.Error,OSError):
        pass  # A missing course cannot disable the standalone replay book.
    return saved


def daily(schedule):
    """Queue only the owner's verified, recent games and local archived play.
    Older due items remain available even when a new game pushes them out.
    """
    entries=paipu_store.list_entries("majsoul")
    catalog=study_catalog.current(entries)
    profile=paipu_store.account_key(OWNER)
    selected=next((c for c in catalog["study_catalogs"] if c["account_key"]==profile and
                   c["room_id"]==12 and c.get("rolling")),None)
    slots=selected["records"][:200] if selected else []
    window={s["uuid"]:s for s in slots}
    today=date.today().isoformat()
    saved=progress.read_all()
    links=join_history(schedule.rows,schedule.cards,schedule.library)
    result=dict(day=today,latest=slots[0]["start_time"] if slots else None)
    for group in ("archive","dojo"):
        available=[]
        counts=dict(due=0,new=0,done=0,linked=0,consolidate=0,verify=0)
        for e in entries:
            local=e.get("source")=="dojo"
            if local!=(group=="dojo"):
                continue
            if not local and (e.get("account_key")!=profile or e.get("room_id")!=12 or e.get("seat_detected") is not True):
                continue
            slot=window.get(e.get("ms_uuid"))
            if slot and (slot["seat"]!=e["pov_seat"] or slot["start_time"]!=e["start_time"]):
                continue
            for key,b in items(e):
                row=saved.get(key)
                if not row and key in links:
                    row=_legacy(links[key])
                if row and row["last"]==today:
                    counts["done"]+=1
                if key in links and outstanding(links[key]):
                    counts["linked"]+=1
                    continue
                if row:
                    counts["verify" if row["streak"]>=2 else "consolidate"]+=1
                    if row["due"]>today:
                        continue
                elif not local and not slot:
                    continue
                counts["due" if row else "new"]+=1
                item=dict(key=key,entry_id=e["id"],label=b["label"],turn=b["turn"],round=b["round_idx"],
                          topic=b["topic"],late=bool(b.get("avoid_four")),gap=b["q_loss"])
                rank=(row["due"] if row else "9999",-(e.get("start_time") or e.get("created_at") or 0),-b["q_loss"],key)
                available.append((rank,item))
        used=set()
        deck=[]
        for _,item in sorted(available,key=lambda x:x[0]):
            hand=(item["entry_id"],item["round"])
            if hand in used:
                continue
            used.add(hand)
            deck.append(item)
            if len(deck)==4:
                break
        result[group]=dict(counts,items=deck)
    return result


def items(entry):
    """Only the saved perspective contributes, never a seat clicked in the UI."""
    if (entry.get("category") != "majsoul" or entry.get("source") not in ("majsoul", "dojo")
            or entry.get("ruleset") != "mjsoul" or entry.get("score_version") != SCORE_VERSION
            or entry.get("ledger_version") != LEDGER_VERSION or entry.get("model_tag") != MiaiModel.tag):
        return
    pov = entry.get("pov_seat")
    if type(pov) is not int or not isinstance(entry.get("seats"), list):
        return
    seat = next((s for s in entry["seats"] if isinstance(s, dict) and s.get("seat") == pov), None)
    if not seat or not isinstance(seat.get("by_topic"), dict) or not isinstance(seat.get("bads"), list):
        return
    for bad in seat["bads"]:
        if (not isinstance(bad, dict) or bad.get("pending_teacher") or not isinstance(bad.get("topic"), str) or bad["topic"] not in TOPICS
                or type(bad.get("q_loss")) not in (int, float) or not Q_BAD_MIN <= bad["q_loss"] < float("inf")
                or any(not isinstance(bad.get(k), str) or not bad[k] for k in ("actual", "best"))):
            continue
        if entry.get("source")=="dojo" and (type(bad.get("step")) is not int or bad["step"]<0):
            continue
        try:
            key = progress.key_for(entry, pov, bad)
        except (TypeError, ValueError):
            continue
        yield key, bad
