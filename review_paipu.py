#!/usr/bin/env python3
"""
喵之一手 · Miai C 2612 牌谱全自动复盘引擎 (review_paipu.py)

支持格式：
  1. 雀魂牌谱 JSON (喵之一手油猴脚本导出)
  2. 天凤牌谱 JSON (tenhou.net/6 格式)
  3. 天凤牌谱 XML / .mjlog (<mjloggm> 格式，支持 gzip 压缩)

特性：
  - 自动识别本家视角，无需手动选人
  - 统一复用喵之一手「操作分 + 运气分」评分体系
  - 为本地服务 `/api/review_all_seats` 提供四家总览与逐局恶手明细

用法：
  python review_paipu.py <牌谱路径> [--seat 0]
"""

from __future__ import annotations

import argparse
import gzip
import json
from copy import copy
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Optional, Tuple

PROJECT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_DIR))

import numpy as np

from board_utils import (
    aggregate_game_luck,
    compute_kyoku_luck,
    compute_macro_play_bonus,
    luck_tag_for,
    seats_by_rank,
)
from move_scoring import (
    REPORT_FIELDS, SCORE_VERSION, DecisionStats, verified_decisions, grade_decision as _grade_decision,
)
from replay_settlement import LEDGER_VERSION, by_seat, normalize_scores
from review_topics import PublicTable, decision_topic
from mahjong_engine import (
    MiaiModel,
    TILE_NAMES_37,
    PlayerView,
    mjai_to_deaka,
    tile136_to_mjai,
)

# =====================================================================
# 1. Tile & Format Normalization (Majsoul + Tenhou JSON + Tenhou .mjlog)
# =====================================================================
Z_MAP = {"1z": "E", "2z": "S", "3z": "W", "4z": "N", "5z": "P", "6z": "F", "7z": "C"}
WIND_CN = ["东", "南", "西", "北"]


def ms_to_mjai(t: str) -> str:
    t = str(t).strip()
    if t in Z_MAP:
        return Z_MAP[t]
    if t == "0m":
        return "5mr"
    if t == "0p":
        return "5pr"
    if t == "0s":
        return "5sr"
    return t


def tenhou_int_to_mjai(n: int) -> str:
    if n == 51:
        return "5mr"
    if n == 52:
        return "5pr"
    if n == 53:
        return "5sr"
    if 11 <= n <= 19:
        return f"{n - 10}m"
    if 21 <= n <= 29:
        return f"{n - 20}p"
    if 31 <= n <= 39:
        return f"{n - 30}s"
    z_names = ["E", "S", "W", "N", "P", "F", "C"]
    if 41 <= n <= 47:
        return z_names[n - 41]
    raise ValueError(f"无效的天凤牌编码 {n}")


def mjai_to_idx37(t: str) -> int:
    return TILE_NAMES_37.index(t)


def tile_rank(t: str) -> int:
    if t in ("5mr", "5pr", "5sr"):
        return 5
    return int(t[0])


def chi_action_idx(pai: str, consumed: List[str]) -> int:
    p = tile_rank(pai)
    cs = sorted(tile_rank(x) for x in consumed)
    if p < cs[0]:
        return 38
    if p > cs[1]:
        return 40
    return 39


def round_label(chang: int, ju: int, ben: int) -> str:
    w = WIND_CN[chang % 4]
    base = f"{w}{ju + 1}局"
    return f"{base}·{ben}本" if ben > 0 else base


def detect_paipu_format(raw_bytes: bytes) -> str:
    """Return 'dojo_mjai', 'majsoul', 'tenhou_json', 'tenhou_xml', or 'unknown'."""
    if raw_bytes[:2] == b"\x1f\x8b":
        try:
            raw_bytes = gzip.decompress(raw_bytes)
        except Exception:
            pass
    txt = raw_bytes.decode("utf-8", errors="ignore").lstrip()
    if txt.startswith("<mjloggm") or ("<INIT " in txt and "<mjloggm" in txt[:300]):
        return "tenhou_xml"
    if txt.startswith("{"):
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict):
                if obj.get("format") == "dojo_mjai" and isinstance(obj.get("rounds"), list):
                    return "dojo_mjai"
                if "rounds" in obj and ("head" in obj or "uuid" in obj):
                    return "majsoul"
                if "log" in obj and isinstance(obj.get("log"), list) and "name" in obj:
                    return "tenhou_json"
        except Exception:
            pass
    return "unknown"


# =====================================================================
# 2. Unified MJAI Event Stream Converters
# =====================================================================
class ReplayIssue(ValueError):
    """A correctable import problem that can be shown without exposing raw data."""


def _check_rule(rule):
    import re
    if isinstance(rule, str):
        rule = {"disp": rule}
    if not isinstance(rule, dict):
        return
    name = str(rule.get("disp", ""))
    if re.search(r"三[人麻]|3[人麻]|3p|sanma", name, re.I):
        raise ReplayIssue("仅支持四麻，无法对三麻评分。")
    if (re.search(r"禁食断|禁止食断|食断无|喰断無|喰いタンなし", name)
            or any(str(rule[k]).lower() in ("0", "false") for k in ("have_shiduan", "haveShiduan") if k in rule)):
        raise ReplayIssue("此牌谱禁止食断，请使用允许食断的标准四麻。")
    if (re.search(r"无赤|無赤|赤(?:無|なし|無し|ナシ|0)|no[- ]?red", name, re.I)
            or any(str(rule[k]).lower() not in ("1", "true") for k in
                   ("aka", "aka51", "aka52", "aka53") if k in rule)
            or any(str(rule[k]) != "3" for k in ("dora_count", "doraCount") if k in rule)):
        raise ReplayIssue("规则不适用，未能确认标准四麻有赤（万筒索各一张）并允许食断，请检查规则与原谱。")


def _seat(value):
    if type(value) is not int or value not in range(4):
        raise ReplayIssue("玩家座位无效，请选择 0 到 3 的座位。")
    return value


