"""Blind comparisons from August's verified Jade South decisions.

Opportunity counts use exactly the growth-report predicates. The unit of
sampling is a hand, not a turn. No outcome is consulted to choose a question.
"""
from __future__ import annotations

from collections import defaultdict, deque
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date
import hashlib
from itertools import groupby
import secrets
import sqlite3
import threading
import time

from fastapi import APIRouter, HTTPException

import analysis_cache
import august_course
from board_utils import seats_by_rank
import coach
import coach_records
import growth_report
import paipu_store
import move_diagnosis
from mahjong_engine import TILE_CN, mjai_to_deaka
import replay_intake
import review_paipu
import study_catalog

router = APIRouter(prefix="/api/practice_sets")

_TOPICS = {
    "threat": ("无人立直 · 多副露", "找出同一位已两副露或以上的对手。看明刻、宝牌和牌河，再数自己还要推进几步。"),
    "guard": ("门清对立直", "逐家找出现物。若有多家立直，哪些牌能同时防住？比较每种切法留下的向听数和进张。"),
    "open": ("自己开门后受压", "先说出自己的役和打点，再逐家找出继续进攻与转守的代价。"),
    "chase": ("南二南三 · 三四位", "先报当前三四位点差。谁直击谁、谁缴立直棒，会怎样改变先后？"),
    "riichi": ("立直取舍", "把是否立直和切哪张分开想。先确认默听有没有役，再看待牌与改良。"),
    "call": ("第一声鸣牌", "分别摆出鸣牌和跳过的路线。开门后靠什么役，能不能缩短到听牌的距离？"),
}
_DIRECTIONAL = {"riichi", "call"}
_SCOPES = {key: coach_records.digest("practice-v1", replay_intake._OWNER, key) for key in _TOPICS}
_NAMES = ("自己", "下家", "对家", "上家")


@dataclass(frozen=True, slots=True)
class _Source:
    entry_id: str
    seat: int
    at: str
    path: str
    digest: str


@dataclass(frozen=True, slots=True)
class _Card:
    source: _Source
    deal: str
    label: str
    row: dict
    opportunity: int

    @property
    def game(self):
        return self.source.entry_id


@dataclass
class _Pool:
    key: str
    n: int = 0
    bad: int = 0
    hands: int = 0
    bad_hands: int = 0
    bad_at_first: int = 0
    games: set = field(default_factory=set)
    bad_games: set = field(default_factory=set)
    groups: dict = field(default_factory=lambda: defaultdict(list))

    def add(self, source, deal, label, rows):
        def sample(d):
            return _Card(source, deal, label, d, rows.index(d)+1)

        self.n += len(rows)
        self.hands += 1
        self.bad_at_first += int(rows[0]["is_bad"])
        self.games.add(source.entry_id)
        errors = [d for d in rows if d["is_bad"]]
        if errors:
            self.bad += len(errors)
            self.bad_hands += 1
            self.bad_games.add(source.entry_id)
            if self.key in _DIRECTIONAL:
                # A poor discard while intending to riichi is not a missed
                # riichi. Even a hand with both directions gets a single vote.
                for d in errors:
                    act, best = (growth_report._direction(d[field], self.key)
                                 for field in ("actual_idx", "best_idx"))
                    if act != best:
                        self.groups["missed" if best else "extra"].append(sample(d))
                        break
            else:
                self.groups["issue"].append(sample(errors[0]))
        else:
            # An exact match from another hand without a large disagreement
            # in this skill. A zero gap alone can mean two actions were tied.
            exact = next((d for d in rows if d["is_match"] and d["actual_label"] == d["best_label"]), None)
            if exact:
                self.groups["control"].append(sample(exact))

    def reason(self):
        if self.key in _DIRECTIONAL:
            if not self.groups.get("missed") or not self.groups.get("extra"):
                return "还缺一个方向的独立小局。请补充牌谱，或先看原局。"
        elif not self.groups.get("issue") or not self.groups.get("control"):
            return "需在两个不同小局中分别找到明显分歧和实战选对的例子。"
        return ""

    def summary(self, attempts):
        title, guide = _TOPICS[self.key]
        reason = self.reason()
        return dict(key=self.key, title=title, guide=guide, n=self.n, bad=self.bad,
                    hands=self.hands, bad_hands=self.bad_hands, bad_at_first=self.bad_at_first,
                    games=len(self.games), bad_games=len(self.bad_games),
                    controls=len(self.groups.get("control", ())),
                    available=not reason, reason=reason, training=attempts)


