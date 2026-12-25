"""Local-only completion queue for August's Jade South replay catalog."""
from __future__ import annotations

import csv
from datetime import datetime, timezone, timedelta
import gzip
import hashlib
import secrets
import io
import json
import logging
import threading
import zlib

from fastapi import APIRouter, HTTPException, Response

import analysis_cache
import growth_report
import majsoul_fetch
import mjai_report
import paipu_store
import review_paipu
import study_catalog
from mahjong_engine import MiaiModel, Q_BAD_MIN, Q_BEST_MAX
from puzzle_gen import get_puzzle_bank

router = APIRouter(prefix="/api/intake")
from player_profile import OWNER
_OWNER = paipu_store.account_key(OWNER) or "unconfigured"
_LOCK = threading.Lock()
_IMPORT = threading.Lock()
_STOP = threading.Event()
_THREAD = None
_SYNC_ACTIVE = False
_JOB = dict(running=False, count=0, done=0, errors=[], current=None, paused=False)
_CN = timezone(timedelta(hours=8))
_TOPICS = dict(win="和牌", riichi="立直", call="鸣牌", kan="杠", special="特殊",
               pressure="受压", discard="舍牌")
_LOG = logging.getLogger(__name__)


def _catalog():
    doc = study_catalog.current()
    for cat in doc["study_catalogs"]:
        if (cat["account_key"], cat["room_id"], cat["game_mode"]) == (_OWNER, 12, "4p-red-half"):
            return cat
    raise HTTPException(404, doc.get("study_catalog_error") or "尚未找到当前玩家的玉南对局目录。")


def _matches(cat):
    entries = paipu_store.list_entries("majsoul")
    groups, _ = growth_report._scopes(entries, [cat])
    group = next((g for g in groups if g["kind"] == "catalog"), None)
    return {s.entry["ms_uuid"].lower(): s.entry for s in group["games"] if s.entry} if group else {}


def _when(slot):
    return datetime.fromtimestamp(slot["start_time"], _CN).strftime("%Y-%m-%d %H:%M:%S")


def _snapshot():
    cat = _catalog()
    ref = study_catalog.share_ref(cat)
    found = _matches(cat)
    rows, selected = [], {}
    for num, slot in enumerate(cat["records"][:200], 1):
        uid = slot["uuid"]
        entry = found.get(uid.lower())
        link = "https://game.maj-soul.com/1/?paipu=" + uid + ("_" + ref if ref else "")
        row = dict(index=num, at=_when(slot), uuid=uid, link=link, seat=slot["seat"], rank=slot.get("rank"),
                   score=slot.get("score"), gap=slot.get("gap"), status="missing")
        if entry:
            selected[entry["id"]] = entry
            row.update(entry_id=entry["id"], converted=bool(entry.get("converted")), status="pending")
        rows.append(row)
    import training_model as teacher
    records=teacher.catalog()
    ledgers = {k:teacher.ledger(selected[k],v,records) for k,v in analysis_cache.get_many(selected.values()).items()}
    for row in rows:
        val = ledgers.get(row.get("entry_id"))
        if val:
            row.update(status="ready", hands=len(val["rounds"]), turns=len(val["decisions"]),
                       primary=val.get("primary"),bad=sum(d["is_bad"] for d in val["decisions"]
                                                       if not d.get("pending_teacher")))
    _priorities(rows)
    # Resolve saved #intake bookmarks without moving old decisions back into
    # this week's training pool or the exported 200-game sample.
    archive_links=[dict(uuid=uid,entry_id=e["id"],seat=e["pov_seat"])
                   for uid,e in found.items() if e["id"] not in selected]
    return dict(rows=rows, archive_links=archive_links, date=cat["as_of"], model=teacher.TAG if any(r.get("primary") for r in rows) else MiaiModel.tag, bad=Q_BAD_MIN, near=Q_BEST_MAX,
                summary=cat.get("summary_200")), selected, ledgers