def _convert_majsoul(data: dict) -> dict:
    head = data.get("head") or {}
    _check_rule(data.get("rule"))
    _check_rule(head.get("rule"))
    _check_rule(head.get("roomName") or head.get("room_name"))
    mode = (head.get("config") or {}).get("mode") or {}
    if str(mode.get("mode")) in ("11", "12") or head.get("playerCount") == 3:
        raise ReplayIssue("三麻牌谱不适用，请使用标准四麻。")
    from sync_rules import standard_placeholder
    try:
        placeholder = standard_placeholder(data)
    except ValueError as exc:
        raise ReplayIssue(str(exc)) from exc
    if not placeholder:
        for name in ("detail_rule", "detailRule"):
            _check_rule(mode.get(name))
    _check_rule(mode)
    _check_rule(head.get("config"))
    people = by_seat(head.get("players"), ordered=True)
    players = [p.get("nickname") or f"席{i}" for i, p in enumerate(people)]

    # Seat zero is a useful display fallback, but cannot identify a player
    # for cross-game review without a unique match in the player list.
    acc_id = str(head.get("accountId") or head.get("account_id") or "")
    matches = [seat for seat, p in enumerate(people)
               if str(p.get("accountId") or p.get("account_id") or "") == acc_id]
    detected = acc_id.isdecimal() and bool(acc_id.strip("0")) and len(matches) == 1
    pov_seat = matches[0] if detected else 0

    results = by_seat(head.get("finalResults") or head.get("final_results"))
    final = [fr.get("partPoint1", fr.get("part_point1")) for fr in results]
    final_scores = [int(n) for n in final] if None not in final else None

    paishan_list = [
        (a.get("data") or {}).get("paishan", "")
        for a in (data.get("actions") or [])
        if a.get("type") == "RecordNewRound"
    ]
    rounds_out = []
    reported_end = None
    for rd in data.get("rounds") or []:
        ridx = int(rd.get("index", 0))
        if ridx == 0:
            continue
        ps_str = rd.get("paishan") or (paishan_list[len(rounds_out)] if len(rounds_out) < len(paishan_list) else "")
        chang = int(rd.get("chang", 0))
        ju = int(rd.get("ju", 0))
        ben = int(rd.get("ben", 0))
        liqibang = int(rd.get("liqibang", 0))
        scores_start = [int(x) for x in (rd.get("scoresStart") or rd.get("scores_start") or [])]
        if len(scores_start) != 4:
            raise ValueError("雀魂牌谱缺少四家开局点数")
        doras_start = [ms_to_mjai(t) for t in (rd.get("dorasStart") or rd.get("doras_start") or rd.get("doras") or [])]
        init_hands = [[ms_to_mjai(t) for t in h] for h in (rd.get("initialHands") or [])]
        if len(init_hands) != 4:
            raise ValueError("仅支持完整四人雀魂牌谱")
        oya = ju % 4

        first_tsumo = None
        tehais = []
        for s in range(4):
            h = list(init_hands[s])
            if s == oya and len(h) == 14:
                first_tsumo = h.pop()
            tehais.append(h)

        mjai_evs: List[dict] = [{
            "type": "start_kyoku",
            "bakaze": "E" if chang == 0 else ("S" if chang == 1 else "W"),
            "dora_marker": doras_start[0] if doras_start else None,
            "kyoku": ju + 1,
            "honba": ben,
            "kyotaku": liqibang,
            "oya": oya,
            "scores": scores_start,
            "tehais": tehais,
        }]
        if first_tsumo is not None:
            mjai_evs.append({"type": "tsumo", "actor": oya, "pai": first_tsumo})

        hands = [list(h) for h in init_hands]
        pon_melds: List[dict] = [{}, {}, {}, {}]
        emitted_doras = list(doras_start)
        pending_reach = None
        last_discard_seat = None
        first_discard = True
        reported_end = None
        deltas = [0, 0, 0, 0]
        ura_markers: List[str] = []
        hora_info: List[dict] = []

        for ev in rd.get("events") or []:
            et = ev.get("type")
            d = ev.get("data") or {}
            if pending_reach is not None and et != "RecordHule":
                mjai_evs.append({"type": "reach_accepted", "actor": pending_reach})
                pending_reach = None

            if et == "RecordDealTile":
                s = int(d.get("seat", 0))
                tile = ms_to_mjai(d.get("tile", ""))
                nd = [ms_to_mjai(x) for x in (d.get("doras") or [])]
                if len(nd) > len(emitted_doras):
                    for dm in nd[len(emitted_doras):]:
                        mjai_evs.append({"type": "dora", "dora_marker": dm})
                    emitted_doras = nd
                hands[s].append(tile)
                mjai_evs.append({"type": "tsumo", "actor": s, "pai": tile})

            elif et == "RecordDiscardTile":
                s = int(d.get("seat", 0))
                tile = ms_to_mjai(d.get("tile", ""))
                is_liqi = bool(d.get("isLiqi") or d.get("is_liqi") or d.get("isWliqi") or d.get("is_wliqi"))
                if is_liqi:
                    mjai_evs.append({"type": "reach", "actor": s})
                    pending_reach = s
                if tile in hands[s]:
                    hands[s].remove(tile)
                # Mahjong Soul presents the dealer's first discard as tedashi,
                # including a unique 14th tile. Keep that public signal intact.
                mjai_evs.append({"type": "dahai", "actor": s, "pai": tile,
                                 "tsumogiri": bool(d.get("moqie")) and not (first_discard and s == oya)})
                first_discard = False
                nd = [ms_to_mjai(x) for x in (d.get("doras") or [])]
                if len(nd) > len(emitted_doras):
                    for dm in nd[len(emitted_doras):]:
                        mjai_evs.append({"type": "dora", "dora_marker": dm})
                    emitted_doras = nd
                last_discard_seat = s

            elif et == "RecordChiPengGang":
                s = int(d.get("seat", 0))
                op = int(d.get("type", 0))
                tiles = [ms_to_mjai(x) for x in (d.get("tiles") or [])]
                froms = list(d.get("froms") or [])
                pai = None
                target = last_discard_seat if last_discard_seat is not None else ((s + 3) % 4)
                consumed = []
                for t, f in zip(tiles, froms):
                    if f != s and pai is None:
                        pai = t
                        target = int(f)
                    else:
                        consumed.append(t)
                        if t in hands[s]:
                            hands[s].remove(t)
                op_name = {0: "chi", 1: "pon", 2: "daiminkan"}.get(op, "pon")
                if op_name == "pon" and pai is not None:
                    pon_melds[s][mjai_to_deaka(pai)] = [pai] + list(consumed)
                mjai_evs.append({"type": op_name, "actor": s, "target": target, "pai": pai, "consumed": consumed})

            elif et == "RecordAnGangAddGang":
                s = int(d.get("seat", 0))
                op = int(d.get("type", 3))
                tile = ms_to_mjai(d.get("tiles", ""))
                # Kokushi may rob a closed kan under Mahjong Soul rules.
                last_discard_seat = s
                if op == 2:
                    if tile in hands[s]:
                        hands[s].remove(tile)
                    base = mjai_to_deaka(tile)
                    prev_pon = pon_melds[s].pop(base, None)
                    kakan_consumed = prev_pon if (prev_pon and len(prev_pon) == 3) else [base, base, base]
                    mjai_evs.append({"type": "kakan", "actor": s, "pai": tile, "consumed": kakan_consumed})
                else:
                    base = mjai_to_deaka(tile)
                    consumed = []
                    for th in list(hands[s]):
                        if len(consumed) < 4 and mjai_to_deaka(th) == base:
                            consumed.append(th)
                            hands[s].remove(th)
                    while len(consumed) < 4:
                        consumed.append(tile)
                    mjai_evs.append({"type": "ankan", "actor": s, "consumed": consumed})

            elif et == "RecordHule":
                ds = d.get("deltaScores") or d.get("delta_scores") or [0, 0, 0, 0]
                deltas = [int(x) for x in ds]
                if isinstance(d.get("scores"), list) and len(d["scores"]) == 4:
                    reported_end = [int(x) for x in d["scores"]]
                for hu in d.get("hules") or []:
                    w = int(hu.get("seat", 0))
                    zimo = bool(hu.get("zimo"))
                    if not zimo and last_discard_seat is None:
                        raise ValueError("雀魂牌谱缺少荣和的放铳座位")
                    target = w if zimo else last_discard_seat
                    li = [ms_to_mjai(x) for x in (hu.get("liDoras") or hu.get("li_doras") or [])]
                    if li:
                        ura_markers = li
                    hora_info.append({"actor": w, "target": target, "deltas": deltas})
                    mjai_evs.append({"type": "hora", "actor": w, "target": target, "deltas": deltas, "ura_markers": li})

            elif et == "RecordNoTile":
                tot_ds = [0, 0, 0, 0]
                for sc in d.get("scores") or []:
                    ds = sc.get("deltaScores") or sc.get("delta_scores")
                    if ds and len(ds) >= 4:
                        for i in range(4):
                            tot_ds[i] += int(ds[i])
                deltas = tot_ds
                mjai_evs.append({"type": "ryukyoku", "deltas": deltas})

            elif et == "RecordLiuJu":
                mjai_evs.append({"type": "ryukyoku", "deltas": [0, 0, 0, 0]})

        mjai_evs.append({"type": "end_kyoku"})
        rounds_out.append({
            "idx": ridx,
            "label": round_label(chang, ju, ben),
            "chang": chang,
            "ju": ju,
            "ben": ben,
            "liqibang": liqibang,
            "oya": oya,
            "scores_start": scores_start,
            "dora_markers": emitted_doras,
            "ura_markers": ura_markers,
            "deltas": deltas,
            "hora_info": hora_info,
            "paishan": ps_str,
            "round_wind": chang,
            "honba": ben,
            "kyotaku": liqibang,
            "events": mjai_evs,
        })

    return {
        "source": "雀魂",
        "room": head.get("roomName") or head.get("room_name") or "雀魂四麻",
        "players": players,
        "pov_seat": pov_seat,
        "seat_detected": detected,
        "final_scores": final_scores if final_scores is not None else reported_end,
        "rounds": rounds_out,
    }


