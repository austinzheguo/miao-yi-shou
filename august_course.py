"""Personal 玉南 lessons. Only replay references and teaching notes live here.

Issue blind public positions through coach, re-evaluating *all* actions locally.
An annotated choice is a consistency check, never a fallback answer key.
"""
from __future__ import annotations
import analysis_cache

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets

import coach_records as records
import paipu_store
from board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from mahjong_engine import MiaiModel, mjai_to_deaka
from move_scoring import SCORE_VERSION
from replay_settlement import LEDGER_VERSION
from review_paipu import load_paipu_bytes
import similar_drills

from player_profile import PLAYER
COURSE = Path(__file__).with_name("courses") / "august.json"
SCOPE = records.digest("august", "2026-12", PLAYER)
INTRO = (
    "从本人 11 场玉南原谱选取 36 个不同小局，按 Miai C 权重重新解析。"
    "先练前两课，分清自己鸣牌和对手鸣牌。开组记录和首次成绩独立保留。"
)


def _reference(entry):
    uuid = entry.get("ms_uuid")
    pov = entry.get("pov_seat")
    if (not isinstance(uuid, str) or not uuid or entry.get("pov_name") != PLAYER
            or type(pov) is not int or pov not in range(4)
            or entry.get("category") != "majsoul" or entry.get("source") != "majsoul"
            or entry.get("ruleset") != "mjsoul" or entry.get("game_mode") != "4p-red-half"
            or entry.get("model_tag") != MiaiModel.tag or entry.get("score_version") != SCORE_VERSION
            or entry.get("ledger_version") != LEDGER_VERSION):
        return None
    return hashlib.sha256(uuid.encode()).hexdigest()[:16], pov


def _library(*, progress=False):
    entries = {}
    for entry in paipu_store.list_entries("majsoul"):
        key = _reference(entry)
        if key is not None:
            entries.setdefault(key, entry)
    if not entries:
        raise ValueError("没有找到本机的本机玩家玉南原谱。请在牌谱库恢复原谱并用当前 Miai C 评分。")
    history = records.course_attempts(SCOPE)
    units = json.loads(COURSE.read_text(encoding="utf-8-sig"))
    if progress:
        report = records.course_progress(
            SCOPE, {c["board_hash"]: u["id"] for u in units for c in u["cards"]})
    result = {}
    for unit in units:
        items = unit.pop("cards")
        active = []
        for card in items:
            entry = entries.get((card["source"], card["pov"]))
            if entry:
                grade, seq = history.get(card["board_hash"], (None, 0))
                active.append((seq, grade, entry["id"], dict(card, start_time=entry.get("start_time"))))
        done = sum(grade is not None for _, grade, *_ in active)
        good = sum(grade == "ok" for _, grade, *_ in active)
        unit.update(total=len(items), available=len(active), done=done, good=good, bad=done-good)
        if progress and unit["id"] in similar_drills.COURSE_UNITS:
            unit["progress"] = report[unit["id"]]
        result[unit["id"]] = (unit, active)
    if not any(active for _, active in result.values()):
        raise ValueError("专项对应的 11 场原谱均不可用，请检查本机牌谱库及 Miai C 评分版本。")
    return result


def catalog():
    units = [unit for unit, _ in _library(progress=True).values()]
    due = sum(bool(unit["available"]) and unit.get("progress", {}).get("status") == "due"
              for unit in units)
    return dict(player=PLAYER, model=MiaiModel.tag, intro=INTRO,
                units=units, pending=due)


def transfer_context(unit_id, check, *, read):
    """A check is assigned on the server. The browser cannot choose its lesson.

    Original puzzles, including ones not answered yet, stay out of both fresh
    pools. Reconstruct the visible moment, never the hidden wall or the result.
    """
    units = _library()
    anchor = ""
    if check:
        if unit_id is not None:
            raise ValueError("隔日盲测由系统从到期课中抽取，请返回专项重新开始。")
        due = records.course_due(SCOPE)
        ready = [u for u in due if u in similar_drills.COURSE_UNITS and u in units and units[u][1]]
        if not ready:
            raise ValueError("目前没有到期的盲测。今天练过的课程可在次日测试。")
        unit_id = secrets.choice(ready)
        anchor = due[unit_id]
    if unit_id not in similar_drills.COURSE_UNITS or unit_id not in units or not units[unit_id][1]:
        raise ValueError("请先恢复本课的原始牌谱，再练同类新题。")
    blocked = records.seen(include_deals=True)
    games = {}
    for _, active in units.values():
        for _, _, entry_id, card in active:
            if entry_id not in games:
                entry, raw, _seat, _scope = read(entry_id)
                games[entry_id] = _reference(entry), load_paipu_bytes(raw)
            ref, game = games[entry_id]
            if ref != (card["source"], card["pov"]):
                raise ValueError("原谱或视角已更换，请刷新专项列表。")
            rd = next((r for r in game["rounds"] if r["idx"] == card["round_idx"]), None)
            if rd is None:
                raise ValueError("原谱缺少专项对应的小局，请重新核对牌谱。")
            prefix = rd["events"][:card["ev_idx"]]
            board = rotate_kyoku_state(reconstruct_kyoku_state(prefix), card["pov"])
            if records.digest(board)[:20] != card["board_hash"]:
                raise ValueError("原题牌面有变化，无法核对陌生题。请返回专项检查原谱。")
            blocked.add(similar_drills.fingerprint({"board": board}))
    return units[unit_id][0], anchor, blocked