def _priorities(rows):
    """Balance time blocks first, then ranks. Recompute after every import."""
    counts = {}
    for r in rows:
        cell = ((r["index"] - 1) // 40, r["rank"])
        taken, waiting = counts.setdefault(cell, [0, []])
        if r["status"] == "missing":
            waiting.append(r)
        else:
            counts[cell][0] = taken + 1
    todo = []
    for (block, rank), (taken, waiting) in counts.items():
        for offset, r in enumerate(waiting):
            todo.append(((taken + offset, block, rank or 5), r))
    for pos, (_, r) in enumerate(sorted(todo, key=lambda item: item[0]), 1):
        r["priority"] = pos


def _job():
    with _LOCK:
        return {**_JOB, "errors": list(_JOB["errors"])}


@router.get("/status")
def status():
    return _job()


@router.get("/catalog")
def catalog():
    doc, _, _ = _snapshot()
    doc["job"] = _job()
    return doc


def _work(queue):
    try:
        for pos, entry in queue:
            if _STOP.is_set():
                break
            with _LOCK:
                _JOB["current"] = pos
            try:
                raw = analysis_cache.source_bytes(entry)
                with get_puzzle_bank().pause_background():
                    analysis_cache.analyze(entry, raw, cancel=_STOP.is_set)
            except analysis_cache.Cancelled:
                break
            except Exception as exc:
                _LOG.warning("逐巡任务 #%s 跳过 (%s)", pos, type(exc).__name__)
                with _LOCK:
                    _JOB["errors"].append(pos)
            with _LOCK:
                _JOB["done"] += 1
    finally:
        with _LOCK:
            _JOB.update(running=False, current=None, paused=_JOB["done"] < _JOB["count"])


def reserve_sync(active):
    global _SYNC_ACTIVE
    with _LOCK:
        if active and (_JOB["running"] or _SYNC_ACTIVE):
            raise HTTPException(409, "已有同步或逐巡任务在运行。")
        _SYNC_ACTIVE = active


@router.post("/start")
def start():
    global _THREAD
    doc, entries, _ = _snapshot()
    queue = [(r["index"], entries[r["entry_id"]]) for r in doc["rows"] if r["status"] == "pending"]
    with _LOCK:
        if _JOB["running"] or _SYNC_ACTIVE:
            raise HTTPException(409, "已有一批逐巡分析在运行。")
        _STOP.clear()
        _JOB.update(running=bool(queue), count=len(queue), done=0, current=None, paused=False, errors=[])
        if queue:
            _THREAD = threading.Thread(target=_work, args=(queue,), name="miai-intake", daemon=True)
            _THREAD.start()
    return _job()


@router.post("/pause")
def pause():
    with _LOCK:
        _STOP.set()
    return _job()


def shutdown():
    pause()
    if _THREAD and _THREAD.is_alive():
        _THREAD.join(timeout=10)


@router.get("/turns/{entry_id}")
def turns(entry_id: str):
    entry = next((e for e in _matches(_catalog()).values() if e["id"] == entry_id), None)
    if not entry or entry["ms_uuid"].lower() not in {s["uuid"].lower() for s in _catalog()["records"][:200]}:
        raise HTTPException(404, "对局已变更，请刷新目录。")
    ledger = analysis_cache.get_many([entry]).get(entry_id)
    if not ledger:
        raise HTTPException(409, "需要先完成本场逐巡分析。")
    import training_model as teacher
    ledger=teacher.ledger(entry,ledger)
    return dict(primary=ledger.get("primary"),rounds=ledger["rounds"], decisions=ledger["decisions"], topics=_TOPICS, stamp=ledger["digest"])


def _verdict(d):
    return "明显分歧" if d["is_bad"] else "首选" if d["is_match"] else "接近" if d["is_best"] else "小分歧"


def export_csv(doc, ledgers, kind):
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    first = ["序号", "开局时间（UTC+8）", "起家座位", "终局顺位", "终局点数", "三四位分差", "对局编号"]
    if kind == "turns":
        w.writerow(first + ["小局", "局号", "巡目", "事件序号", "选择类型", "实战", "Miai C 首选", "训练差", "判定",
                             "本人向听", "本人副露数", "他家立直数", "当时点数（起家东南西北）", "模型"] + ["实战权重","首选权重"])
    else:
        w.writerow(first + ["状态", "小局数", "选择数", "明显分歧", "雀魂回放链接", "分层补谱顺序"])
    for r in doc["rows"]:
        head = [r["index"], r["at"], "东南西北"[r["seat"]], r["rank"], r["score"], r["gap"], r["uuid"]]
        if kind == "turns":
            ledger = ledgers.get(r.get("entry_id"))
            if not ledger:
                continue
            labels = {rd["round_idx"]: rd["label"] for rd in ledger["rounds"]}
            for d in ledger["decisions"]:
                w.writerow(head + [labels[d["round_idx"]], d["round_idx"], d["turn"], d["ev_idx"],
                                   _TOPICS[d["topic"]], d["actual_label"], d["best_label"], round(d["q_loss"], 6),
                                   "时点待核" if d.get("pending_teacher") else _verdict(d), d["shanten"], d["melds"][r["seat"]],
                                   sum(d["riichi"]) - int(d["riichi"][r["seat"]]),
                                   " / ".join(map(str, d["scores"])), d.get("primary",MiaiModel.tag),
                                   d.get("miai_prob"),d.get("miai_top")])
        elif kind == "all" or r["status"] == "missing":
            label = dict(missing="缺谱", ready="已分析", pending="待分析")[r["status"]]
            w.writerow(head + [label, r.get("hands"), r.get("turns"), r.get("bad"), r["link"], r.get("priority")])
    return buf.getvalue().encode("utf-8-sig")


@router.get("/csv/{kind}")
def download(kind: str):
    if kind not in ("all", "missing", "turns"):
        raise HTTPException(404, "没有这份清单。")
    doc, _, ledgers = _snapshot()
    return Response(export_csv(doc, ledgers, kind), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="august-{kind}-{doc["date"]}.csv"',
                             "Cache-Control": "no-store"})