def _collect(doc, entries, ledgers):
    pools = {k: _Pool(k) for k in _TOPICS}
    seen = set()
    for info in doc["rows"]:
        entry_id = info.get("entry_id")
        if info["status"] != "ready" or entry_id not in ledgers:
            continue
        entry, ledger = entries[entry_id], ledgers[entry_id]
        uid, seat = info["uuid"].lower(), info["seat"]
        if (uid in seen or entry["ms_uuid"].lower() != uid
                or entry["pov_seat"] != seat or ledger["pov_seat"] != seat):
            continue
        seen.add(uid)
        source = _Source(entry_id, seat, info["at"][:16], entry["rel_path"], ledger["digest"])
        rounds = {rd["round_idx"]: rd for rd in ledger["rounds"]}
        for hand, rows in groupby(ledger["decisions"], key=lambda d: d["round_idx"]):
            deal = coach_records.digest(uid, seat, hand)[:24]
            by_skill = defaultdict(list)
            for d in rows:
                if d.get("pending_teacher"):
                    continue
                for tag in growth_report._tags(d, rounds[hand], seat, 12):
                    if tag in pools:
                        by_skill[tag].append(d)
            for tag, choices in by_skill.items():
                pools[tag].add(source, deal, rounds[hand]["label"], choices)
    return dict(covered=len(seen), total=len(doc["rows"]), as_of=doc["date"]), pools


# Build all pools in one local read. Retain just sampled decision rows,
# never parsed games or opponent tiles. A changed archive or ledger invalidates
# the menu immediately; the actual files are re-hashed again before use.
_lock = threading.Lock()
_cached = None
_recent = deque(maxlen=2)


def _revision():
    folder = paipu_store.REPLAYS_DIR
    db = folder / analysis_cache._FILE
    keys = []
    for path in (study_catalog.PATH, paipu_store.INDEX_PATH, folder / "majsoul", folder / "miai-c-2612", db,
                 db.with_name(db.name + "-wal")):
        try:
            st = path.stat()
        except FileNotFoundError:
            keys.append((str(path), None))
        else:
            keys.append((str(path), st.st_ino, st.st_size, st.st_mtime_ns))
    return tuple(keys)


def _catalog():
    global _cached
    with _lock:
        revision = _revision()
        if _cached and _cached[0] == revision and _cached[1] > time.monotonic():
            return _cached[2]
        data = _collect(*replay_intake._snapshot())
        _cached = revision, time.monotonic() + 30, data
        return data


def _history():
    """Use the existing first-submission transaction. No schema or write on GET."""
    counts = {k: dict(n=0, good=0, bad=0, hands=0) for k in _TOPICS}
    latest = defaultdict(dict)
    path = paipu_store.REPLAYS_DIR / "training.sqlite3"
    if not path.is_file():
        return counts, latest
    skills = {scope: key for key, scope in _SCOPES.items()}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        where = ",".join("?" for _ in skills)
        rows = db.execute(f"""SELECT scope, anchor, pos, day, grade, rowid FROM attempts
            WHERE version=? AND mode='pair' AND scope IN ({where}) ORDER BY rowid""",
                          (coach_records._VERSION, *skills))
        for scope, anchor, pos, day, grade, order in rows:
            key = skills.get(scope)
            if not key:
                continue
            deals = anchor.split(".")
            if not 0 <= pos < len(deals) or len(deals[pos]) != 24:
                continue
            latest[key][deals[pos]] = day, grade, order
            row = counts[key]
            row["n"] += 1
            row["good"] += grade == "ok"
            row["bad"] += grade == "bad"
            row["hands"] = len(latest[key])
    return counts, latest


