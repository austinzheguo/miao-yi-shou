"""Read-only longitudinal comparison of verified Mahjong Soul games and local training.

A catalog window is cut *before* matching archives. Every cut, including the
date of the first exercise, is made on that same population. Missing games never
become zero-error games. No inference or third-party requests occur here.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
import json
import math
import re
import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import august_course
from board_utils import seats_by_rank
import coach_records
import paipu_store
from mahjong_engine import MiaiModel, Q_BAD_MIN
from move_scoring import SCORE_VERSION, verified_decisions
from replay_settlement import LEDGER_VERSION
import study_catalog

router = APIRouter(prefix="/api/growth")
from player_profile import OWNER
_AUGUST = paipu_store.account_key(OWNER) or "unconfigured"
_ROOMS = {2: "铜东", 3: "铜南", 5: "银东", 6: "银南", 8: "金东",
          9: "金南", 11: "玉东", 12: "玉南", 15: "王座东", 16: "王座南"}
_SCENES = ("all", "riichi", "pressure", "open", "threat", "guard", "call", "chase", "place", "discard")
_UNITS = ("open", "threat", "riichi", "call", "guard", "place")
_PRESSURE = ("threat", "open", "guard", "pressure")


class Request(BaseModel):
    scope_id: str | None = Field(default=None, max_length=96)
    window: Literal[30, 50, 100, 200, 0] = 200


@dataclass
class Slot:
    """A real match in one account and one room, even when we have no turns."""
    start: int
    seat: int
    entry: dict | None = None
    rank: int | None = None
    gap: int | None = None
    status: str = "missing"
    summary: dict | None = None


def _date(value):
    return type(value) is int and 1483228800 <= value < 4102444800


def _room_mode(room):
    return "4p-red-half" if _ROOMS[room].endswith("南") else "4p-red-east"


def _ordinal(value):
    return value if type(value) is int and 1 <= value <= 4 else None


def _scope_id(key, room, population):
    return f"{key}-{room}-{population}"


def _verified_scores(entry, ref):
    """Never attach the result of another table to this player's timeline."""
    scores = ref.get("scores")
    if scores is None:
        return True
    seats = entry.get("seats") or ()
    if len(seats) != 4:
        return False
    by_seat = {s.get("seat"): s.get("score") for s in seats if isinstance(s, dict)}
    return (set(by_seat) == set(range(4))
            and all(type(by_seat[i]) is int and by_seat[i] == scores[i] for i in range(4)))


def _matches_room(entry, room):
    if (entry.get("room_id") not in (None, room)
            or entry.get("game_mode") not in (None, _room_mode(room))):
        return False
    label = str(entry.get("room") or "").replace("銀", "银").replace("銅", "铜").replace("の間", "之间")
    named = re.search(r"(王座|玉|金|银|铜)之间|友人场|比赛场|活动场", label)
    if named and named.group(1) != _ROOMS[room][:-1]:
        return False
    if re.search(r"东风|東風", label) and _ROOMS[room].endswith("南"):
        return False
    return not (re.search(r"半庄|半荘", label) and _ROOMS[room].endswith("东"))