def select(unit_id, review):
    data = _library().get(unit_id)
    if data is None:
        raise ValueError("找不到这项练习，请返回专项目录。")
    unit, active = data
    if not active:
        raise ValueError("这课的原谱暂不可用，请在牌谱库恢复原谱并重新评分。")
    if review:
        active = [item for item in active if item[1] in ("bad", "mid")]
        if not active:
            raise ValueError("本课目前没有待纠错题，请返回目录继续练习。")
    # All three positions come from distinct hands. Keep the designed order for
    # first exposure, then rotate the least recently attempted positions forward.
    return unit, sorted(active, key=lambda item: item[0])[:3]


def build(bank, unit, selection, *, read, position, actual):
    cards = []
    for _, _, entry_id, card in selection:
        entry, raw, _seat, _scope = read(entry_id)
        if _reference(entry) != (card["source"], card["pov"]):
            raise ValueError("原谱或默认视角已变化，请返回专项目录刷新。")
        game = load_paipu_bytes(raw)
        if game.get("ruleset") != "mjsoul" or game.get("game_mode") != "4p-red-half":
            raise ValueError("原局规则不符，请核对四人玉南牌谱。")
        data = analysis_cache.get(entry,raw)
        if not data:
            raise ValueError("缺少本局逐巡记录。")
        decision=next((r for r in data["decisions"] if r["round_idx"]==card["round_idx"] and r["ev_idx"]==card["ev_idx"]),None)
        if not decision or decision["actual_label"]!=card["actual_label"]:
            raise ValueError("原巡与课程不符。")
        puzzle = position(bank, game, card["pov"], decision)
        original = actual(puzzle, decision)
        board = puzzle["board"]
        if records.digest(board)[:20] != card["board_hash"]:
            raise ValueError("原局牌面已变化，停止使用旧讲解，请核对本机原谱。")
        # An action in a shared chi/pon slot must match its precise variant.
        best = max(puzzle["all_legal"], key=lambda opt: opt["q"])
        if best["label"] != card["best_label"]:
            if not decision.get("primary"):
                raise ValueError("未能核对课程的原始推荐，已停止出题。")
            card=dict(card,explain=f'这手实战选择{decision["actual_label"]}，Miai C 更倾向{best["label"]}。'
                      f'两手的策略权重分别是 {decision["miai_prob"]:.2%} 和 {decision["miai_top"]:.2%}。'
                      '结合下方的牌形变化和当巡威胁，检查原来的判断。',
                      tip="比较两手之后的有效牌和危险牌，再说出下一巡准备保留的路线。")
        where = f"{board['round_label']} {board['honba']} 本场" if board["honba"] else board["round_label"]
        start = entry.get("start_time") or card.get("start_time")
        clock = (datetime.fromtimestamp(start, timezone(timedelta(hours=8))).strftime("%m-%d %H:%M 开局")
                 if start else f"{entry['time_str']} 入库")
        puzzle["_course"] = dict(
            key=card["board_hash"], original=original, title=unit["title"], unit=unit["id"],
            source=f"{clock} · {where} · 第 {puzzle['turn']} 巡",
            explain=card["explain"], tip=card["tip"])
        cards.append(puzzle)
    return cards


def attach_transfer(pz, unit):
    """Keep every selection tag server-side until both answers are locked."""
    pz["_course"] = dict(unit=unit["id"], title=unit["title"], guide=unit["guide"])