def _decode(raw):
    if raw.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
            raw = f.read(24 * 1024 * 1024 + 1)
    if len(raw) > 24 * 1024 * 1024:
        raise ValueError("解压后的牌谱超过 24 MiB。")
    raw = raw.removeprefix(b"\xef\xbb\xbf").lstrip()
    if not raw.startswith(b"{"):
        raise ValueError("请选择含对局编号的雀魂 JSON 文件。无编号报告可在牌谱库单独关联。")
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise ValueError("找不到雀魂牌谱。")
    labels = [(doc.get("head") or {}).get("roomName"), (doc.get("head") or {}).get("room_name"),
              (doc.get("rule") or {}).get("disp"), (doc.get("dojo_majsoul") or {}).get("room")]
    if "dojo_tenhou" in doc or not all(growth_report._matches_room({"room": s}, 12) for s in labels):
        raise ValueError("来源或房间冲突，请选择雀魂玉之间四人南牌谱。")
    native = "rounds" in doc and isinstance(doc.get("head"), dict)
    if native:
        ids = [doc.get("uuid"), doc["head"].get("uuid")]
        actor = None
    else:
        info = doc.get("dojo_majsoul") or {}
        record = mjai_report.extract_report(raw)
        ids = [record.get("_ms_uuid"), doc.get("_ms_uuid"), doc.get("ref"), doc.get("log_id"), info.get("uuid")]
        for part in doc.get("split_logs") or ():
            ids.extend((part.get("ref"), part.get("log_id")))
            label = (part.get("rule") or {}).get("disp")
            if not growth_report._matches_room({"room": label}, 12) or "dojo_tenhou" in part:
                raise ValueError("分局来源或房间冲突。")
        actor = record.get("_target_actor", info.get("seat"))
        if "seat" in info and info.get("seat") != actor:
            raise ValueError("报告中的视角冲突。")
    keys = {m["uuid"].lower() for uid in ids if isinstance(uid, str) and (m := majsoul_fetch.GAME_ID.fullmatch(uid))}
    if len(keys) != 1:
        raise ValueError("对局编号缺失或冲突，请从牌谱库单独核对。")
    uid = keys.pop()
    slot = next((r for r in _catalog()["records"][:200] if r["uuid"].lower() == uid), None)
    if not slot or "scores" not in slot:
        raise ValueError("不在最近 200 场玉南的可核对范围。")
    seat = slot["seat"]
    if native:
        if doc.get("dojo_majsoul") is not None or doc.get("format") == "dojo_mjai":
            raise ValueError("原谱来源不明确。")
        doc["uuid"] = uid
        scope = paipu_store._scope_fields(doc, seat, True)
        if (scope["account_key"] != _OWNER or scope["room_id"] not in (12, None)
                or scope["start_time"] not in (None, slot["start_time"])):
            raise ValueError("原谱中的本人账号、座位、房间或开局时间不符。")
    else:
        if actor is not None and (type(actor) is not int or actor != seat):
            raise ValueError("报告所选视角与目录不符。")
        # The exact UUID and all four final scores also resolve anonymous logs.
        doc = record
        doc["_target_actor"] = seat
        doc["_ms_uuid"] = uid
        doc["dojo_majsoul"] = dict(uuid=uid, room="玉之间 · 半庄", seat=seat, seat_detected=True)
    payload = json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8")
    game = review_paipu.load_paipu_bytes(payload)
    if (game.get("ruleset") != "mjsoul" or game.get("game_mode") != "4p-red-half"
            or game.get("pov_seat") != seat or not game.get("rounds")
            or game.get("final_scores") != slot["scores"]
            or (native and (not game.get("seat_detected") or doc.get("roundCount", len(game["rounds"])) != len(game["rounds"])))):
        raise ValueError("视角、局数或四家终局点数不符，请核对原文件。")
    return uid, payload


