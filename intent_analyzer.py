import json
import random
import re
from math import ceil, floor, sqrt
from statistics import stdev
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Tuple

import riichienv

from board_utils import seats_by_rank
from match_rollout import MatchStats
from rollout_control import ROLLOUTS
from rollout_hands import PublicRolloutSampler, original_hand_world

from mahjong_engine import (
    MiaiModel,
    TILE_NAMES_37,
    PlayerView,
    match_idx_to_legal,
    mjai_to_deaka,
    tile136_to_mjai,
)

# Concise Simplified Chinese yaku names (excluding raw dora/aka/ura so strategic yaku stand out)
YAKU_CN: Dict[int, str] = {
    1: "门前自摸",
    2: "立直",
    3: "抢杠",
    4: "岭上开花",
    5: "海底摸月",
    6: "河底捞鱼",
    7: "役牌(白)",
    8: "役牌(发)",
    9: "役牌(中)",
    10: "自风",
    11: "场风",
    12: "断幺九",
    13: "一杯口",
    14: "平和",
    15: "混全带",
    16: "一气通贯",
    17: "三色同顺",
    18: "两立直",
    19: "三色同刻",
    20: "三杠子",
    21: "对对和",
    22: "三暗刻",
    23: "小三元",
    24: "混老头",
    25: "七对子",
    26: "纯全带",
    27: "混一色",
    28: "二杯口",
    29: "清一色",
    30: "一发",
    # 31=ドラ, 32=赤ドラ, 33=裏ドラ, 34=抜きドラ intentionally omitted from strategic yaku list
    35: "天和",
    36: "地和",
    37: "大三元",
    38: "四暗刻",
    39: "字一色",
    40: "绿一色",
    41: "清老頭",
    42: "国士无双",
    43: "小四喜",
    44: "四杠子",
    45: "九莲宝灯",
    47: "纯正九莲",
    48: "四暗刻单骑",
    49: "国士十三面",
    50: "大四喜",
}

# Strategic yaku priority boost when tie-breaking display order (put defining hand routes ahead of 门前自摸/一发)
_MINOR_YAKU = {1, 30}  # 门前自摸, 一发


_TILE_TO_T34: Dict[str, int] = {
    **{TILE_NAMES_37[i]: i for i in range(34)},
    "5mr": 4, "5pr": 13, "5sr": 22,
}


def _mjai_to_t34(pai: str) -> int:
    return _TILE_TO_T34[pai]


def count_visible_tiles(board: dict) -> List[int]:
    """Count all visible copies of each 34-tile index across hand, rivers, melds, and dora markers."""
    visible = [0] * 34
    for p in board.get("human_hand", []):
        visible[_mjai_to_t34(p)] += 1
    for s in range(4):
        for d in board.get("discards", [[], [], [], []])[s]:
            if not d.get("called"):
                visible[_mjai_to_t34(d["pai"])] += 1
        for m in board.get("melds", [[], [], [], []])[s]:
            for t in m.get("tiles", []):
                visible[_mjai_to_t34(t)] += 1
    for dm in board.get("dora_markers", []):
        visible[_mjai_to_t34(dm)] += 1
    return visible