def _scopes(entries, catalogs):
    """Only confirmed seats may borrow the catalog's account and timestamp."""
    populations, matches, names, identities = {}, {}, {}, {}
    excluded = 0
    for cat in catalogs:
        room, key = cat["room_id"], cat["account_key"]
        if room not in _ROOMS or _room_mode(room) != cat["game_mode"]:
            continue
        population = dict(key=key, room=room, kind="catalog", date=cat["as_of"], slots={})
        for row in cat["records"]:
            if not _date(row["start_time"]):
                continue
            uid, pov = row["uuid"].lower(), row["seat"]
            # An ambiguous seat cannot supply an identity for a converted report.
            alias = (uid, pov)
            matches[alias] = None if alias in matches else (key, room, row)
            identities[(key, uid)] = pov
            gap = row.get("gap")
            population["slots"][uid] = Slot(row["start_time"], pov, rank=_ordinal(row.get("rank")),
                                            gap=gap if type(gap) is int and gap >= 0 else None)
        if population["slots"]:
            populations[_scope_id(key, room, "catalog")] = population

    # Stable preference for native files over converted copies. Only a single
    # confirmed POV of the same account contributes to a given UUID.
    def preference(e):
        imported = e.get("created_at")
        return bool(e.get("converted")), -imported if type(imported) is int else 0

    for e in sorted(entries, key=preference):
        if not paipu_store.real_match(e):
            continue
        uid, pov = e.get("ms_uuid"), e.get("pov_seat")
        if (not isinstance(uid, str) or not uid.strip() or uid.startswith("review-")
                or type(pov) is not int or pov not in range(4) or e.get("seat_detected") is not True):
            excluded += 1
            continue
        uid = uid.strip().lower()
        key, room, start = e.get("account_key") or "", e.get("room_id"), e.get("start_time")
        known = isinstance(key, str) and bool(re.fullmatch("[a-f0-9]{24}", key))
        matched = matches.get((uid, pov))
        joined = False
        if known and identities.get((key, uid), pov) != pov:
            excluded += 1
            continue
        if matched:
            mk, mr, ref = matched
            joined = bool((key == mk if known else not key and e.get("converted") and e.get("seat_detected") is True)
                          and start in (None, ref["start_time"]) and _matches_room(e, mr)
                          and _verified_scores(e, ref))
            if not joined:
                item = populations[_scope_id(mk, mr, "catalog")]["slots"][uid]
                if item.entry is None:
                    item.status = "invalid"
                excluded += 1
                continue
            key, room, start = mk, mr, ref["start_time"]
        if (not (known or joined) or not _date(start) or type(room) is not int
                or room not in _ROOMS or not _matches_room(e, room)):
            excluded += 1
            continue
        seat = next((s for s in e.get("seats") or () if isinstance(s, dict) and s.get("seat") == pov), {})
        name = str(seat.get("name") or e.get("pov_name") or "").strip()
        if name and (key not in names or names[key][0] < start):
            names[key] = start, name
        table = populations.setdefault(_scope_id(key, room, "local"), dict(
            key=key, room=room, kind="local", date=None, slots={}))
        slots = table["slots"]
        rank = _ordinal(seat.get("rank", e.get("rank")))
        if uid not in slots:
            slots[uid] = Slot(start, pov, e, rank)
        if joined:
            item = populations[_scope_id(key, room, "catalog")]["slots"][uid]
            if item.entry is None:
                item.entry = e
                item.rank = item.rank or rank

    for sid, p in populations.items():
        p["id"] = sid
        p["name"] = names.get(p["key"], (None, "本机玩家" if p["key"] == _AUGUST else "账号"))[1]
        p["games"] = [s for _, s in sorted(p.pop("slots").items(), key=lambda pair: (-pair[1].start, pair[0]))]
    return sorted(populations.values(), key=lambda p: (
        p["key"] != _AUGUST, p["room"] != 12, p["kind"] != "catalog", -len(p["games"]), p["id"])), excluded


def _tags(row, rd, pov, room):
    """Classification uses only state captured immediately before the decision."""
    yield "all"
    topic = row["topic"]
    opened, reaches = row["melds"], row["riichi"]
    if topic in ("riichi", "pressure", "discard"):
        yield topic
    if topic == "call" and not opened[pov]:
        yield "call"
    if topic == "pressure":
        if opened[pov]:
            yield "open"
        if any(on for s, on in enumerate(reaches) if s != pov):
            if not opened[pov]:
                yield "guard"
        elif any(n >= 2 for s, n in enumerate(opened) if s != pov):
            yield "threat"
    if (_room_mode(room) == "4p-red-half" and rd["chang"] == 1 and rd["ju"] in (1, 2, 3)
            and topic in ("discard", "pressure", "call", "riichi")
            and pov in seats_by_rank(row["scores"])[2:]):
        # The existing course covers South 3/4. Keep the earlier South 2/3
        # window separate. South 3 belongs to both, never twice to 'all'.
        if rd["ju"] in (1, 2):
            yield "chase"
        if rd["ju"] in (2, 3):
            yield "place"


def _direction(idx, topic):
    if topic == "riichi":
        return idx == 37 or 100 <= idx <= 136
    return idx != 45


def _discard(idx):
    """Preserve red-five identity. Never infer a tile from a generic declaration."""
    if 0 <= idx <= 36:
        return idx
    if 100 <= idx <= 136:
        return idx - 100
    return None