@router.get("")
def menu():
    with coach._errors():
        info, pools = _catalog()
        counts, _ = _history()
        return dict(**info, topics=[pool.summary(counts[k]) for k, pool in pools.items()],
                    note="按当巡可选次数计数，专题有交叉。每组每个小局只取一手，优先用不同场次。"
                         "训练成绩单独记录，选样不代表所有实战。")


def _distance(a, b):
    """Prefer comparable hand shapes and threats, never similar outcomes."""
    def context(card):
        row, seat = card.row, card.source.seat
        return (row["topic"], row["shanten"], bool(row["melds"][seat]), sum(row["riichi"]),
                seats_by_rank(row["scores"]).index(seat), row["turn"] // 5)
    return sum(x != y for x, y in zip(context(a), context(b), strict=True))


def _contrast(card, key):
    row, seat = card.row, card.source.seat
    if key == "chase":
        return seats_by_rank(row["scores"])[-1] == seat
    if key == "open":
        return any(row["riichi"])
    if key == "guard":
        return card.opportunity == 1
    return bool(row["melds"][seat])


def _select(pool, history, recent, rng, *, seen=()):
    if reason := pool.reason():
        raise ValueError(reason)
    groups = pool.groups
    if pool.key in _DIRECTIONAL:
        roles = ["missed", "extra"]
        if groups.get("control"):
            roles.append("control")
    else:
        roles = ["issue", "control"]
        if len(groups["issue"]) > 1:
            roles.append("issue")
    # At most three slots. Look one pair ahead so a common issue doesn't
    # consume the only game that could supply an independent control.
    games = [{c.game for c in groups[role]} for role in roles]
    today = date.today().isoformat()
    chosen, used, deals = [], set(), set()
    for i, role in enumerate(roles):
        def priority(card):
            placed = used | {card.game}
            left = [g - placed for g in games[i+1:]]
            more = min(sum(bool(g) for g in left), len(set().union(*left)))
            previous = history.get(card.deal)
            # Give a previous day's unresolved error another chance, then
            # unseen material. Do not let an immediate retry crowd these out.
            due = previous and previous[0] < today and previous[1] == "bad"
            review = 0 if due else 1 if previous is None else 2
            distance = _distance(chosen[0], card) if chosen else 0
            repeat = role == "issue" and i == 2
            same = repeat and _contrast(chosen[0], pool.key) == _contrast(card, pool.key)
            # Compare to a close control, then change one central condition:
            # 3rd vs 4th, riichi vs calls, first vs later, or closed vs open.
            return (-(len(placed) + more), card.deal in recent, review,
                    card.deal in seen, same, previous[2] if previous else 0,
                    -distance if repeat else distance, rng.random())

        pick = min((c for c in groups[role] if c.deal not in deals), key=priority)
        chosen.append(pick)
        used.add(pick.game)
        deals.add(pick.deal)
    rng.shuffle(chosen)
    return chosen


def _placement(card, board):
    """A two-seat point swing, not a claim about a feasible hand value."""
    scores, seat = card.row["scores"], card.source.seat
    third, fourth = seats_by_rank(scores)[2:]
    other = third if seat == fourth else fourth
    gap = scores[third] - scores[fourth]
    who = _NAMES[(other - seat) % 4]
    relation = ("领先" if seat == third else "落后") + f"{who} {gap:,} 点" if gap else f"与{who}同点"
    # Keep the inequality explicit; a raw gap is not a legal ron value.
    need = "严格超过" if third < fourth else "至少达到"
    tie = "你" if seat < other else who
    action = f"你直击{who}" if seat == fourth else f"{who}直击你"
    tip = (f"当前第 {3 if seat == third else 4} 位，{relation}。同点时{tie}在前。"
           f"以{action}为例，假设只有一家荣和且无人再缴棒，实付点数（含 {board['honba']} 本场）"
           f"的两倍加上现有供托 {board['kyotaku']*1000:,} 点，"
           f"须{need} {gap:,} 点才能改变两人的先后。")
    if card.row["topic"] == "riichi":
        paid = list(scores)
        paid[seat] -= 1000
        rank = seats_by_rank(paid).index(seat) + 1
        tip += f"若你立直获受理，缴棒后暂列第 {rank} 位，与{who}相差 {abs(paid[seat]-paid[other]):,} 点。"
    return tip


def _river(puzzle):
    """Count hand faces already in each open threat's own discard pile."""
    board, legal = puzzle["board"], puzzle["all_legal"]
    if not board.get("discards"):
        return ""
    faces = {mjai_to_deaka(o["pai"]) for o in legal if o["mjai_type"] == "dahai"}
    original = next(o for o in legal if o.get("is_actual"))
    chosen, best = (mjai_to_deaka(o["pai"]) for o in (original, legal[0]))
    facts = []
    for seat in range(1, 4):
        if sum(m["type"] in ("chi", "pon", "daiminkan", "kakan") for m in board["melds"][seat]) < 2:
            continue
        river = {mjai_to_deaka(d["pai"]) for d in board["discards"][seat]}
        common = river & faces
        line = f"可切牌中有 {len(common)} 种在{_NAMES[seat]}自己的牌河出现过"
        if best in common and chosen in common:
            line += "，包括首选" if best == chosen else "，实战和首选都在其中"
        elif best in common or chosen in common:
            line += "，首选在其中，实战不在" if best in common else "，实战在其中，首选不在"
        facts.append(line + "。")
    return "".join(facts)


def _called_meld(board, call):
    """Only describe the proposed meld. Do not assume a future discard."""
    tiles = [call["pai"], *call["consumed"]]
    meld = dict(type=call["mjai_type"], tiles=tiles)
    fact = august_course._meld_clues({**board, "melds": [[meld]]}, 0)
    note = f"这组副露有{fact}。" if fact else ""
    if any(t[0] in "19ESWNPFC" for t in tiles):
        return note + "这组含幺九牌，不能再走断幺九。"
    return note + "若靠断幺九和牌，还要检查手牌及暗杠里是否有幺九牌。"


def _branches(key, options, best, board=None):
    if key == "riichi":
        other = "dahai" if best["mjai_type"] == "reach" else "reach"
        alternatives = [o for o in options if o["mjai_type"] == other and o.get("pai") == best.get("pai")]
        note = "先确认默听是否有役，再比较锁手后的打点和退路。"
        if not alternatives:
            alternatives = [o for o in options if o["mjai_type"] == other]
            note = "两种路线的切牌也有变化，不能把全部分差归于立直。"
        if shape := august_course._shape(best):
            note = f"首选切后{shape}。" + note
    else:
        alternative_types = {"chi", "pon", "daiminkan"} if best["mjai_type"] == "none" else {"none"}
        alternatives = [o for o in options if o["mjai_type"] in alternative_types]
        note = "先说出开门后的役种，再对照鸣牌和跳过的速度与退路。"
    if not alternatives:
        return note
    other = max(alternatives, key=lambda o: o["q"])
    if key == "call" and board:
        call = best if best["mjai_type"] != "none" else other
        note = _called_meld(board, call) + note
    if other.get("is_best"):
        note = "对照打法也在妙手范围内。" + note
    return f"首选为{best['label']}。对照{other['label']}，训练差为 {best['q']-other['q']:.3f}。" + note


def _guard(card, puzzle):
    """Use the engine's POV-relative, resolved genbutsu at this event only."""
    board, moves = puzzle["board"], puzzle["all_legal"]
    reaches = [s for s in range(1, 4) if board["riichi_declared"][s]]
    expected = [s for s in range(1, 4) if card.row["riichi"][(card.source.seat + s) % 4]]
    incomplete = any(o["mjai_type"] != "dahai" or o.get("genbutsu_vs") is None for o in moves)
    if not reaches or reaches != expected or incomplete:
        raise ValueError("原谱立直或现物信息无法复核，请刷新逐巡分析。")

    def face(o):
        return mjai_to_deaka(o["pai"])

    def tile(o):
        return TILE_CN.get(o["pai"], o["pai"])

    def names(faces):
        labels = "、".join(TILE_CN[t] for t in TILE_CN if t in faces)
        return f"{len(faces)} 种" + (f"（{labels}）" if labels else "")

    # Equal safety for red/normal fives, but preserve individual options
    # when describing a cut and comparing the model's action values.
    safe = {s: {face(o) for o in moves if s in o["genbutsu_vs"]} for s in reaches}
    common = set.intersection(*safe.values())
    target = "共同现物" if len(reaches) > 1 else "现物"
    lines = [f"本局第 {card.opportunity} 次门清应对立直的舍牌机会。"]
    for seat in reaches:
        who = _NAMES[seat] + ("（庄家）" if seat == board["oya"] else "")
        lines.append(f"{who}立直，可切现物 {names(safe[seat])}。")
    if len(reaches) > 1:
        lines.append(f"对所有立直家的共同现物 {names(common)}。")
    if any(o["pai"] != face(o) and any(face(o) in safe[s] for s in reaches) for o in moves):
        lines.append("赤五和普通五的现物种类合并计数。")

    def describe(o):
        covered = "、".join(_NAMES[s] for s in reaches if face(o) in safe[s])
        defense = f"是{covered}的现物" if covered else "对立直家均非现物"
        shape = august_course._shape(o)
        return f"切{tile(o)}，{defense}" + (f"，{shape}" if shape else "") + "。"

    actual = next(o for o in moves if o.get("is_actual"))
    best = moves[0]
    if actual is best:
        lines.append("实战与首选相同，" + describe(best))
    else:
        lines.append("实战" + describe(actual) + "首选" + describe(best))
        if (actual.get("shanten") is not None and best.get("shanten") is not None
                and actual["shanten"] != best["shanten"]):
            lines.append("两条路线的向听数不同，进张枚数不能直接比。先看离听牌还差几步，再判断多退一步能否换来安全。")
    if not common:
        lines.append("没有共同现物，逐家核对切牌风险。" if len(reaches) > 1 else "没有现物时，仍须比较各牌的风险。")
    elif all(august_course._shape(o) for o in moves):
        # A speed benchmark, not another recommendation. Break ties by Q,
        # and never compare raw ukeire across different shanten values.
        fast = min(moves, key=lambda o: (o["shanten"], -o["ukeire"], -o["q"]))
        retreat = max((o for o in moves if face(o) in common), key=lambda o: o["q"])
        delta = retreat["shanten"] - fast["shanten"]
        fewer = fast["ukeire"] - retreat["ukeire"]
        group = f"只比较{target}，模型首选切{tile(retreat)}"
        kind = "待牌" if fast["shanten"] == 0 else "进张"
        if delta:
            lines.append(f"{group}。比切{tile(fast)}多 {delta} 向听。")
        elif fewer:
            lines.append(f"{group}。与切{tile(fast)}向听数相同，未见{kind}少 {fewer} 枚。")
        else:
            lines.append(f"{group}，也能保留最低向听数和同向听下最多的未见{kind}。")
    if common and board.get("human_hand"):
        # A pair of the same face can defend twice. Count remaining copies
        # against the current declarers only, without reading a later draw.
        in_hand = sum(mjai_to_deaka(t) in common for t in board["human_hand"])
        left = in_hand - int(face(best) in common)
        lines.append(f"按首选切后，手里还留有 {left} 枚对当前立直家的{target}。")
    return "\n".join(lines)


def _tip(key, card, puzzle, why):
    board = puzzle["board"]
    shape = card.row["shanten"]
    hand = ""
    if type(shape) is int and shape >= 0:
        hand = f"行动前为 {shape} 向听。"
    if type(board.get("live_left")) is int and board["live_left"] <= 16:
        hand += f"牌山剩 {board['live_left']} 张，先估算还有几次摸牌机会。"
    if key == "chase":
        return hand + _placement(card, board)
    if key == "guard":
        return hand + _guard(card, puzzle)
    facts = august_course.public_facts(puzzle, key)
    if key in _DIRECTIONAL:
        return hand + facts + _branches(key, puzzle["all_legal"], puzzle["all_legal"][0], board)
    comparison = why.get("fact", "").replace("所选", "实战")
    if not comparison:
        kept = august_course._shape(puzzle["all_legal"][0])
        comparison = f"首选切后{kept}。" if kept else ""
    if key == "open":
        tip = "开门后重新确认役和打点。对一家安全的牌仍要核对其他家的牌河。"
    else:
        tip = "先辨认对手副露能支持的役种，再比较可用进张、打点和退路。"
    return hand + facts + comparison + _river(puzzle) + tip


def _build(bank, key, selected):
    global _cached
    cards, games = [], {}
    for card in selected:
        src, row = card.source, card.row
        if src.entry_id not in games:
            raw = analysis_cache.source_bytes({"rel_path": src.path})
            if hashlib.sha256(raw).hexdigest() != src.digest:
                # Editing a file in place need not change directory mtime.
                # Let the next menu refresh immediately drop the stale hand.
                with _lock:
                    _cached = None
                raise ValueError("原谱已更换，请刷新逐巡分析再练。")
            game = review_paipu.load_paipu_bytes(raw)
            if game.get("ruleset") != "mjsoul" or game.get("game_mode") != "4p-red-half":
                raise ValueError("需要雀魂四人南完整牌谱。")
            games[src.entry_id] = game
        puzzle = coach._position(bank, games[src.entry_id], src.seat, row)
        actual = coach._actual(puzzle, row)
        if row.get("primary"):
            import training_model as teacher
            entry=next((e for e in paipu_store.list_entries("majsoul") if e["id"]==src.entry_id),{})
            puzzle=teacher.review_card(puzzle,row,entry,src.digest)
        why = move_diagnosis.diagnose(puzzle, actual)
        if (not why or (why["grade"] == "bad") != row["is_bad"]
                or (row["is_match"] and why["best_idx"] != actual)
                or puzzle["all_legal"][0]["label"] != row["best_label"]):
            raise ValueError("模型首选或判定发生变化，请在牌谱库重新评分。")
        # coach._blind exposes only the board and legal actions. These fields
        # are carried by the existing pair session until the full submission.
        puzzle["pair"] = dict(at=src.at, turn=row["turn"], actual=row["actual_label"],
                              gap=why["gap"], issue=row["is_bad"], tip=_tip(key, card, puzzle, why),
                              hand=row["round_idx"], label=card.label, event=row["ev_idx"],
                              entry_id=src.entry_id, seat=src.seat, stamp=src.digest)
        cards.append(puzzle)
    return cards


@router.post("/{key}")
def practice(key: str):
    if key not in _TOPICS:
        raise HTTPException(404, "没有这个实战专题。")
    with coach._errors():
        _, pools = _catalog()
        pool = pools[key]
        if reason := pool.reason():
            raise ValueError(reason)
        with coach._building() as bank:
            # The shared generation lock also serializes reservations when
            # two tabs ask for new sets before either submission has arrived.
            _, latest = _history()
            recent = {deal for folder, day, deals in _recent
                      if folder == paipu_store.REPLAYS_DIR and day == date.today() for deal in deals}
            seen = {deal for skill in latest.values() for deal in skill}
            selected = _select(pool, latest[key], recent, secrets.SystemRandom(), seen=seen)
            cards = _build(bank, key, selected)
            deals = tuple(c.deal for c in selected)
            ticket = coach._issue("pair", _SCOPES[key], cards, [], anchor=".".join(deals))
            _recent.append((paipu_store.REPLAYS_DIR, date.today(), deals))
            title, guide = _TOPICS[key]
            return dict(ticket, key=key, title=title, guide=guide)