def compute_discard_ukeire(
    board: dict,
    discard_pai: str,
    include_tiles: bool = False,
    visible: Optional[List[int]] = None,
    *,
    include_furiten: bool = False,
) -> Dict[str, Any]:
    """Post-discard shanten, unseen effective tiles and optional discard furiten."""
    hand = list(board.get("human_hand", []))
    if discard_pai in hand:
        hand.remove(discard_pai)
    else:
        d = mjai_to_deaka(discard_pai)
        for i, x in enumerate(hand):
            if mjai_to_deaka(x) == d:
                hand.pop(i)
                break

    if visible is None:
        visible = count_visible_tiles(board)

    # Build 136-tile IDs for remaining closed hand
    used_cnt = [0] * 34
    tiles_136 = []
    for p in hand:
        t34 = _mjai_to_t34(p)
        tiles_136.append(t34 * 4 + min(3, used_cnt[t34]))
        used_cnt[t34] += 1

    base_sh = int(riichienv.calculate_shanten(tiles_136))
    check_furiten = include_furiten and base_sh == 0
    discard_furiten = False
    if check_furiten:
        # Called discards still count for furiten. Red and ordinary fives
        # are the same wait, even when the discard under consideration is red.
        river = (board.get("discards") or [[]])[0]
        discards = {_mjai_to_t34(d["pai"]) for d in river}
        discards.add(_mjai_to_t34(discard_pai))
    ukeire = 0
    kinds = 0
    eff_tiles = []
    test_tiles = tiles_136 + [0]
    for t34 in range(34):
        rem = 4 - visible[t34]
        if used_cnt[t34] >= 4 or (rem <= 0 and not check_furiten):
            continue
        test_tiles[-1] = t34 * 4 + used_cnt[t34]
        if int(riichienv.calculate_shanten(test_tiles)) < base_sh:
            # A fully visible wait cannot improve ukeire, but it can still
            # cause discard furiten on the other side of a multi-sided wait.
            if check_furiten and t34 in discards:
                discard_furiten = True
            if rem <= 0:
                continue
            ukeire += rem
            kinds += 1
            if include_tiles:
                eff_tiles.append({"pai": TILE_NAMES_37[t34], "rem": rem})

    res: Dict[str, Any] = {"shanten": base_sh, "ukeire": ukeire, "ukeire_kinds": kinds}
    if include_tiles:
        res["tiles"] = eff_tiles
    if check_furiten:
        res["discard_furiten"] = discard_furiten
    return res


def _serialize_events_by_seat(kyoku_events: List[dict]) -> List[List[str]]:
    """Pre-serialize MJAI events once per seat so multiple options reuse identical JSON strings."""
    by_seat: List[List[str]] = [[], [], [], []]
    for ev in kyoku_events:
        t = ev.get("type")
        if t == "start_kyoku":
            tehais = ev["tehais"]
            for p in range(4):
                ev_p = dict(ev)
                ev_p["tehais"] = [
                    tehais[s] if s == p else ["?"] * len(tehais[s])
                    for s in range(4)
                ]
                by_seat[p].append(json.dumps(ev_p, separators=(",", ":")))
        elif t == "tsumo":
            actor = ev.get("actor")
            full_s = json.dumps(ev, separators=(",", ":"))
            masked_s = json.dumps({"type": "tsumo", "actor": actor, "pai": "?"}, separators=(",", ":"))
            for p in range(4):
                by_seat[p].append(full_s if p == actor else masked_s)
        else:
            raw_s = json.dumps(ev, separators=(",", ":"))
            for p in range(4):
                by_seat[p].append(raw_s)
    return by_seat


def _build_states_from_serialized(
    ev_strs_by_seat: List[List[str]],
    defer_last_seats: Optional[set] = None,
) -> List[PlayerView]:
    states = [PlayerView(i, quick_eval=True) for i in range(4)]
    for p in range(4):
        evs = ev_strs_by_seat[p]
        if defer_last_seats and p in defer_last_seats and evs:
            if len(evs) > 1:
                states[p].update_events(evs[:-1], encode_last=False)
            states[p].queue_events([evs[-1]])
        else:
            states[p].update_events(evs, encode_last=False)
    return states


def _riichi_bonus_flags(events, seat):
    """A call/kan interrupts both the opening cycle and an active ippatsu."""
    first, declared, double, ippatsu = True, False, False, False
    for e in events:
        kind = e["type"]
        if kind in ("chi", "pon", "daiminkan", "kakan", "ankan"):
            first, ippatsu = False, False
        if e.get("actor") != seat:
            continue
        if kind == "reach":
            double = first
        elif kind == "reach_accepted":
            declared = ippatsu = True
        elif kind == "dahai":
            first = False
            if declared:
                ippatsu = False
    return declared and double, ippatsu