def _choice(d, tag, pov):
    """Return sample fields once, then count them in each applicable population."""
    bad = int(d["is_bad"])
    fields = dict(n=1, bad=bad)
    direction = "choice"
    if tag in ("riichi", "call"):
        actual, best = d["actual_idx"], d["best_idx"]
        taken, advised = _direction(actual, tag), _direction(best, tag)
        fields["taken"] = int(taken)
        if bad:
            direction = "variant" if taken == advised else "extra" if taken else "missed"
            fields[direction] = 1
            if direction == "variant":
                fields["variant_taken" if taken else "variant_skipped"] = 1
            if tag == "riichi":
                a, b = _discard(actual), _discard(best)
                cut = "unknown_cut" if a is None or b is None else "same_cut" if a == b else "diff_cut"
                fields[direction+"_"+cut] = 1
                if taken != advised:
                    fields[cut] = 1
    elif tag in ("chase", "place"):
        third, fourth = seats_by_rank(d["scores"])[2:]
        if pov == fourth:
            fields.update(fourth=1, fourth_bad=bad)
            if d["scores"][third] - d["scores"][fourth] >= 8000:
                fields.update(far=1, far_bad=bad)
    elif tag in _PRESSURE:
        if tag == "threat" and d["melds"][pov]:
            fields.update(own_open=1, own_open_bad=bad)
        elif tag == "open" and any(on for s, on in enumerate(d["riichi"]) if s != pov):
            fields.update(vs_riichi=1, vs_riichi_bad=bad)
        # The ledger records shape *before* choosing a discard. Do not infer
        # tenpai after a discard, a yaku, or an available winning tile.
        shanten = d.get("shanten")
        if type(shanten) is int and shanten >= 0:
            shape = "tenpai" if shanten == 0 else "one_away" if shanten == 1 else "two_plus"
            fields[shape] = 1
            fields[shape+"_bad"] = bad
    return fields, direction


def _summary(slot, cache, room, projected=None):
    pov = slot.seat
    rows, hands = cache["decisions"], cache["rounds"]
    if cache["pov_seat"] != pov or not hands or not isinstance(rows, list):
        raise ValueError("wrong seat or incomplete analysis")
    seat = next((s for s in slot.entry.get("seats", ()) if s.get("seat") == pov), {})
    rows = verified_decisions(rows)
    if seat.get("decisions") != len(rows) or seat.get("bad_count") != sum(d["is_bad"] for d in rows):
        raise ValueError("archive changed after scoring")
    if projected and projected.get("primary"):
        rows=[r for r in projected["decisions"] if r.get("primary") and not r.get("pending_teacher")]
    by_hand = {r["round_idx"]: r for r in hands}
    if len(by_hand) != len(hands):
        raise ValueError("duplicate hand")
    outcomes = Counter(hands=len(hands))
    for rd in hands:
        outcomes.update(won=int(rd["won"]), loss=int(rd["dealt_in"]), opened=int(rd["opened"]),
                        to_open=int(rd["to_open"] and rd["dealt_in"]),
                        loss_open=int(rd["dealt_in"] and rd["opened"]),
                        overlap=int(rd["dealt_in"] and rd["opened"] and rd["to_open"]))
    counts, first, first_bad = (defaultdict(Counter) for _ in range(3))
    seen = defaultdict(Counter)
    examples, first_examples = defaultdict(dict), defaultdict(dict)
    events = {}
    for d in rows:
        h, turn, bad = d["round_idx"], d["turn"], d["is_bad"]
        # A discard and a reaction can have the same turn number. The ledger
        # orders them by event, which must be strictly increasing per hand.
        event = d.get("ev_idx")
        if event is not None:
            if type(event) is not int or event <= events.get(h, -1):
                raise ValueError("invalid event sequence")
            events[h] = event
        if (len(d["melds"]) != 4 or len(d["riichi"]) != 4 or len(d["scores"]) != 4
                or not math.isfinite(d["q_loss"]) or d["q_loss"] < 0 or (d["q_loss"] >= Q_BAD_MIN) != bad):
            raise ValueError("inconsistent grading")
        for tag in _tags(d, by_hand[h], pov, room):
            fields, direction = _choice(d, tag, pov)
            counts[tag].update(fields)
            initial = h not in seen[tag]
            if initial:
                first[tag].update(fields)
            # This sample is conditional on a disagreement *somewhere* in
            # this hand. It is never the denominator of the initial rate.
            new_bad = bad and not seen[tag][h]
            if new_bad:
                first_bad[tag].update(fields)
            seen[tag][h] += int(bad)
            if new_bad and (direction not in examples[tag] or initial and direction not in first_examples[tag]):
                sample = dict(entry_id=slot.entry["id"], seat=pov,
                    start=slot.start, hand=h, label=by_hand[h]["label"], turn=turn)
                if event is not None:
                    sample.update(event=event, stamp=cache.get("digest"))
                examples[tag].setdefault(direction, sample)
                if initial:
                    first_examples[tag].setdefault(direction, sample)
    for tag, c in counts.items():
        c.update(games=1, bad_games=int(c["bad"] > 0), hands=len(seen[tag]),
                 bad_hands=sum(x > 0 for x in seen[tag].values()),
                 repeated_hands=sum(x > 1 for x in seen[tag].values()), worst=max(seen[tag].values()))
        first[tag]["bad_games"] = int(first[tag]["bad"] > 0)
    return dict(primary=(projected or {}).get("primary"), counts=counts, first=first, first_bad=first_bad, outcomes=outcomes,
                examples=examples, first_examples=first_examples)