def _meld_clues(board, seat):
    """Name visible value clues. Dora are bonuses and do not ensure a yaku."""
    winds = {"E": "东", "S": "南", "W": "西", "N": "北"}
    dragons = {"P": "白", "F": "发", "C": "中"}
    wind = board["round_label"][0]
    own = (board.get("seat_winds") or [""] * 4)[seat]
    flags, bonus = [], 0
    for group in board["melds"][seat]:
        tiles = group.get("tiles") or []
        bonus += sum(board.get("dora_tiles", []).count(mjai_to_deaka(t)) + int(t.endswith("r"))
                     for t in tiles)
        if not tiles or group["type"] == "chi":
            continue
        tile = tiles[0]
        name = dragons.get(tile)
        if tile in winds and winds[tile] in (wind, own):
            name = ("连风" if wind == own else "场风" if winds[tile] == wind else "自风") + winds[tile]
        if name:
            flags.append(name + ("杠" if len(tiles) == 4 else "刻"))
    if bonus:
        red = sum(t.endswith("r") for m in board["melds"][seat] for t in m.get("tiles") or ())
        flags.append(f"可见宝牌加 {bonus} 番" + (f"（含 {red} 张赤牌）" if red else ""))
    return "，".join(flags)


def transfer_lesson(pz):
    """Explain observable facts, without attributing a motive to Miai C."""
    meta = pz["_course"]
    return dict(unit=meta["unit"], title=meta["title"], guide=meta["guide"],
                facts=public_facts(pz, meta["unit"]))


def public_facts(pz, unit=None):
    """Shared between a submitted sequential replay and independent exercises."""
    b = pz["board"]
    names = ("自己", "下家", "对家", "上家")
    n = [sum(m["type"] in ("chi", "pon", "kakan", "daiminkan") for m in group)
         for group in b["melds"]]
    facts = []
    for seat in range(4):
        who = names[seat] + ("（庄家）" if seat == b["oya"] else "")
        if b["riichi_declared"][seat]:
            safe = {mjai_to_deaka(move["pai"]) for move in pz["all_legal"]
                    if move["mjai_type"] == "dahai" and seat in (move.get("genbutsu_vs") or ())}
            note = who + "立直"
            if unit in ("guard", "open"):
                note += f"，可切的现物有 {len(safe)} 种"
        elif n[seat]:
            note = f"{who} {n[seat]} 副露"
        elif seat == 0:
            note = who + "门清"
        else:
            continue
        clues = _meld_clues(b, seat)
        facts.append(note + ("，" + clues if clues else ""))
    if unit == "place":
        ranks = b["seat_ranks"]
        rival = ranks.index(7-ranks[0])
        gap = b["scores"][0] - b["scores"][rival]
        diff = ("领先" if gap > 0 else "落后") + f"{names[rival]} {abs(gap):,} 点" if gap else f"与{names[rival]}同点"
        facts.append(f"当前第 {ranks[0]} 位，{diff}，供托 {b['kyotaku']} 根")
    if unit == "threat":
        facts.append("无人立直，副露家是否听牌仍未知")
    return "。".join(facts) + "。" if facts else ""


def _shape(move):
    n, count = move.get("shanten"), move.get("ukeire")
    if type(n) is not int or n < 0 or type(count) is not int:
        return ""
    if n == 0:
        return f"听牌，未见待牌 {count} 枚" + ("，舍牌振听" if move.get("discard_furiten") else "")
    return f"{n} 向听，未见进张 {count} 枚"


def lesson(puzzle, chosen, why):
    meta = puzzle["_course"]
    moves = {m["action_idx"]: m for m in puzzle["all_legal"]}
    best, picked, original = moves[why["best_idx"]], moves[chosen], moves[meta["original"]]
    if chosen == why["best_idx"]:
        feedback = ("这次保留了实战的好判断。" if chosen == meta["original"]
                    else "这次选中了模型首选，已经改掉原局的选择。")
    elif why["grade"] == "ok":
        feedback = "这次是近优选择，和首选差距很小，按当前评分标准也算通过。"
    else:
        feedback = ("这次重复了原局的选择。" if chosen == meta["original"]
                    else "这次和首选仍有差距。")
        if picked.get("pai") == best.get("pai") and {picked["mjai_type"], best["mjai_type"]} == {"reach", "dahai"}:
            feedback += "切牌相同，重新考虑是否现在立直。"
        elif picked["mjai_type"] == best["mjai_type"] == "chi":
            feedback += "吃牌方向对了，换一组手牌去吃，再看剩下的搭子。"
        elif "none" in (picked["mjai_type"], best["mjai_type"]):
            feedback += "先把跳过和鸣牌后的役、速度与退路各算一次。"
    a, b = _shape(picked), _shape(best)
    if a and b:
        if a != b:
            feedback += f"你的选择为 {a}。首选为 {b}。"
        else:
            feedback += f"切后{a}。" if chosen == why["best_idx"] else f"两种选择都是{b}。"
    return dict(title=meta["title"], source=meta["source"], actual=original["label"],
                best=best["label"], feedback=feedback, explain=meta["explain"], tip=meta["tip"])