def _extract_win_yaku_and_bare_pts(
    pre_hand: List[int],
    pre_melds: list,
    win_tile: int,
    dora_indicators: List[int],
    is_tsumo: bool,
    is_riichi: bool,
    player_wind: int,
    round_wind: int,
    fallback_pts: int,
    *, chankan=False, rinshan=False, haitei=False, houtei=False, first_turn=False,
    double_riichi=False, ippatsu=False,
) -> Tuple[List[int], int]:
    """Strategic yaku and the old adjusted display only. Never used for the actual payout."""
    try:
        he = riichienv.HandEvaluator(pre_hand, pre_melds)
        cond = riichienv.Conditions(
            tsumo=is_tsumo,
            riichi=is_riichi,
            double_riichi=double_riichi, ippatsu=ippatsu, chankan=chankan, rinshan=rinshan,
            haitei=haitei, houtei=houtei, tsumo_first_turn=first_turn,
            player_wind=player_wind,
            round_wind=round_wind,
        )
        res = he.calc(win_tile, dora_indicators=dora_indicators, conditions=cond, ura_indicators=[])
        if res.is_win:
            if is_tsumo:
                pts = res.tsumo_agari_ko * 3 if player_wind == 0 else (res.tsumo_agari_oya + res.tsumo_agari_ko * 2)
            else:
                pts = res.ron_agari
            return list(res.yaku), (int(pts) if pts and pts > 0 else fallback_pts)
    except Exception:
        pass
    return [], fallback_pts


def _soft_winsorized_mean(values: List[int], is_oya: bool) -> int:
    """Scheme 2: Soft-Winsorized mean compressing extreme swings beyond Mangan
    (±12000 oya, ±8000 ko) by 0.3x so rare Baiman/Yakuman flukes don't skew estimates.
    """
    if not values:
        return 0
    cap = 12000.0 if is_oya else 8000.0
    total = 0.0
    for d in values:
        if d > cap:
            total += cap + (d - cap) * 0.3
        elif d < -cap:
            total += -cap + (d + cap) * 0.3
        else:
            total += float(d)
    return int(round(total / len(values)))


def _win_hand_points(event, honba, first_hora):
    """Four-player RiichiEnv gives deposits and honba to the first winner only.

    Each hora has its own deltas. Transfers cancel in the sum, leaving the
    awarded deposits. Keep all actually awarded han including ura and ippatsu.
    """
    deltas = event["deltas"]
    return int(deltas[event["actor"]] - sum(deltas) - (300 * honba if first_hora else 0))


def _paired_income(st, reference, reference_idx):
    """Difference of net settlements in the same worlds, never a difference of Q values."""
    own, base = st["round_deltas"], reference["round_deltas"]
    n = len(own)
    if (n < 2 or n != len(base) or st.get("paired_count") != n
            or reference.get("paired_count") != n):
        return None
    diff = [x - y for x, y in zip(own, base, strict=True)]
    mean = sum(diff) / n
    se = stdev(diff) / sqrt(n)
    pair = {"reference_idx": reference_idx, "n": n, "mean": round(mean),
            "different": sum(x != 0 for x in diff), "interval": None}
    # Approximate pointwise 95% paired t interval. Use rounded-up critical
    # values at the lower degrees-of-freedom bound of each sample-size band.
    # With few trials or no observed variance a range implies false precision.
    if n >= 20 and se > 0:
        critical = next(t for minimum, t in (
            (201, 1.972), (101, 1.984), (61, 2.001), (41, 2.022),
            (31, 2.043), (26, 2.060), (21, 2.086), (20, 2.094),
        ) if n >= minimum)
        pair["interval"] = [floor(mean - critical * se), ceil(mean + critical * se)]
    return pair