def _decode_tenhou_meld(m: int, actor: int) -> Tuple[str, int, str, List[str]]:
    from_who = m & 3
    target = (actor + from_who) % 4
    if m & (1 << 2):
        t = (m >> 10) & 63
        r = t % 3
        t //= 3
        t = (t // 7) * 9 + (t % 7)
        base = t * 4
        offs = [(m >> 3) & 3, (m >> 5) & 3, (m >> 7) & 3]
        tids = [base + 4 * i + offs[i] for i in range(3)]
        pai = tile136_to_mjai(tids[r])
        consumed = [tile136_to_mjai(tids[i]) for i in range(3) if i != r]
        return "chi", target, pai, consumed
    if m & (1 << 3):
        unused = (m >> 5) & 3
        t = (m >> 9) & 127
        r = t % 3
        t //= 3
        tids = [t * 4 + i for i in range(4) if i != unused]
        pai = tile136_to_mjai(tids[r])
        consumed = [tile136_to_mjai(tids[i]) for i in range(3) if i != r]
        return "pon", target, pai, consumed
    if m & (1 << 4):
        added = (m >> 5) & 3
        t = ((m >> 9) & 127) // 3
        pai = tile136_to_mjai(t * 4 + added)
        consumed = [tile136_to_mjai(t * 4 + i) for i in range(4) if i != added]
        return "kakan", actor, pai, consumed
    t = (m >> 8) & 255
    tile_base = (t // 4) * 4
    tids = [tile_base + i for i in range(4)]
    if from_who == 0:
        return "ankan", actor, tile136_to_mjai(t), [tile136_to_mjai(x) for x in tids]
    pai = tile136_to_mjai(t)
    consumed = [tile136_to_mjai(x) for x in tids if x != t]
    return "daiminkan", target, pai, consumed


def _convert_tenhou_xml(raw_bytes: bytes) -> dict:
    if raw_bytes[:2] == b"\x1f\x8b":
        raw_bytes = gzip.decompress(raw_bytes)
    try:
        root = ET.fromstring(raw_bytes.decode("utf-8"))
    except (ET.ParseError, UnicodeError) as exc:
        raise ReplayIssue("天凤 XML 不完整或编码无效，请重新下载。") from exc
    players = ["席0", "席1", "席2", "席3"]
    un = root.find("UN")
    if un is not None:
        for i in range(4):
            nv = un.attrib.get(f"n{i}")
            if nv:
                players[i] = urllib.parse.unquote(nv)

    go = root.find("GO")
    room = "天凤四麻"
    if go is not None and "type" in go.attrib:
        # Tenhou GO.type bit 3 denotes East-South, not East only.
        # https://blog.kobalab.net/entry/20170225/1488036549
        game_type = int(go.attrib["type"])
        if game_type & 0x10:
            raise ValueError("只支持四人麻将牌谱")
        if game_type & 0x06:
            raise ReplayIssue("天凤无赤或禁食断规则不适用，未按有赤四麻评分。")
        room += " · 半庄" if game_type & 0x08 else " · 东风"
    rounds_out = []
    final_scores = None
    cur_rd = None
    ridx = 0
    last_draw_id = [None, None, None, None]

    for elem in root:
        tag = elem.tag
        if tag == "INIT":
            if cur_rd is not None:
                cur_rd["events"].append({"type": "end_kyoku"})
                rounds_out.append(cur_rd)
            ridx += 1
            seed_parts = [int(x) for x in elem.attrib["seed"].split(",")]
            kyoku_raw, ben, liqibang = seed_parts[0], seed_parts[1], seed_parts[2]
            if len(seed_parts) < 6 or seed_parts[5] not in range(136):
                raise ReplayIssue("天凤牌谱缺少有效宝牌指示牌，请重新下载原谱。")
            dora_m = tile136_to_mjai(seed_parts[5])
            chang, ju = kyoku_raw // 4, kyoku_raw % 4
            oya = int(elem.attrib["oya"])
            scores_start = [int(x) * 100 for x in elem.attrib["ten"].split(",")]
            tehais = [[tile136_to_mjai(int(x)) for x in elem.attrib[f"hai{i}"].split(",") if x] for i in range(4)]
            cur_rd = {
                "idx": ridx,
                "label": round_label(chang, ju, ben),
                "chang": chang,
                "ju": ju,
                "ben": ben,
                "liqibang": liqibang,
                "oya": oya,
                "scores_start": scores_start,
                "dora_markers": [dora_m],
                "ura_markers": [],
                "deltas": [0, 0, 0, 0],
                "hora_info": [],
                "events": [{
                    "type": "start_kyoku",
                    "bakaze": "E" if chang == 0 else ("S" if chang == 1 else "W"),
                    "dora_marker": dora_m,
                    "kyoku": ju + 1,
                    "honba": ben,
                    "kyotaku": liqibang,
                    "oya": oya,
                    "scores": scores_start,
                    "tehais": tehais,
                }],
            }
            last_draw_id = [None, None, None, None]

        elif cur_rd is None:
            continue

        elif len(tag) >= 2 and tag[0] in "TUVW" and tag[1:].isdigit():
            s = "TUVW".index(tag[0])
            last_draw_id[s] = int(tag[1:])
            pai = tile136_to_mjai(last_draw_id[s])
            cur_rd["events"].append({"type": "tsumo", "actor": s, "pai": pai})

        elif len(tag) >= 2 and tag[0] in "DEFG" and tag[1:].isdigit():
            s = "DEFG".index(tag[0])
            # Distinct physical copies can share a face, including non-red fives.
            tile_id = int(tag[1:])
            pai = tile136_to_mjai(tile_id)
            tsumogiri = tile_id == last_draw_id[s]
            last_draw_id[s] = None
            cur_rd["events"].append({"type": "dahai", "actor": s, "pai": pai, "tsumogiri": tsumogiri})

        elif tag == "N":
            s = int(elem.attrib["who"])
            m = int(elem.attrib["m"])
            op, target, pai, consumed = _decode_tenhou_meld(m, s)
            ev = {"type": op, "actor": s, "consumed": consumed}
            if op in ("chi", "pon", "daiminkan"):
                ev["target"] = target
                ev["pai"] = pai
            elif op == "kakan":
                ev["pai"] = pai
            cur_rd["events"].append(ev)

        elif tag == "DORA":
            dm = tile136_to_mjai(int(elem.attrib["hai"]))
            cur_rd["dora_markers"].append(dm)
            cur_rd["events"].append({"type": "dora", "dora_marker": dm})

        elif tag == "REACH":
            s = int(elem.attrib["who"])
            step = int(elem.attrib["step"])
            cur_rd["events"].append({"type": "reach" if step == 1 else "reach_accepted", "actor": s})

        elif tag == "AGARI":
            w = int(elem.attrib["who"])
            from_w = int(elem.attrib["fromWho"])
            sc = [int(x) for x in elem.attrib["sc"].split(",")]
            deltas = [sc[i * 2 + 1] * 100 for i in range(4)]
            cur_rd["deltas"] = [cur_rd["deltas"][i] + deltas[i] for i in range(4)]
            ura = [tile136_to_mjai(int(x)) for x in elem.attrib.get("doraHaiUra", "").split(",") if x]
            if ura:
                cur_rd["ura_markers"] = ura
            cur_rd["hora_info"].append({"actor": w, "target": from_w, "deltas": deltas})
            cur_rd["events"].append({"type": "hora", "actor": w, "target": from_w, "deltas": deltas, "ura_markers": ura})
            if "owari" in elem.attrib:
                ow = [float(x) for x in elem.attrib["owari"].split(",")]
                final_scores = [int(ow[i * 2] * 100) for i in range(4)]

        elif tag == "RYUUKYOKU":
            sc = [int(x) for x in elem.attrib.get("sc", "0,0,0,0,0,0,0,0").split(",")]
            deltas = [sc[i * 2 + 1] * 100 for i in range(4)] if len(sc) >= 8 else [0, 0, 0, 0]
            cur_rd["deltas"] = deltas
            cur_rd["events"].append({"type": "ryukyoku", "deltas": deltas})
            if "owari" in elem.attrib:
                ow = [float(x) for x in elem.attrib["owari"].split(",")]
                final_scores = [int(ow[i * 2] * 100) for i in range(4)]

    if cur_rd is not None:
        cur_rd["events"].append({"type": "end_kyoku"})
        rounds_out.append(cur_rd)

    return {
        "source": "天凤",
        "room": room,
        "players": players,
        "pov_seat": 0,
        "seat_detected": False,
        "rule_unknown": go is None or "type" not in go.attrib,
        "final_scores": final_scores,
        "rounds": rounds_out,
    }


def _tenhou_meld(token: str, actor: int) -> dict:
    """In /6 notation the letter precedes the called tile (or the added tile for kakan)."""
    m = re.fullmatch(r"((?:[0-9]{2})*)([cpmak])((?:[0-9]{2})+)", token)
    if not m:
        raise ValueError("天凤牌谱的鸣牌格式无效")
    left, marker, right = m.groups()
    ix = len(left) // 2
    tiles = [tenhou_int_to_mjai(int(t)) for t in re.findall("..", left + right)]
    if len(tiles) != (3 if marker in "cp" else 4):
        raise ValueError("天凤牌谱的鸣牌张数无效")
    kinds = {"c": "chi", "p": "pon", "m": "daiminkan", "a": "ankan", "k": "kakan"}
    ev = {"type": kinds[marker], "actor": actor, "consumed": tiles}
    normal = [mjai_to_deaka(t) for t in tiles]
    if marker == "c":
        if ix or any(len(t) != 2 or t[-1] != normal[0][-1] for t in normal):
            raise ValueError("天凤牌谱的吃牌花色无效")
        first, middle, last = sorted(int(t[0]) for t in normal)
        if not first + 1 == middle == last - 1:
            raise ValueError("天凤牌谱的吃牌组合无效")
    elif len(set(normal)) != 1:
        raise ValueError("天凤牌谱的碰杠组合无效")
    if marker != "a":
        ev["pai"] = tiles.pop(ix)
    if marker in "cpm":
        # Across occupies slot 1. A lower player's tile is rotated on the far right.
        offsets = {0: -1, 1: 2, len(tiles): 1}
        if ix not in offsets:
            raise ValueError("天凤牌谱的鸣牌来源无效")
        ev["target"] = (actor + offsets[ix]) % 4
    return ev


def _tenhou_turns(actor: int, draws: list, discards: list) -> list:
    """Pair every take with its own discard before merging the four streams."""
    turns = []
    if not isinstance(draws, list) or not isinstance(discards, list) or len(draws) > 100:
        raise ValueError("天凤牌谱的摸打记录无效")
    pos = 0
    for value in draws:
        if isinstance(value, str) and not value.isdecimal():
            take = _tenhou_meld(value, actor)
            if take["type"] not in ("chi", "pon", "daiminkan"):
                raise ValueError("天凤牌谱的摸牌栏含无效杠牌")
        else:
            take = {"type": "tsumo", "actor": actor, "pai": tenhou_int_to_mjai(int(value))}
        turn = [take]
        turns.append(turn)
        if take["type"] == "daiminkan":
            # Tenhou encodes an empty discard slot before the replacement draw.
            if pos < len(discards) and discards[pos] in (0, "0"):
                pos += 1
            continue
        if pos == len(discards):
            continue  # Tsumo win or abortive draw.
        token = str(discards[pos])
        pos += 1
        if "k" in token or "a" in token:
            kan = _tenhou_meld(token, actor)
            if kan["type"] not in ("kakan", "ankan"):
                raise ValueError("天凤牌谱的弃牌栏含无效杠牌")
            turn.append(kan)
            continue
        if token.startswith("r"):
            turn.append({"type": "reach", "actor": actor})
            token = token[1:]
        tsumogiri = token == "60"
        if tsumogiri and take["type"] != "tsumo":
            raise ValueError("鸣牌后不能摸切")
        tile = take["pai"] if tsumogiri else tenhou_int_to_mjai(int(token))
        turn.append({"type": "dahai", "actor": actor, "pai": tile, "tsumogiri": tsumogiri})
    if pos != len(discards):
        raise ValueError("天凤牌谱中有多余的弃牌记录")
    return turns


def _tenhou_actions(entry: list, oya: int, doras: list, result: list) -> list:
    """Find a complete chronology, including identical discards before a later call."""
    turns = [_tenhou_turns(s, entry[5 + 3*s], entry[6 + 3*s]) for s in range(4)]
    sizes = tuple(map(len, turns))
    if not any(sizes) or sum(sizes) > 120:
        raise ValueError("天凤牌谱的总巡数无效")
    # The terminal actor disambiguates two otherwise complete orderings.
    terminal = None
    if result[0] == "和了":
        if len(result) < 3 or len(result) % 2 == 0 or len(result[2]) < 2:
            raise ValueError("天凤牌谱缺少和牌信息")
        terminal = int(result[2][1])
    failed = set()

    def order(actor, pos):
        key = (actor, pos)
        if key in failed or pos[actor] == sizes[actor]:
            return None
        if len(failed) > 4096:
            raise ValueError("天凤牌谱的鸣牌顺序无法确定")
        turn = turns[actor][pos[actor]]
        after = list(pos)
        after[actor] += 1
        after = tuple(after)
        last = turn[-1]
        if after == sizes:
            if terminal is not None and actor != terminal:
                return None
            return [turn]
        options = []
        if last["type"] == "dahai":
            for seat in range(4):
                if seat == actor or after[seat] == sizes[seat]:
                    continue
                take = turns[seat][after[seat]][0]
                if take.get("target") == actor and take["pai"] == last["pai"]:
                    options.append(seat)
            # A later discard may be the real target. Try the ordinary draw too.
            nxt = (actor + 1) % 4
        elif last["type"] in ("ankan", "kakan", "daiminkan"):
            nxt = actor
        else:
            return None
        if after[nxt] < sizes[nxt] and turns[nxt][after[nxt]][0]["type"] == "tsumo":
            options.append(nxt)
        for seat in options:
            tail = order(seat, after)
            if tail is not None:
                return [turn, *tail]
        failed.add(key)
        return None

    ordered = order(oya, (0, 0, 0, 0))
    if not ordered or ordered[0][0]["type"] != "tsumo":
        raise ValueError("天凤牌谱的摸打与鸣牌来源不一致，无法还原完整牌局")
    actions = []
    markers = iter(doras[1:])
    previous = ""
    for i, turn in enumerate(ordered):
        # Closed kan reveals before the replacement draw. An open kan reveals
        # at the next discard. A robbed kan has no subsequent draw or marker.
        delayed = previous in ("daiminkan", "kakan")
        if previous == "ankan" or (delayed and len(turn) > 1):
            marker = next(markers, None)
            if marker is not None:
                if delayed:
                    # A post-kan discard is chosen before the marker is visible.
                    # Keep the reaction window open across the dora event.
                    turn.append({"type": "dora", "dora_marker": marker})
                else:
                    turn.insert(0, {"type": "dora", "dora_marker": marker})
        actions.extend(turn)
        last_move = turn[-2] if turn[-1]["type"] == "dora" else turn[-1]
        if (any(event["type"] == "reach" for event in turn)
                and (i + 1 < len(ordered) or result[0] != "和了")):
            actions.append({"type": "reach_accepted", "actor": last_move["actor"]})
        previous = last_move["type"]
    return actions


def _length_label(text: str) -> str:
    text = re.sub(r"[\s·・]", "", str(text)).replace("東", "东").replace("風", "风")
    if re.search(r"半[庄荘]|东南|四[人麻]南|南[喰食赤]|の間南|之间南|^南$", text):
        return "半庄"
    if re.search(r"东风|四[人麻]东|东[喰食赤]|の間东|之间东|^东$", text):
        return "东风"
    return ""


def _convert_tenhou_json(data: dict) -> dict:
    players = data.get("name")
    log = data.get("log")
    if not isinstance(players, list) or len(players) != 4:
        raise ValueError("只支持四人麻将牌谱")
    if not isinstance(log, list) or not 1 <= len(log) <= 100:
        raise ValueError("牌谱缺少有效的小局")
    rule = data.get("rule")
    _check_rule(rule)
    disp = str(rule.get("disp", "") if isinstance(rule, dict) else rule or "")
    room_name = next((cn + "之间" for cn, jp in (("王座", "王座"), ("玉", "玉"), ("金", "金"),
                         ("银", "銀"), ("铜", "銅")) if jp + "の間" in disp or cn + "之间" in disp), "")
    origin = data.get("dojo_majsoul")
    tenhou = data.get("dojo_tenhou")
    if isinstance(tenhou, dict) and isinstance(origin, dict):
        raise ValueError("牌谱同时指定了两种来源")
    is_majsoul = not isinstance(tenhou, dict) and (
        isinstance(origin, dict) or bool(room_name or data.get("_ms_uuid")))
    if not isinstance(origin, dict):
        origin = tenhou if isinstance(tenhou, dict) else {}
    viewpoint = origin.get("seat", data.get("_target_actor"))
    pov = _seat(viewpoint) if viewpoint is not None else 0
    if pov not in range(4):
        raise ValueError("牌谱视角无效")
    title = data.get("title") or ""
    if isinstance(title, list):
        title = title[0] if title else ""
    room = (str(origin.get("room") or room_name or "雀魂四麻") if is_majsoul
            else str(origin.get("room") or title or "天凤四麻"))
    length = _length_label(disp)
    if length and not _length_label(room):
        room += " · " + length

    rounds_out = []
    for ridx, entry in enumerate(log, 1):
        if (not isinstance(entry, list) or len(entry) < 17
                or any(not isinstance(part, list) for part in entry[:17])
                or len(entry[0]) != 3 or len(entry[1]) != 4
                or not 1 <= len(entry[2]) <= 5 or len(entry[3]) > 5
                or any(len(entry[4 + 3*s]) != 13 for s in range(4))):
            raise ValueError(f"第 {ridx} 局缺少完整四人起手记录")
        kyoku_raw, ben, liqibang = map(int, entry[0][:3])
        chang, ju = divmod(kyoku_raw, 4)
        oya = ju
        scores_start = [int(x) for x in entry[1]]
        doras = [tenhou_int_to_mjai(int(x)) for x in entry[2]]
        uras = [tenhou_int_to_mjai(int(x)) for x in (entry[3] or [])]
        tehais = [[tenhou_int_to_mjai(int(x)) for x in entry[4 + s * 3]] for s in range(4)]
        result = entry[16]
        if not result or chang not in range(4):
            raise ValueError(f"第 {ridx} 局缺少有效局况或结算")

        mjai_evs: List[dict] = [{
            "type": "start_kyoku",
            "bakaze": "ESWN"[chang],
            "dora_marker": doras[0],
            "kyoku": ju + 1,
            "honba": ben,
            "kyotaku": liqibang,
            "oya": oya,
            "scores": scores_start,
            "tehais": tehais,
        }]
        mjai_evs.extend(_tenhou_actions(entry, oya, doras, result))
        if is_majsoul:
            first = next((e for e in mjai_evs if e["type"] == "dahai"), None)
            if first is not None and first["actor"] == oya:
                first["tsumogiri"] = False

        deltas = [0, 0, 0, 0]
        hora_info = []
        if result[0] == "和了":
            for j in range(1, len(result), 2):
                ds = [int(x) for x in result[j]]
                info = result[j + 1]
                if len(ds) != 4 or len(info) < 2:
                    raise ValueError("和牌结算数据不完整")
                w, tgt = int(info[0]), int(info[1])
                if w not in range(4) or tgt not in range(4):
                    raise ValueError("和牌结算座位无效")
                deltas = [deltas[i] + ds[i] for i in range(4)]
                hora_info.append({"actor": w, "target": tgt, "deltas": ds})
                mjai_evs.append({"type": "hora", "actor": w, "target": tgt, "deltas": ds, "ura_markers": uras})
        elif len(result) >= 2 and isinstance(result[1], list):
            deltas = [int(x) for x in result[1]]
            if len(deltas) != 4:
                raise ValueError("流局结算数据不完整")
            mjai_evs.append({"type": "ryukyoku", "deltas": deltas})
        else:
            mjai_evs.append({"type": "ryukyoku", "deltas": deltas})

        mjai_evs.append({"type": "end_kyoku"})
        rounds_out.append({
            "idx": ridx,
            "label": round_label(chang, ju, ben),
            "chang": chang,
            "ju": ju,
            "ben": ben,
            "liqibang": liqibang,
            "oya": oya,
            "scores_start": scores_start,
            "dora_markers": doras,
            "ura_markers": uras,
            "deltas": deltas,
            "hora_info": hora_info,
            "events": mjai_evs,
        })

    # Tenhou exports can express raw points in hundreds. Mahjong Soul uses
    # full points and includes the final riichi-stick settlement in sc.
    sc = data.get("sc")
    final_scores = None
    if isinstance(sc, list) and len(sc) == 8:
        points = [int(sc[i]) for i in range(0, 8, 2)]
        unit = 100 if 0 < sum(points) < 2000 else 1
        final_scores = [v * unit for v in points]
    return {
        "source": "雀魂" if is_majsoul else "天凤",
        "room": room,
        "game_mode": "4p-red-east" if (length or _length_label(room)) == "东风" else "4p-red-half",
        "players": players,
        "pov_seat": pov,
        "seat_detected": viewpoint is not None and origin.get("seat_detected", True) is True,
        "final_scores": final_scores,
        "rounds": rounds_out,
    }


def _dojo_start(rd: dict) -> dict:
    """Reconcile old round-level fields and MJAI once, before scoring or replay."""
    start = dict(rd["events"][0])

    def number(name, *values, maximum=255, default=0):
        # Zero is explicit. Do not let a malformed or conflicting field
        # silently fall back to another source (especially for deposits).
        parsed = set()
        for value in values:
            if value is None:
                continue
            if isinstance(value, str) and value.isdecimal():
                value = int(value)
            if type(value) is not int or not 0 <= value <= maximum:
                raise ValueError(f"本机牌谱的 {name} 无效")
            parsed.add(value)
        if len(parsed) > 1:
            raise ValueError(f"本机牌谱的 {name} 不一致")
        return next(iter(parsed), default)

    winds = ("E", "S", "W", "N")

    def wind(value):
        return winds.index(value) if value in winds else value

    chang = number("chang/round_wind/bakaze", rd.get("chang"), wind(rd.get("round_wind")),
                   wind(start.get("bakaze")), maximum=3)
    oya = number("oya", rd.get("oya"), start.get("oya"), maximum=3, default=None)
    kyoku = number("kyoku", start.get("kyoku"), maximum=4, default=None)
    ju = number("ju/kyoku", rd.get("ju"), kyoku - 1 if kyoku is not None else None,
                maximum=3, default=oya or 0)
    start.update(
        bakaze=winds[chang], kyoku=ju + 1, oya=ju if oya is None else oya,
        honba=number("ben/honba", rd.get("ben"), rd.get("honba"), start.get("honba")),
        kyotaku=number("liqibang/kyotaku", rd.get("liqibang"), rd.get("kyotaku"), start.get("kyotaku")),
    )
    # A partial legacy header can also leave scores and the opening
    # indicator on the round. Supply them to the masked PlayerView too.
    opening_points = None
    for scores in (rd.get("scores_start"), start.get("scores")):
        if scores is None:
            continue
        if not isinstance(scores, list) or any(
            type(x) is not int and not (isinstance(x, str) and re.fullmatch(r"-?[0-9]+", x))
            for x in scores
        ):
            raise ValueError("本机牌谱的开局点数无效")
        points = [int(x) for x in scores]
        if opening_points is not None and points != opening_points:
            raise ValueError("本机牌谱的开局点数不一致")
        opening_points = points
    if opening_points is not None:
        start["scores"] = opening_points
    if start.get("dora_marker") is None and rd.get("dora_markers"):
        start["dora_marker"] = rd["dora_markers"][0]
    return start


def _convert_dojo_mjai(data: dict) -> dict:
    if data.get("game_mode") not in (None, "4p-red-east", "4p-red-half"):
        raise ReplayIssue("本机牌谱需使用有赤四麻东风或半庄。")
    players = list(data.get("players") or ["席0", "席1", "席2", "席3"])
    while len(players) < 4:
        players.append(f"席{len(players)}")
    rounds_out = []
    for i, rd in enumerate(data.get("rounds") or [], 1):
        events = rd.get("events") if isinstance(rd, dict) else None
        if not isinstance(events, list) or not events or not isinstance(events[0], dict) or (
                events[0].get("type") != "start_kyoku"):
            raise ValueError(f"本机牌谱第 {i} 局缺少 start_kyoku")
        if any(not isinstance(ev, dict) or not isinstance(ev.get("type"), str) for ev in events):
            raise ValueError(f"本机牌谱第 {i} 局的事件格式无效")
        sk = _dojo_start(rd)
        evs = [sk, *events[1:]]
        chang, ju, ben = "ESWN".index(sk["bakaze"]), sk["kyoku"] - 1, sk["honba"]
        deltas = rd.get("deltas")
        if deltas is None:
            # Older saves may carry each transfer only on the MJAI result.
            deltas = [0] * 4
            for event in evs:
                if event.get("type") in ("hora", "ryukyoku") and event.get("deltas"):
                    deltas = [a + int(b) for a, b in zip(deltas, event["deltas"], strict=True)]
        rounds_out.append({
            "idx": int(rd.get("idx", i)),
            "label": str(rd.get("label") or round_label(chang, ju, ben)),
            "chang": chang,
            "ju": ju,
            "ben": ben,
            "liqibang": sk["kyotaku"],
            "oya": sk["oya"],
            "scores_start": list(sk.get("scores") or []),
            "dora_markers": list(rd.get("dora_markers") or ([sk["dora_marker"]] if sk.get("dora_marker") else [])),
            "ura_markers": list(rd.get("ura_markers") or []),
            "deltas": [int(x) for x in deltas],
            "hora_info": list(rd.get("hora_info") or []),
            "events": evs,
        })
    final_scores = [int(x) for x in data["final_scores"]] if data.get("final_scores") else None
    return {
        "source": "dojo",
        "room": str(data.get("room") or "喵之一手实战"),
        "ruleset": "mjsoul" if data.get("ruleset") == "mjsoul" else "tenhou",
        "game_mode": data.get("game_mode"),
        "players": players[:4],
        "pov_seat": _seat(data.get("pov_seat", 0)),
        **({"seat_detected": False} if "pov_seat" not in data else {}),
        "final_scores": final_scores,
        "rounds": rounds_out,
    }


def load_paipu_bytes(raw_bytes: bytes) -> dict:
    if raw_bytes[:2] == b"\x1f\x8b":
        raw_bytes = gzip.decompress(raw_bytes)
    raw_bytes = raw_bytes.removeprefix(b"\xef\xbb\xbf")
    fmt = detect_paipu_format(raw_bytes)
    if fmt == "dojo_mjai":
        game = _convert_dojo_mjai(json.loads(raw_bytes))
    elif fmt == "majsoul":
        game = _convert_majsoul(json.loads(raw_bytes))
    elif fmt == "tenhou_json":
        game = _convert_tenhou_json(json.loads(raw_bytes))
    elif fmt == "tenhou_xml":
        game = _convert_tenhou_xml(raw_bytes)
    else:
        raise ValueError("不支持的牌谱格式（支持雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml / 喵之一手 MJAI）")
    game.setdefault("ruleset", "mjsoul" if game["source"] == "雀魂" else "tenhou")
    if game.get("game_mode") not in ("4p-red-east", "4p-red-half"):
        game["game_mode"] = "4p-red-east" if _length_label(game["room"]) == "东风" else "4p-red-half"
    # Keep incomplete event streams available for position reconstruction.
    # Reporting a final placement for them requires a known settlement.
    if game["rounds"] and game["final_scores"] is None and not any(
            e["type"] in ("hora", "ryukyoku") for e in game["rounds"][-1]["events"]):
        return game
    return normalize_scores(game)


# =====================================================================
# 3. Miai C 2612 Evaluation + Exact 喵之一手 Play Score & Luck Score
# =====================================================================
def reaction_marker(events, at):
    """Return the indicator unveiled *by* an open/added kan discard.

    The replay index remains the discard boundary. Only fold a single
    unambiguous indicator from the same actor's rinshan into that response.
    In particular, never borrow a later draw's marker or a closed kan's.
    """
    if not 3 <= at < len(events) or events[at].get("type") != "dora":
        return None
    kan, draw, cut = events[at-3:at]
    seat = kan.get("actor")
    if (kan.get("type") not in ("daiminkan", "kakan")
            or draw.get("type") != "tsumo" or cut.get("type") != "dahai"
            or type(seat) is not int or seat not in range(4)
            or draw.get("actor") != seat or cut.get("actor") != seat
            or events[at].get("dora_marker") not in TILE_NAMES_37
            or at + 1 < len(events) and events[at+1].get("type") == "dora"):
        return None
    return events[at]


def _seat_positions(evs: list, encoded: list, pov: int, game_mode: Optional[str]):
    """Build private, time-bounded requests and the corresponding actual moves."""
    state = PlayerView(pov, quick_eval=False)
    table = PublicTable(pov, game_mode)
    state.update(json.dumps({"type": "start_game", "id": pov}))

    turn = 0
    skip_next_tsumo_turn = False
    positions = []
    moves = []

    def record(actual_idx, kind, event_index, move=None, markers=()):
        # The bridge reads only the copied event prefix. Keep later draws
        # and decisions out of this seat's evaluation, even in a batch.
        view = copy(state)
        view.events = state.events.copy()
        # The projector emits the reaction at the discard. For a verified
        # reveal, its marker already precedes the discard in this private
        # stream. An ambiguous reveal is preserved only in the later history.
        view.game_mode=game_mode
        view.review_prefix=True
        view.decision_end=len(view.events)
        view.events.extend(json.dumps(m,separators=(",",":")) for m in markers if m["type"]=="dora")
        positions.append((view, pov, "konten"))
        # Freeze only public flags now. The hand may be over when the
        # batch of legal options comes back from Miai C.
        moves.append((actual_idx, max(1, turn), kind, event_index, move,
                      table.pressure, table.avoid_four))

    for idx_e, ev in enumerate(evs):
        table.observe(ev)
        et = ev["type"]
        actor = ev.get("actor", -1)
        ev_json = encoded[idx_e]
        if et == "dora" and reaction_marker(evs, idx_e):
            continue  # folded into the previous discard, never process twice
        reveal = et == "dahai" and reaction_marker(evs, idx_e + 1)
        if et == "tsumo" and actor == pov:
            if not skip_next_tsumo_turn:
                turn += 1
            skip_next_tsumo_turn = False
        elif et == "reach" and actor == pov:
            # The next discard belongs to the same decision.
            if idx_e + 1 < len(evs):
                nxt = evs[idx_e + 1]
                if nxt["type"] == "dahai" and nxt["actor"] == pov:
                    record(100 + mjai_to_idx37(nxt["pai"]), "reach", idx_e, nxt)
        elif et == "dahai" and actor == pov:
            if not state._declaring:
                record(mjai_to_idx37(ev["pai"]), "dahai", idx_e, ev)
            # The author's choice ends at the draw. Reveal only after
            # recording it, so later prefixes match the live event stream.
            if reveal:
                state.update(encoded[idx_e + 1])
        elif et in ("dahai", "kakan", "ankan") and actor != pov:
            if reveal:
                state.update(encoded[idx_e + 1])
            state.update_events([ev_json], encode_last=True)
            # Include possible chankan even when the discard-only native
            # mask is absent. Forced passes are removed by grade_decision.
            if et != "dahai" or (state.cached_mask is not None and int(np.sum(state.cached_mask)) > 1):
                react_idx = 45
                trumped = False
                # Scan immediate reactions (skipping dora/reach_accepted markers,
                # and checking ALL consecutive hora events for Double/Triple Ron)
                k = idx_e + 1
                while k < len(evs) and evs[k]["type"] in ("dora", "reach_accepted"):
                    k += 1
                # A delayed marker accompanies the discard for everyone
                # responding to it. A kan itself can first be robbed.
                markers = evs[idx_e + 1:k] if et == "dahai" and not reveal else ()
                nxt = None
                if k < len(evs):
                    nxt = evs[k]
                    nt = nxt["type"]
                    if nt == "hora":
                        hora_actors = set()
                        while k < len(evs) and evs[k]["type"] == "hora":
                            hora_actors.add(evs[k].get("actor"))
                            k += 1
                        if pov in hora_actors:
                            react_idx = 43
                        elif not (state.cached_mask is not None and state.cached_mask[43]):
                            # Another player Ron'd, trumping pov's chi/pon/kan opportunity
                            trumped = True
                    elif nxt.get("actor") == pov:
                        if nt == "chi":
                            react_idx = chi_action_idx(nxt["pai"], nxt["consumed"])
                        elif nt == "pon":
                            react_idx = 41
                        elif nt == "daiminkan":
                            react_idx = 42
                    elif nt in ("pon", "daiminkan") and not (state.cached_mask is not None and state.cached_mask[43]):
                        # Another player Pon/Daiminkan'd, trumping pov's chi opportunity
                        trumped = True
                if not trumped:
                    record(react_idx, "hora" if react_idx == 43 else "call",
                           idx_e + 1, nxt, markers)
            continue
        elif et in ("chi", "pon") and actor == pov:
            turn += 1
        elif et in ("ankan", "kakan") and actor == pov:
            record(42, "kan", idx_e, ev)
            skip_next_tsumo_turn = True
        elif et == "hora" and actor == pov and ev.get("target") == pov:
            record(43, "hora", idx_e)
        elif et == "ryukyoku" and idx_e > 0:
            # Only nine terminals can be declared immediately after a draw.
            prev = evs[idx_e - 1]
            if prev["type"] == "tsumo" and prev.get("actor") == pov and turn == 1:
                record(44, "kyushu", idx_e)
        state.update(ev_json)

    return positions, moves


def _round_decisions(rd: dict, seats, model: MiaiModel, game_mode: Optional[str]) -> dict:
    """Batch one hand at a time. Only the serialized input log is shared."""
    evs = rd["events"]
    encoded = [json.dumps(ev, separators=(",", ":")) for ev in evs]
    positions, moves = [], []
    decisions = {seat: [] for seat in seats}
    for pov in seats:
        views, actions = _seat_positions(evs, encoded, pov, game_mode)
        positions.extend(views)
        moves.extend(actions)

    if not positions:
        return decisions
    # A seat can have no choices, or more than one per turn. Use the
    # original request's POV, never an assumed stride or a count of grades.
    for result, (_, pov, _), action in zip(model.evaluate_batch(positions), positions, moves, strict=True):
        actual, at_turn, kind, event_index, move, pressure, avoid_four = action
        decision = _grade_decision(result, actual, at_turn, kind, move)
        if decision:
            category = "pass" if actual == 45 else kind
            topic = decision_topic(result["candidates"], pressure)
            decision.update(ev_idx=event_index, round_idx=rd["idx"], kind=category,
                            topic=topic, avoid_four=avoid_four)
            if kind in ("reach", "dahai") and isinstance(move.get("tsumogiri"), bool):
                decision["actual_tsumogiri"] = move["tsumogiri"]
            cs=result["candidates"]
            if cs and "miai_prob" in cs[0]:
                opts=[dict(label=c["label"],idx=c["idx"],type=c["mjai"]["type"],
                           tile=c["mjai"].get("pai"),prob=c["miai_prob"],gap=c["training_loss"]) for c in cs]
                actual_pos=next(i for i,c in enumerate(opts) if c["label"]==decision["actual_label"] and c["idx"]==actual)
                decision.update(primary=model.tag, miai_prob=opts[actual_pos]["prob"],miai_top=opts[0]["prob"],
                                options=opts,actual_pos=actual_pos)
            if (0 < event_index < len(evs) and evs[event_index-1]["type"] == "dahai"
                    and evs[event_index]["type"] == "dora"):
                if reaction_marker(evs, event_index):
                    decision["reaction_dora"] = evs[event_index]["dora_marker"]
                else:
                    decision["pending_teacher"] = True
            decisions[pov].append(decision)
    return decisions


def validate_for_score(game):
    """Score recorded public decisions only. Never substitute an unknown tile."""
    if game.get("rule_unknown"):
        raise ReplayIssue("牌谱缺少 GO 规则信息，无法核对赤牌设置。")
    if not game.get("rounds") or len(game.get("players", [])) != 4:
        raise ReplayIssue("缺少完整的四人对局。")
    from collections import Counter
    from majsoul_bridge import paishan_to_wall_ids
    for i, rd in enumerate(game["rounds"], 1):
        events = rd["events"]
        start = events[0]
        if any(ev.get("dora_marker") not in TILE_NAMES_37 for ev in events
               if ev["type"] in ("start_kyoku", "dora")):
            raise ReplayIssue(f"第 {i} 局缺少有效宝牌指示牌，无法评分。请补全原谱。")
        hands = start.get("tehais") or []
        if len(hands) != 4 or any(len(h) != 13 or any(t not in TILE_NAMES_37 for t in h) for h in hands):
            raise ReplayIssue(f"第 {i} 局起手牌不完整，请检查四家手牌。")
        if not any(e["type"] in ("hora", "ryukyoku") for e in events):
            raise ReplayIssue("缺少末局结算，请导入完整牌谱。" if i == len(game["rounds"]) else f"第 {i} 局缺少结算。")
        for event in events:
            for k in ("actor", "target", "oya"):
                if k in event:
                    _seat(event[k])
            if event["type"] in ("tsumo", "dahai") and event.get("pai") not in TILE_NAMES_37:
                raise ReplayIssue(f"第 {i} 局存在未知摸切牌，无法评分。")
        seen = Counter(t for hand in hands for t in hand)
        seen.update(e["pai"] for e in events if e["type"] == "tsumo")
        seen.update(e["dora_marker"] for e in events if e["type"] in ("dora", "start_kyoku"))
        for tile, count in seen.items():
            maximum = 1 if tile.endswith("r") else 3 if tile in ("5m", "5p", "5s") else 4
            if count > maximum:
                raise ReplayIssue(f"第 {i} 局牌数或赤牌配置与标准有赤四麻不符。")
        if rd.get("paishan"):
            try:
                paishan_to_wall_ids(rd["paishan"])
            except (ValueError, TypeError) as exc:
                raise ReplayIssue(f"第 {i} 局原始牌山无效，请更换原谱。") from exc


def _evaluate_seats(game: dict, seats, model: Optional[MiaiModel], *, decision_rows=None) -> dict:
    validate_for_score(game)
    if game.get("ledger_version") != LEDGER_VERSION:
        normalize_scores(game)
    if model is None:
        model = MiaiModel.get()
    rounds_by_seat = {seat: [] for seat in seats}
    for rd in game["rounds"]:
        decisions = _round_decisions(rd, seats, model, game.get("game_mode"))
        for seat in seats:
            rounds_by_seat[seat].append(decisions[seat])
    return {seat: _seat_report(game, seat, model, rounds_by_seat[seat],
                               decision_rows.setdefault(seat, []) if isinstance(decision_rows, dict) else decision_rows)
            for seat in seats}


def evaluate_game(game: dict, seat: Optional[int] = None, model: Optional[MiaiModel] = None,
                  *, decision_rows: Optional[list] = None) -> dict:
    pov = game["pov_seat"] if seat is None else _seat(seat)
    return _evaluate_seats(game, (pov,), model, decision_rows=decision_rows)[pov]


def _seat_report(game, pov, model, decisions, decision_rows=None):
    round_reports = []
    total = DecisionStats()
    by_kind = {}
    by_topic = {}
    tot_wins = 0
    tot_deal_ins = 0
    score_curve = []

    for rd, decs in zip(game["rounds"], decisions, strict=True):
        stats = DecisionStats()
        if decision_rows is not None:
            decision_rows.extend(d.copy() for d in decs)
        eligible = verified_decisions(decs)
        for decision in eligible:
            category, topic = decision["kind"], decision["topic"]
            stats.add(decision)
            total.add(decision)
            if category not in by_kind:
                by_kind[category] = DecisionStats()
            by_kind[category].add(decision)
            if topic not in by_topic:
                by_topic[topic] = DecisionStats()
            by_topic[topic].add(decision)
        bads = [d for d in eligible if d["is_bad"]]

        # Keep the cost of our own riichi out of an opponent's tsumo payment.
        hora_info = rd["hora_info"]
        winners_set = {h["actor"] for h in hora_info}
        ron_losers = {h["target"] for h in hora_info if h["actor"] != h["target"]}
        delta = rd["deltas"][pov]
        if pov in winners_set:
            tot_wins += 1
        elif pov in ron_losers:
            tot_deal_ins += 1
        lk = compute_kyoku_luck(rd["events"], pov, hora_info, rd["settlement_deltas"], rd["ura_markers"])
        luck_sc = lk["score"]
        score_curve.append(rd["scores_start"][pov])

        round_reports.append({
            "idx": rd["idx"],
            "label": rd["label"],
            "score_start": rd["scores_start"][pov],
            "delta": delta,
            "settlement_delta": rd["settlement_deltas"][pov],
            "pending_count": len(decs) - len(eligible),
            "play_score": stats.score,
            **stats.report(),
            "luck_score": luck_sc,
            "luck_tag": luck_tag_for(luck_sc),
            "bad_moves": bads,
            "mid_moves": [d for d in eligible if not d["is_bad"] and d.get("is_best") is False],
        })

    score_curve.append(game["final_scores"][pov])

    order = seats_by_rank(game["final_scores"])
    pov_rank = order.index(pov) + 1
    standings = [
        {"rank": i + 1, "seat": s, "name": game["players"][s], "score": game["final_scores"][s], "is_pov": (s == pov)}
        for i, s in enumerate(order)
    ]

    overall_luck = aggregate_game_luck([r["luck_score"] for r in round_reports])
    macro_bonus, macro_tag = compute_macro_play_bonus(overall_luck, pov_rank, game["final_scores"][pov], tot_deal_ins)

    return {
        "pending_count": sum(r["pending_count"] for r in round_reports),
        "model_tag": model.tag,
        "score_version": SCORE_VERSION,
        "ledger_version": LEDGER_VERSION,
        "game_mode": game.get("game_mode", "4p-red-half"),
        "ruleset": game.get("ruleset", "tenhou"),
        "by_kind": {kind: {"overall_play": row.score, **row.report()} for kind, row in by_kind.items()},
        "by_topic": {topic: {"overall_play": row.score, "bad_count": row.bad, **row.report()}
                     for topic, row in by_topic.items()},
        "source": game["source"],
        "room": game["room"],
        "pov_seat": pov,
        "pov_name": game["players"][pov],
        "pov_rank": pov_rank,
        "pov_score": game["final_scores"][pov],
        "overall_play": total.score,
        "macro_bonus": macro_bonus,
        "macro_tag": macro_tag,
        "overall_luck": overall_luck,
        "overall_luck_tag": luck_tag_for(overall_luck),
        **total.report(),
        "bad_moves": total.bad,
        "wins": tot_wins,
        "deal_ins": tot_deal_ins,
        "standings": standings,
        "score_curve": score_curve,
        "rounds": round_reports,
    }


def evaluate_all_seats(raw_or_game, model: Optional[MiaiModel] = None, *, decision_rows=None, recorded=None) -> dict:
    """Evaluate all 4 seats of a Majsoul/Tenhou paipu for the Tampermonkey companion & Dojo URL import."""
    game = raw_or_game if isinstance(raw_or_game, dict) else load_paipu_bytes(raw_or_game)
    seats_out = []
    if recorded is None:
        reports = _evaluate_seats(game, range(4), model, decision_rows=decision_rows)
        version = SCORE_VERSION
    else:
        # The caller supplies the in-memory record. Never trust grades embedded
        # in an arbitrary imported replay or run a different teacher at settlement.
        import miai_live
        from types import SimpleNamespace
        grouped = {rd["idx"]: [[] for _ in range(4)] for rd in game["rounds"]}
        for seat, row in recorded:
            if row["primary"] != miai_live.TAG:
                raise ValueError("不支持混用不同模型的对战分数。")
            grouped[row["round_idx"]][seat].append(row)
        reports = {seat: _seat_report(game, seat, SimpleNamespace(tag=miai_live.TAG),
                   [hands[seat] for hands in grouped.values()]) for seat in range(4)}
        version = miai_live.VERSION
    for s, rep in reports.items():
        seats_out.append({
            "seat": s,
            "pending_count": rep["pending_count"],
            "name": rep["pov_name"],
            "rank": rep["pov_rank"],
            "score": rep["pov_score"],
            "overall_play": rep["overall_play"],
            "by_kind": rep["by_kind"],
            "by_topic": rep["by_topic"],
            "macro_bonus": rep["macro_bonus"],
            "macro_tag": rep["macro_tag"],
            "overall_luck": rep["overall_luck"],
            "overall_luck_tag": rep["overall_luck_tag"],
            **{key: rep[key] for key in REPORT_FIELDS},
            "bad_moves": rep["bad_moves"],
            "wins": rep["wins"],
            "deal_ins": rep["deal_ins"],
            "rounds": rep["rounds"],
        })
    seats_out.sort(key=lambda x: x["rank"])
    return {
        "model_tag": reports[0]["model_tag"],
        "score_version": version,
        "ledger_version": LEDGER_VERSION,
        "game_mode": game.get("game_mode", "4p-red-half"),
        "ruleset": game.get("ruleset", "tenhou"),
        "source": game["source"],
        "room": game["room"],
        "pov_seat": game["pov_seat"],
        **({"seat_detected": game["seat_detected"]} if "seat_detected" in game else {}),
        "wall_incomplete": any(not r.get("paishan") for r in game["rounds"]),
        "num_rounds": len(game["rounds"]),
        "seats": seats_out,
    }


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="雀魂 / 天凤牌谱 Miai C 2612 全自动复盘工具")
    parser.add_argument("input", type=Path, help="牌谱文件路径（支持雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml）")
    parser.add_argument("--seat", type=int, default=None, help="可选覆盖座位号 0-3（默认自动识别本家）")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"找不到牌谱文件: {args.input}", file=sys.stderr)
        return 1

    game = load_paipu_bytes(args.input.read_bytes())
    report = evaluate_game(game, seat=args.seat)
    score_str = f"{report['overall_play']:.1f}分" if report["decisions"] else "—"
    match_str = f"{report['match_rate']}%" if report["decisions"] else "—"
    mean_str = f"{report['mean_loss']:.6f}" if report["decisions"] else "—"
    mb_str = f" ({report['macro_tag']}{report['macro_bonus']:+d})" if report.get("macro_bonus") else ""
    print(
        f"复盘完成: {report['pov_name']} ({report['pov_rank']}位 {report['pov_score']}点) | "
        f"操作={score_str}{mb_str} | 运气={report['overall_luck']}({report['overall_luck_tag']}) | "
        f"首选一致={match_str} | 平均损失={mean_str} | 恶手={report['bad_moves']}/{report['decisions']}"
    )
    for r in report["rounds"]:
        dt = f"{r['delta']:+d}" if r["delta"] != 0 else "±0"
        print(f"  {r['label']:<8} {dt:>7} | 操作 {r['play_score'] if r['play_score'] is not None else '—'} | 运气 {r['luck_score']:>2}({r['luck_tag']}) | 恶手 {len(r['bad_moves'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