def _fill(slots, room):
    import analysis_cache

    pending = []
    for slot in slots:
        e = slot.entry
        if not e:
            continue
        if (e.get("score_version") != SCORE_VERSION or e.get("model_tag") != MiaiModel.tag
                or e.get("ledger_version") != LEDGER_VERSION):
            slot.status = "outdated"
        else:
            pending.append(slot)
            slot.status = "pending"
    import training_model as teacher
    records=teacher.catalog() if room==12 else {}
    # Bound peak memory and discard individual decisions after aggregation.
    for offset in range(0, len(pending), 32):
        group = pending[offset:offset+32]
        results = analysis_cache.get_many([g.entry for g in group])
        for slot in group:
            data = results.get(slot.entry["id"])
            if data is None:
                continue
            try:
                slot.summary = _summary(slot, data, room, teacher.ledger(slot.entry,data,records))
            except (IndexError, KeyError, AttributeError, TypeError, ValueError, OverflowError):
                slot.status = "invalid"
            else:
                slot.status = "ready"


def _counts(games, tag):
    total = Counter(n=0, bad=0, games=0, bad_games=0, hands=0, bad_hands=0, worst=0, repeated_hands=0,
                    taken=0, missed=0, extra=0, variant=0, fourth=0, fourth_bad=0, far=0, far_bad=0)
    first = Counter(n=0, bad=0, bad_games=0)
    if tag in ("riichi", "call"):
        first.update(taken=0, missed=0, extra=0, variant=0, variant_taken=0, variant_skipped=0)
        if tag == "riichi":
            first.update(same_cut=0, diff_cut=0, unknown_cut=0)
    elif tag in ("chase", "place"):
        first.update(fourth=0, fourth_bad=0, far=0, far_bad=0)
    elif tag in _PRESSURE:
        first.update(tenpai=0, tenpai_bad=0, one_away=0, one_away_bad=0, two_plus=0, two_plus_bad=0)
        if tag == "threat":
            first.update(own_open=0, own_open_bad=0)
        elif tag == "open":
            first.update(vs_riichi=0, vs_riichi_bad=0)
    first_bad = first.copy()
    del first_bad["bad_games"]
    total.update(first)
    largest = 0
    for slot in games:
        if not slot.summary:
            continue
        row = slot.summary["counts"].get(tag)
        if row:
            total.update(row)
            first.update(slot.summary["first"][tag])
            first_bad.update(slot.summary["first_bad"].get(tag, {}))
            largest = max(largest, row["worst"])
    total["worst"] = largest
    if tag == "riichi":
        # Keep counters flat while adding games. Expose the two axes together
        # so opposite choices with different discards can be studied separately.
        for population in (total, first, first_bad):
            population["cut"] = {
                side: {k: population.pop(side+"_"+k, 0) for k in ("same_cut", "diff_cut", "unknown_cut")}
                for side in ("missed", "extra", "variant")
            }
    return dict(total, first=dict(first), first_bad=dict(first_bad))