def _summarize_rollout_stats(
    ranked_options: List[dict],
    stats: Dict[int, dict],
    static_info: Dict[int, dict],
    is_oya: bool,
) -> Dict[int, Dict[str, Any]]:
    out: Dict[int, Dict[str, Any]] = {}
    # A restricted rerun may omit the first choice. Don't relabel its first
    # option as Miai C's favorite unless the model actually ranked it there.
    reference_idx = next((o["action_idx"] for o in ranked_options if o.get("q_diff") == 0), None)
    # Older aggregate stats lack ranks. They cannot be inferred from the
    # POV's own point changes, and comparisons require every option.
    have_ranks = all("rank_counts" in row and sum(row["rank_counts"]) == len(row["round_deltas"])
                     for row in stats.values())
    for opt in ranked_options:
        aidx = opt["action_idx"]
        st = stats[aidx]
        n = len(st["round_deltas"])
        wins = len(st["hand_points"])

        def rate(count):
            return round(100.0 * count / n, 1) if n else None

        win_rate = rate(wins)
        deal_in_rate = rate(st["deal_ins"])
        # Keep the original adjusted numbers for previously shipped clients.
        robust_win_pts = _soft_winsorized_mean(st["win_pts_list"], is_oya) if st["win_pts_list"] else 0
        robust_ev = _soft_winsorized_mean(st["round_deltas"], is_oya)
        riichi_rate = rate(st["riichis"])
        call_rate = rate(st["calls"])

        top_yaku = []
        if wins > 0 and st["yaku_cnt"]:
            ranked_yaku = sorted(
                st["yaku_cnt"].items(),
                key=lambda kv: (kv[1] * (0.75 if kv[0] in _MINOR_YAKU else 1.0), kv[1]),
                reverse=True,
            )
            for yid, cnt in ranked_yaku[:4]:
                pct = int(round(100.0 * cnt / wins))
                if pct >= 10:
                    top_yaku.append({"name": YAKU_CN[yid], "pct": pct})

        entry = {
            "action_idx": aidx,
            "n_rollouts": n,
            "n_attempted": st["attempted"],
            "wins": wins,
            "deal_ins": st["deal_ins"],
            "mean_delta": round(sum(st["round_deltas"]) / n) if n else None,
            "mean_delta_se": round(stdev(st["round_deltas"]) / sqrt(n), 1) if n >= 2 else None,
            "mean_win_points": round(sum(st["hand_points"]) / wins) if wins else None,
            "win_rate": win_rate,
            "deal_in_rate": deal_in_rate,
            "robust_win_pts": robust_win_pts,
            "robust_ev": robust_ev,
            "riichi_rate": riichi_rate,
            "call_rate": call_rate,
            "top_yaku": top_yaku,
            "is_fold": n >= 40 and win_rate < 6.0 and deal_in_rate <= 12.0,
        }
        if reference_idx is not None and aidx != reference_idx:
            pair = _paired_income(st, stats[reference_idx], reference_idx)
            if pair:
                entry["paired_income"] = pair
        if have_ranks:
            # Copy counts so subsequent chunks cannot change an earlier preview.
            entry["placement"] = {
                "counts": list(st["rank_counts"]),
                "paired": {
                    str(other): [st["only_fourth"][other], row["only_fourth"][aidx]]
                    for other, row in stats.items() if other != aidx
                },
            }
        entry.update(static_info.get(aidx, {}))
        out[aidx] = entry
    return out


def _empty_stats():
    return {
        "attempted": 0, "paired_count": 0, "hand_points": [], "deal_ins": 0, "win_pts_list": [],
        "round_deltas": [], "riichis": 0, "calls": 0, "yaku_cnt": Counter(),
        "rank_counts": [0, 0, 0, 0], "only_fourth": Counter(),
    }


def _collect_paired_world(stats, games):
    """An unresolved branch excludes the entire sample from every option."""
    if (len(games) != len(stats) or not all(g["done"] for g in games)
            or {g["opt_idx"] for g in games} != stats.keys()):
        return
    paired = all(len(g["result"]["round_deltas"]) == 1 for g in games)
    # Compare alternatives within this exact world. If both finish fourth
    # (or neither does), that pair contributes no discordant observation.
    above_fourth = [g["opt_idx"] for g in games if g.get("end_rank") in (1, 2, 3)]
    for g in games:
        total, sample = stats[g["opt_idx"]], g["result"]
        if paired:
            total["paired_count"] = total.get("paired_count", 0) + 1
        if "end_rank" in g:
            total["rank_counts"][g["end_rank"] - 1] += 1
            if g["end_rank"] == 4:
                total["only_fourth"].update(above_fourth)
        for key in ("hand_points", "win_pts_list", "round_deltas"):
            total[key].extend(sample[key])
        for key in ("deal_ins", "riichis", "calls"):
            total[key] += sample[key]
        total["yaku_cnt"].update(sample["yaku_cnt"])