def import_recent(raw, importer):
    """Only import explicitly selected, validated, absent matches. No URL retrieval."""
    try:
        uid, payload = _decode(raw)
    except (KeyError, TypeError, IndexError, AttributeError, RecursionError, OverflowError,
            OSError, EOFError, zlib.error, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("无法核验该文件，请选择完整的雀魂牌谱 JSON。") from exc
    with _IMPORT:
        if uid in _matches(_catalog()):
            return dict(cached=True, uuid=uid)
        if any(str(e.get("ms_uuid") or "").strip().lower() == uid for e in paipu_store.list_entries("majsoul")):
            raise ValueError("同编号牌谱已存在但视角或得分冲突，请在牌谱库核对。")
        result = importer(payload)
        if uid not in _matches(_catalog()):
            raise ValueError("已保留文件，但未通过目录复核。请在牌谱库检查本人视角。")
        return dict(cached=result.get("cached", False), uuid=uid)

def _group(topic, ledgers):
    """Make the two directions compete in a blind set, on distinct deals."""
    rng = secrets.SystemRandom()
    buckets = {"miss": [], "extra": [], "control": []}
    for key, ledger in ledgers.items():
        for d in ledger["decisions"]:
            if d.get("pending_teacher"):
                continue
            if d["topic"] != topic or (topic == "call" and d["melds"][ledger["pov_seat"]]):
                continue
            actual = growth_report._direction(d["actual_idx"], topic)
            best = growth_report._direction(d["best_idx"], topic)
            if d["is_bad"] and actual != best:
                bucket = "miss" if best else "extra"
            elif d["is_match"]:
                bucket = "control"
            else:
                continue
            buckets[bucket].append((key, d))
    for options in buckets.values():
        rng.shuffle(options)
    def distinct(a, b):
        return (a[0], a[1]["round_idx"]) != (b[0], b[1]["round_idx"])
    # Maximise the chance of seeing multiple matches, even for a small sample.
    choice = next(([x, y] for x in buckets["miss"] for y in buckets["extra"] if x[0] != y[0]), None)
    if not choice:
        choice = next(([x, y] for x in buckets["miss"] for y in buckets["extra"] if distinct(x, y)), None)
    if not choice:
        raise ValueError("缺少两个方向的独立实例。请补充更多完整牌谱后重试。")
    control = next((c for c in buckets["control"] if all(distinct(c, z) for z in choice)), None)
    if control:
        choice.append(control)
    rng.shuffle(choice)
    return choice


@router.post("/practice/{topic}")
def practice(topic: str):
    import coach
    import coach_records
    import move_diagnosis
    if topic not in ("riichi", "call"):
        raise HTTPException(404, "暂无该组训练。")
    with coach._errors():
        doc, entries, ledgers = _snapshot()
        games = {r["entry_id"]: r for r in doc["rows"] if "entry_id" in r}
        cards = []
        selected = _group(topic, ledgers)
        with coach._building() as bank:
            for key, row in selected:
                entry = entries[key]
                raw = analysis_cache.source_bytes(entry)
                if hashlib.sha256(raw).hexdigest() != ledgers[key]["digest"]:
                    raise ValueError("牌谱已变更，请刷新后重试。")
                game = review_paipu.load_paipu_bytes(raw)
                pz = coach._position(bank, game, entry["pov_seat"], row)
                import training_model as teacher
                played=coach._actual(pz,row)
                pz=teacher.review_card(pz,row,entry,ledgers[key]["digest"])
                why = move_diagnosis.diagnose(pz, played)
                if not why or (why["grade"] == "bad") != row["is_bad"]:
                    raise ValueError("原谱评分有变化，请重新评分后再练。")
                actual = growth_report._direction(row["actual_idx"], topic)
                if topic == "riichi":
                    tip = ("先数能默听和牌的剩余张，再看追立后能否退守。" if actual else
                           "先确认默听有没有役，再比较立直的打点提升和锁手风险。")
                else:
                    tip = ("说出鸣后靠什么役和牌，再数一次向听与退路。" if actual else
                           "先把鸣后的手牌摆出来，比较能否抢到一巡并确定役种。")
                pz["pair"] = dict(at=games[key]["at"][:16], actual=row["actual_label"],
                                  gap=row["q_loss"], tip=tip, turn=row["turn"])
                cards.append(pz)
            return coach._issue("pair", coach_records.digest("pair", _OWNER, topic), cards, [])