def _period(games):
    ranks = Counter(g.rank for g in games if g.rank)
    status = Counter(g.status for g in games)
    outcomes = Counter(hands=0, won=0, loss=0, opened=0, to_open=0, loss_open=0, overlap=0)
    for slot in games:
        if slot.summary:
            outcomes.update(slot.summary["outcomes"])
    return dict(n=len(games), known=sum(ranks.values()), ranks=[ranks[i] for i in (1, 2, 3, 4)],
                fourth_gap=sum(g.rank == 4 and g.gap is not None for g in games),
                far=sum(g.rank == 4 and g.gap is not None and g.gap >= 8000 for g in games),
                oldest=games[-1].start if games else None, newest=games[0].start if games else None,
                ready=status["ready"], status=dict(status), outcomes=dict(outcomes),
                scenes={tag: _counts(games, tag) for tag in _SCENES})


def _training():
    """Read course history without creating a database or changing any dates."""
    path = paipu_store.REPLAYS_DIR / "training.sqlite3"
    if not path.is_file():
        return {}
    keys = {c["board_hash"]: u["id"] for u in json.loads(
        august_course.COURSE.read_text(encoding="utf-8-sig")) for c in u["cards"]}
    result = defaultdict(dict)
    seen = set()
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
        import jade_course as jade
        db.execute("BEGIN")
        answers,cards=jade.current_answers(db)
        teachers=db.execute("SELECT 1 FROM sqlite_master WHERE name='session_teacher'").fetchone()
        if teachers:
            rows=db.execute("""SELECT mode,focus,level,day,grade FROM attempts a
                JOIN session_teacher t USING(session,pos)
                WHERE a.scope=? AND a.version=? AND a.mode IN ('august','august_fresh','august_check')
                  AND t.model=? AND t.rubric=? ORDER BY a.rowid""",
                (august_course.SCOPE,coach_records._VERSION,MiaiModel.tag,SCORE_VERSION))
        else:
            rows = db.execute("""
            SELECT mode,focus,level,day,grade FROM attempts
            WHERE scope=? AND version=? AND mode IN ('august','august_fresh','august_check')
            ORDER BY rowid
        """, (august_course.SCOPE, coach_records._VERSION))
        for mode, focus, key, day, grade in rows:
            tag = keys.get(key) if mode == "august" else focus
            if tag not in _UNITS:
                continue
            day = date.fromisoformat(day).isoformat()
            if mode == "august":
                phase = "repeat" if key in seen else "first"
                seen.add(key)
            else:
                phase = "fresh" if mode == "august_fresh" else "check"
            unit = result[tag]
            unit["start"] = min(unit.get("start", day), day)
            row = unit.setdefault(phase, dict(good=0, n=0, bad=0))
            row["n"] += 1
            row["good"] += int(grade == "ok")
            row["bad"] += int(grade == "bad")
        for r in answers:
            key=r["item"]
            tag=cards.get(key,{}).get("topic")
            if tag not in _UNITS:
                continue
            unit=result[tag]
            unit["start"]=min(unit.get("start",r["day"]),r["day"])
            # The last two days are unseen exams. Do not count them as a separate delayed test.
            phase="repeat" if key in seen else "fresh" if r["step"]>=25 else "first"
            seen.add(key)
            row=unit.setdefault(phase,dict(good=0,n=0,bad=0))
            row["n"]+=1
            row["good"]+=int(r["grade"]=="ok")
            row["bad"]+=int(r["grade"]=="bad")
    return dict(result)


def _track(games, training):
    """Use the nearest 30 games on each side, no same-day or date imputation."""
    for tag, row in training.items():
        times = [(datetime.fromtimestamp(s.start).date().isoformat(), s) for s in games]
        before = [s for day, s in times if day < row["start"]][:30]
        after = [s for day, s in times if day > row["start"]][-30:]
        for phase, group in (("before", before), ("after", after)):
            row[phase] = dict(coverage=len(group), ready=sum(s.status=="ready" for s in group),
                              **_counts(group, tag))