def analyze_puzzle_options(
    base_env: riichienv.RiichiEnv,
    kyoku_events: List[dict],
    pov_seat: int,
    board: dict,
    ranked_options: List[dict],
    n_rollouts: int = ROLLOUTS,
    cancel_check: Optional[Callable[[], bool]] = None,
    on_partial: Optional[Callable[[Dict[int, Dict[str, Any]], int, int], None]] = None,
    force_all_options: bool = False,
    perspective: str = "public",
    ruleset: str = "tenhou",
    horizon: str = "hand",
    rollout_model: str = "miai",
    control=None,
) -> Optional[Dict[int, Dict[str, Any]]]:
    """Run batched paired Monte Carlo rollouts with Common Random Numbers for each option.

    Supports immediate cancellation via cancel_check() and auto-scales batch size for GPU vs CPU.
    Returns dict keyed by action_idx (or None if cancelled).
    """
    if perspective not in ("public", "original"):
        raise ValueError("不支持的推演视角。")
    if len({opt["action_idx"] for opt in ranked_options}) != len(ranked_options):
        raise ValueError("推演选项编号重复，请重新出题。")
    if horizon not in ("hand", "match"):
        raise ValueError("不支持的推演范围。")
    terminal = MatchStats(ranked_options, pov_seat, perspective, ruleset) if horizon == "match" else None
    sampler = (PublicRolloutSampler(base_env.game_mode, kyoku_events, pov_seat, ruleset=ruleset)
               if perspective == "public" else None)
    if rollout_model != "miai":
        raise ValueError("推演仅使用 Miai C。")
    from miai_policy import Policy, batch_budget
    model = Policy(base_env.game_mode)
    is_oya = int(base_env.oya) == pov_seat

    # 1) Exact 0ms static ukeire for discard options
    static_info: Dict[int, dict] = {}
    for opt in ranked_options:
        aidx = opt["action_idx"]
        if opt.get("mjai_type") in ("dahai", "reach") and opt.get("pai"):
            static_info[aidx] = compute_discard_ukeire(board, opt["pai"])
        else:
            static_info[aidx] = {}
        static_info[aidx].update(perspective=perspective, ruleset=ruleset)

    # 2) Run N_rollouts x N_options in hardware-optimal chunks
    base_seed = (control.resume["seed"] if control and control.resume else random.randint(1, 2_000_000_000))
    stats = {opt["action_idx"]: _empty_stats() for opt in ranked_options}

    # One sampled world per trial, cloned for every candidate.
    # Send partial counts after each chunk.
    continuation = random.Random(base_seed ^ 0xC4A52B)
    offset = control.begin(stats, terminal, continuation, base_seed, n_rollouts) if control else 0
    size = max(1, batch_budget() // len(ranked_options))
    fixed = control is not None and control.fixed
    # An interactive hand can expose the first settled paired world directly.
    # It stays in the same 200-pair accumulator; durable and terminal jobs keep
    # their original batching and continuation RNG order.
    live_hand = (fixed and on_partial is not None and not terminal and n_rollouts == ROLLOUTS
                 and not control.save and not control.resume)
    # A full hand with reactions/riichi can exceed 95 ticks. Retain a safety
    # limit but never count unresolved games as draws or as zero-point results.
    max_ticks = 256

    # Retain the old force_all_options argument for callers, but avoid
    # comparing differently sized samples even in the quick preview.
    while (control.valid if fixed else offset) < n_rollouts:
        # Keep the RNG offset separate from the number of usable pairs.
        # On resume, consume only fresh worlds and never overfill the last batch.
        start_r = offset
        remaining = n_rollouts - (control.valid if fixed else start_r)
        count = min(size, remaining, 2 if start_r == 0 else size)
        if live_hand and control.valid < 2:
            # Split the old first batch in two. The second sample joins the
            # first before we switch back to the normal throughput batch size.
            count = 1
        if fixed:
            count = min(count, control.budget - start_r)
        end_r = offset = start_r + count
        if cancel_check is not None and cancel_check():
            return None
        for option in ranked_options:
            stats[option["action_idx"]]["attempted"] += end_r - start_r

        def _build_world_games(r: int):
            rng_r = random.Random(base_seed + r * 7919)
            world = (sampler.sample(rng_r) if sampler is not None else
                     original_hand_world(base_env, kyoku_events, rng_r))
            if world is None:
                return []
            det_env, world_events = world
            world_ev_strs = _serialize_events_by_seat(world_events)
            world_log_len = len(det_env.mjai_log)
            world_round_key = (int(det_env.round_wind), int(det_env.kyoku_idx), int(det_env.honba))
            world_init_score = int(det_env.scores()[pov_seat])
            world_init_riichi = bool(det_env.riichi_declared[pov_seat])
            world_init_calls = sum(m.opened for m in det_env.melds[pov_seat])
            out_g = []
            for opt_i, opt in enumerate(ranked_options):
                g_env = det_env if opt_i == len(ranked_options) - 1 else det_env.clone()
                obs_map = {p: obs for p, obs in g_env.get_observations().items() if obs.legal_actions()}
                if pov_seat not in obs_map:
                    return []
                defer_seats = {p for p, ob in obs_map.items() if p != pov_seat and len(ob.legal_actions()) > 1}
                g_states = _build_states_from_serialized(world_ev_strs, defer_last_seats=defer_seats or None)
                forced_mjai = _opt_to_mjai(opt, g_states[pov_seat], pov_seat)
                forced_mjai_2 = None
                if opt.get("mjai_type") == "reach":
                    rpai = opt["pai"]
                    forced_mjai_2 = {
                        "type": "dahai",
                        "actor": pov_seat,
                        "pai": rpai,
                        "tsumogiri": opt.get("tsumogiri", g_states[pov_seat].last_self_tsumo() == rpai),
                    }
                out_g.append({
                    "opt_idx": opt["action_idx"],
                    "env": g_env,
                    "obs_map": obs_map,
                    "states": g_states,
                    "init_log_len": world_log_len,
                    "init_round_key": world_round_key,
                    "forced_mjai": forced_mjai,
                    "forced_mjai_2": forced_mjai_2,
                    "done": False,
                    "init_score": world_init_score,
                    "init_calls": world_init_calls,
                    "init_riichi": world_init_riichi,
                })
            return out_g

        worlds = list(MiaiModel.get()._encode_pool.map(_build_world_games, range(start_r, end_r)))
        if not model.prime(worlds, cancel_check):
            return None
        games = [g for world in worlds for g in world]
        if not games and start_r == 0 and not terminal and not fixed:
            # The public constraints are not satisfiable within our sampling
            # budget. Do not spend a long deep job retrying or invent a draw.
            break

        # 3) Step all games in this chunk together using batched inference.
        for tick in range(max_ticks):
            if cancel_check is not None and cancel_check():
                return None
            active = [g for g in games if not g["done"]]
            if not active:
                break

            batch_items = []
            batch_refs = []  # (game_idx_in_active, seat, obs)
            step_actions = [{} for _ in active]

            for gi, g in enumerate(active):
                obs_map = g["obs_map"]
                for p, obs in obs_map.items():
                    evs = list(obs.new_events()) if tick > 0 else []

                    if tick == 0 and p == pov_seat and g["forced_mjai"] is not None:
                        step_actions[gi][p] = _forced_action(obs, g["forced_mjai"])
                        continue
                    if tick == 1 and p == pov_seat and g.get("forced_mjai_2") is not None:
                        if evs:
                            g["states"][p].update_events(evs, encode_last=False)
                        step_actions[gi][p] = _forced_action(obs, g["forced_mjai_2"])
                        g["forced_mjai_2"] = None
                        continue

                    legal = obs.legal_actions()
                    if not legal:
                        if evs:
                            g["states"][p].update_events(evs, encode_last=False)
                        continue
                    if len(legal) == 1:
                        if evs:
                            g["states"][p].update_events(evs, encode_last=False)
                        step_actions[gi][p] = legal[0]
                        continue

                    if evs:
                        g["states"][p].queue_events(evs)
                    # Every seat uses deterministic first-choice play. Sampling
                    # easier bots independently would add noise between options.
                    batch_items.append((g["states"][p], p, "konten", legal))
                    batch_refs.append((gi, p, obs, legal))

            if batch_items:
                idx_results = model.evaluate_batch_indices(batch_items)
                for (gi, p, obs, legal), (st_obj, actor, _, _), (chosen_idx, kan_tile_idx) in zip(batch_refs, batch_items, idx_results):
                    step_actions[gi][p] = match_idx_to_legal(legal, chosen_idx, kan_tile_idx, obs=obs, state=st_obj, actor=actor)

            for gi, g in enumerate(active):
                env = g["env"]
                acts = step_actions[gi]
                pov_act = acts.get(pov_seat)
                pov_winning = (
                    pov_act is not None
                    and pov_act.action_type in (riichienv.ActionType.TSUMO, riichienv.ActionType.RON)
                )
                if pov_winning:
                    pre_hand = list(env.hands[pov_seat])
                    pre_melds = list(env.melds[pov_seat])
                    pre_dora = list(env.dora_indicators)
                    pre_riichi = bool(env.riichi_declared[pov_seat])
                    pre_oya = int(env.oya)
                    pre_round_wind = int(env.round_wind)
                    pre_last_tile = env.last_discard
                    pre_drawn = env.drawn_tile
                    pre_rinshan = bool(env.is_rinshan_flag)
                    pre_last = len(env.wall) <= 14
                    pre_first = not env.discards[pov_seat] and not any(env.melds)

                g["obs_map"] = env.step(acts)

                # O(1) Rust integer check for round end (avoids 20,000 full Rust->Python mjai_log copies!)
                round_ended = (
                    env.done()
                    or bool(env.needs_initialize_next_round)
                    or (int(env.round_wind), int(env.kyoku_idx), int(env.honba)) != g["init_round_key"]
                )
                if not round_ended:
                    continue

                g["done"] = True
                if rollout_model == "miai":
                    # The next hand constructs new, independent PlayerViews.
                    g.pop("states", None)
                if terminal:
                    continue
                st = g["result"] = _empty_stats()
                new_evs = env.mjai_log[g["init_log_len"]:]
                pov_riichi = g["init_riichi"]
                pov_called = g["init_calls"] > 0
                pov_dealt_in = False

                first_hora = True
                last_move = None
                for ev in new_evs:
                    et = ev.get("type")
                    if et == "end_kyoku":
                        break
                    if et in ("tsumo", "dahai", "kakan", "ankan"):
                        last_move = ev
                    if et == "reach_accepted" and ev.get("actor") == pov_seat:
                        pov_riichi = True
                    elif et in ("pon", "chi", "daiminkan") and ev.get("actor") == pov_seat:
                        pov_called = True
                    elif et == "hora":
                        actor = ev["actor"]
                        target = ev["target"]
                        deltas = ev.get("deltas", [0, 0, 0, 0])
                        if actor == pov_seat:
                            st["hand_points"].append(_win_hand_points(ev, g["init_round_key"][2], first_hora))
                            raw_pts = max(0, int(deltas[pov_seat]))
                            bare_pts = raw_pts
                            if pov_winning:
                                is_tsumo = (actor == target)
                                raw_last = pre_last_tile[1] if isinstance(pre_last_tile, (tuple, list)) else pre_last_tile
                                raw_drawn = pre_drawn[1] if isinstance(pre_drawn, (tuple, list)) else pre_drawn
                                if last_move is None:
                                    last_move = next((m for m in reversed(kyoku_events)
                                                      if m["type"] in ("tsumo", "dahai", "kakan", "ankan")), {})
                                chankan = not is_tsumo and last_move.get("type") in ("kakan", "ankan")
                                win_tid = raw_drawn if is_tsumo else (
                                    pov_act.tile if pov_act.tile is not None else raw_last)
                                if win_tid is not None:
                                    p_wind = (pov_seat - pre_oya) % 4
                                    double, ippatsu = _riichi_bonus_flags(
                                        [*kyoku_events, *new_evs], pov_seat) if pre_riichi else (False, False)
                                    yakus, bare_pts = _extract_win_yaku_and_bare_pts(
                                        pre_hand,
                                        pre_melds,
                                        int(win_tid),
                                        pre_dora,
                                        is_tsumo,
                                        pre_riichi,
                                        p_wind,
                                        pre_round_wind,
                                        raw_pts,
                                        chankan=chankan, rinshan=is_tsumo and pre_rinshan,
                                        haitei=is_tsumo and pre_last and not pre_rinshan,
                                        houtei=not is_tsumo and pre_last and not chankan,
                                        first_turn=pre_first and is_tsumo,
                                        double_riichi=double, ippatsu=ippatsu,
                                    )
                                    # When a new hand auto-starts, the engine clears win_results.
                                    settled_win = env.win_results.get(pov_seat)
                                    if settled_win is not None:
                                        yakus = list(settled_win.yaku)
                                    for yid in set(yakus):
                                        if yid in YAKU_CN:
                                            st["yaku_cnt"][yid] += 1
                            st["win_pts_list"].append(bare_pts)
                        elif target == pov_seat and actor != pov_seat:
                            pov_dealt_in = True
                        first_hora = False

                if pov_dealt_in:
                    st["deal_ins"] += 1
                # First hand boundary only. The engine has settled all wins,
                # accepted riichi sticks and draw payments. Keep absolute seat
                # order for ties even when the caller rotates the visible board.
                settled = env.scores()
                g["end_rank"] = seats_by_rank(settled).index(pov_seat) + 1
                st["round_deltas"].append(int(settled[pov_seat]) - g["init_score"])
                if pov_riichi and not g["init_riichi"]:
                    st["riichis"] += 1
                if pov_called and g["init_calls"] == 0:
                    st["calls"] += 1

        if terminal:
            if not terminal.advance(worlds, model, continuation, cancel_check):
                return None
        else:
            for world in worlds:
                _collect_paired_world(stats, world)
        if control or on_partial is not None and end_r < n_rollouts:
            report = (terminal.report() if terminal else
                      _summarize_rollout_stats(ranked_options, stats, static_info, is_oya))
            if control and control.commit(end_r, stats, terminal, continuation, report):
                return report
            progress = control.valid if fixed else end_r
            if on_partial is not None and progress < n_rollouts:
                on_partial(report, progress, n_rollouts)

    if terminal:
        return terminal.report()
    # 4) Only completed hands contribute to each option.
    return _summarize_rollout_stats(ranked_options, stats, static_info, is_oya)


def _opt_to_mjai(opt: dict, state, actor: int) -> dict:
    """Translate an option without letting an unknown action become a pass."""
    mtype = opt.get("mjai_type")
    if mtype in ("dahai", "reach"):
        pai = opt.get("pai")
        if pai not in TILE_NAMES_37:
            raise ValueError("切牌或立直选项缺少明确的弃牌，请重新出题。")
        if mtype == "reach":
            return {"type": "reach", "actor": actor}
        return {"type": mtype, "actor": actor, "pai": pai,
                "tsumogiri": opt.get("tsumogiri", state.last_self_tsumo() == pai)}
    if mtype in ("pon", "chi", "daiminkan", "ankan", "kakan"):
        used = opt.get("consumed") or []
        # Legacy exports recorded the chi tiles only in the Chinese label.
        if not used and mtype == "chi":
            match = re.search(r"\(([1-9][mps]r?)([1-9][mps]r?)\)$", opt.get("label") or "")
            if match:
                used = list(match.groups())
        return {"type": mtype, "actor": actor, "consumed": used, "pai": opt.get("pai")}
    if mtype in ("hora", "none", "ryukyoku"):
        return {"type": mtype, "actor": actor}
    raise ValueError("未知的推演选项，请重新出题。")


_A = riichienv.ActionType
_FORCED_TYPES = {
    "dahai": (_A.DISCARD,), "reach": (_A.RIICHI,), "hora": (_A.TSUMO, _A.RON),
    "chi": (_A.CHI,), "pon": (_A.PON,), "daiminkan": (_A.DAIMINKAN,),
    "ankan": (_A.ANKAN,), "kakan": (_A.KAKAN,), "ryukyoku": (_A.KYUSHU_KYUHAI,),
    "none": (_A.PASS,),
}


def _forced_action(obs, move):
    """Force the exact choice being measured, including the red-five variant."""
    kind = move["type"]
    tile = move.get("pai")
    used = sorted(move.get("consumed") or [])
    matches = []
    for act in obs.legal_actions():
        if act.action_type not in _FORCED_TYPES[kind]:
            continue
        if tile:
            tid = act.tile
            if tid is None and kind == "ankan" and act.consume_tiles:
                tid = act.consume_tiles[0]
            if tid is None:
                continue
            actual = tile136_to_mjai(tid)
            if kind == "ankan":
                # The representative tile of a four-tile set may be its red five.
                if mjai_to_deaka(actual) != mjai_to_deaka(tile):
                    continue
            elif actual != tile:
                continue
        if used and sorted(tile136_to_mjai(t) for t in act.consume_tiles) != used:
            continue
        matches.append(act)
    if not matches:
        raise ValueError("推演选项与当前局面的合法动作不一致，请重新出题。")
    if kind == "dahai":
        drawn = obs.drawn_tile
        for act in matches:
            if (act.tile == drawn) == bool(move.get("tsumogiri")):
                return act
    elif len(matches) > 1:
        variants = {(tile136_to_mjai(a.tile) if a.tile is not None else None,
                     tuple(sorted(tile136_to_mjai(t) for t in a.consume_tiles))) for a in matches}
        if len(variants) > 1:
            raise ValueError("存档缺少具体的吃碰杠用牌，无法区分多个选项，请重新出题。")
    return matches[0]