def _examples(slots, field="examples"):
    result = {}
    for tag in _SCENES:
        choices = [game.summary[field][tag] for game in slots
                   if game.summary and tag in game.summary[field]]
        selected = {}
        # Compare taking and passing when both errors exist. Give the rarer
        # direction priority to avoid using its only match for the other one.
        if tag in ("call", "riichi"):
            for direction in sorted(("missed", "extra"), key=lambda k: sum(k in c for c in choices)):
                for i, rows in enumerate(choices):
                    if i not in selected and direction in rows:
                        selected[i] = rows[direction]
                        break
        for i, rows in enumerate(choices):
            if len(selected) == 3:
                break
            selected.setdefault(i, next(iter(rows.values())))
        # Strip the direction itself to avoid revealing the answer before play.
        result[tag] = [selected[i] for i in sorted(selected)]
    return result


def _build(req, entries, catalog):
    groups, excluded = _scopes(entries, catalog.get("study_catalogs", []))
    if any(c.get("rolling") for c in catalog.get("study_catalogs", [])):
        for g in groups:
            if g["key"] == _AUGUST and g["room"] == 12 and g["kind"] == "catalog":
                g["kind"] = "rolling"
        past, _ = _scopes(entries, study_catalog.load()["study_catalogs"])
        for g in past:
            if g["kind"] == "catalog" and g["key"] == _AUGUST and g["room"] == 12:
                groups.append(dict(g, id=_scope_id(_AUGUST, 12, "archive")))
    choices = [dict(id=g["id"], name=g["name"], suffix=g["key"][-6:], room=_ROOMS[g["room"]],
                    kind=g["kind"], date=g["date"], games=len(g["games"])) for g in groups]
    result = dict(scopes=choices, skipped=excluded, warning=catalog.get("study_catalog_error"))
    if not groups:
        return result
    selected = groups[0] if not req.scope_id else next((g for g in groups if g["id"] == req.scope_id), None)
    if not selected:
        raise HTTPException(409, "所选账号或房间已变化，请重新读取报告。")
    slots = selected["games"][:req.window or None]
    _fill(slots, selected["room"])
    if any(s.summary and s.summary.get("primary") for s in slots):
        for s in slots:
            if s.summary and not s.summary.get("primary"):
                s.status="pending"
                s.summary=None
    course = selected["room"] == 12 and selected["key"] == _AUGUST
    training = {}
    if course:
        try:
            training = _training()
            _track(slots, training)
        except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, RecursionError, OverflowError):
            training = {}
            result["training_error"] = "暂时无法核对本机专项训练记录，实战统计仍可查看。"
    # Groups are disjoint and chronological. Empty periods remain visible.
    size = math.ceil(len(slots)/5)
    chunks = [slots[i:i+size] for i in range(0, len(slots), size)][::-1]
    split = len(slots)//2
    primary=sum(bool(s.summary and s.summary.get("primary")) for s in slots)
    result.update(primary_games=primary,scope=selected["id"], window=req.window, course=course, training=training,
                  bad_threshold=Q_BAD_MIN, model="Miai C 2612" if primary else MiaiModel.tag,
                  total=_period(slots), earlier=_period(slots[split:] if split else []),
                  latest=_period(slots[:split] if split else slots),
                  periods=[_period(chunk) for chunk in chunks], examples=_examples(slots),
                  first_examples=_examples(slots, "first_examples"))
    return result


def personal_data(entries, catalog):
    """Apply identity and source checks before creating any personal windows."""
    own = [c for c in catalog.get("study_catalogs", []) if c.get("account_key") == _AUGUST]
    eligible = [e for e in entries if paipu_store.personal_candidate(e, _AUGUST)]
    groups, _ = _scopes(eligible, own)
    # Converted reports cannot assert an identity or time by themselves.
    accepted = {s.entry["id"] for g in groups if g["key"] == _AUGUST
                for s in g["games"] if s.entry and (g["kind"] == "catalog" or not s.entry.get("converted"))}
    return [e for e in eligible if e["id"] in accepted], dict(catalog, study_catalogs=own)


@router.post("/report")
def report(req: Request):
    try:
        entries = paipu_store.list_entries("majsoul")
        entries, catalog = personal_data(entries, study_catalog.current(entries))
        return _build(req, entries, catalog)
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise HTTPException(503, "本机牌谱索引或逐巡缓存暂时无法读取。请稍后刷新。") from exc
