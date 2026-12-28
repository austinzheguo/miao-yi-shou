import base64
from collections import OrderedDict
from contextlib import asynccontextmanager
from copy import deepcopy
import gzip
import hashlib
import io
import json
import logging
import os
import random
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from typing import Annotated, Dict, List, Literal, Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StrictInt
import riichienv
from dojo_rules import make_env
import match_room

from board_utils import (
    aggregate_game_luck,
    compute_hand_shanten_waits,
    compute_kyoku_luck,
    compute_macro_play_bonus,
    compute_ron_tiles,
    dora_from_marker,
    extract_hidden_hands,
    find_legal_idx,
    reconstruct_kyoku_state,
    rotate_kyoku_state,
    sort_tile_key,
)
from intent_analyzer import compute_discard_ukeire, count_visible_tiles
from move_scoring import SCORE_VERSION, DecisionStats, grade_decision
from mahjong_engine import (
    DIFFICULTY_PRESETS,
    MiaiModel,
    Q_BAD_MIN,
    TILE_NAMES_37,
    PlayerView,
    action_idx_to_label,
    match_idx_to_legal,
    mjai_to_deaka,
    riichienv_action_to_idx,
    tile136_to_mjai,
)
from majsoul_bridge import build_majsoul_replay_spec
import paipu_store
import rescore_batch
import miai_policy
import miai_live
import logging
import study_progress
import review_queue
import replay_files
from review_paipu import ReplayIssue, validate_for_score
import study_catalog
import analysis_cache
import growth_report
import south
import replay_intake
import account_sync
import phone_access
import practice_sets
import sequence_review
import coach
from shape_review import router as shape_router
import miai_api
import study_lab
from datetime import date
from replay_settlement import LEDGER_VERSION
from review_topics import TOPICS
import majsoul_fetch
import mjai_report
from rollout_control import ROLLOUTS
from puzzle_gen import PuzzleBank, get_puzzle_bank, shutdown_puzzle_bank
from review_paipu import detect_paipu_format, evaluate_all_seats, load_paipu_bytes, round_label

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
APP_VERSION = "5.16.0"
DESKTOP_VERSION_HEADER = "X-Miao-Dojo-Version"


def _normalize_diffs(diffs: List[str]) -> List[str]:
    return [d if d in DIFFICULTY_PRESETS else "konten" for d in (list(diffs) + ["konten", "konten", "konten"])[:3]]


_ACTION_KIND_MAP = {
    riichienv.ActionType.DISCARD: "discard",
    riichienv.ActionType.RIICHI: "riichi",
    riichienv.ActionType.PON: "pon",
    riichienv.ActionType.CHI: "chi",
    riichienv.ActionType.ANKAN: "ankan",
    riichienv.ActionType.KAKAN: "kakan",
    riichienv.ActionType.DAIMINKAN: "daiminkan",
    riichienv.ActionType.RON: "ron",
    riichienv.ActionType.TSUMO: "tsumo",
    riichienv.ActionType.PASS: "pass",
    riichienv.ActionType.KYUSHU_KYUHAI: "kyushu",
}


def action_to_ui(idx: int, act) -> dict:
    at = act.action_type
    t_str = tile136_to_mjai(act.tile) if act.tile is not None else None
    cons = [tile136_to_mjai(c) for c in act.consume_tiles]
    return {
        "idx": idx,
        "kind": _ACTION_KIND_MAP.get(at, str(at)),
        "tile": t_str,
        "tile_id": act.tile,
        "consume": cons,
    }


class GameSession:
    def __init__(
        self,
        game_mode: str = "4p-red-half",
        difficulties: Optional[List[str]] = None,
        auto_riichi_tsumogiri: bool = True,
        seed: Optional[int] = None,
        human_seat: Optional[int] = None,
        init_state: Optional[dict] = None,
        ruleset: str = "tenhou",
    ):
        self.ruleset = ruleset
        self.lock = threading.RLock()
        self._review_lock = threading.Lock()
        self.play_origin: Optional[dict] = None
        self._revision = 0
        self.game_mode = game_mode if game_mode in ("4p-red-half", "4p-red-east") else "4p-red-half"
        self.human_seat = (int(human_seat) % 4) if human_seat is not None else random.randint(0, 3)
        diffs = difficulties or ["konten", "konten", "konten"]
        self.difficulties = ["konten"] * 4
        self.names = [""] * 4
        self._apply_difficulties_unlocked(diffs)
        self.auto_riichi_tsumogiri = auto_riichi_tsumogiri
        self.seed = int(seed) if seed is not None else random.randint(1, 2147483647)
        self.init_state = dict(init_state) if init_state else None
        self.human_stats = {"rounds": 0, "wins": 0, "tsumos": 0, "deal_ins": 0, "riichis": 0, "calls": 0}
        self._round_flags = {"riichi": False, "call": False}
        self._round_eval = self._make_empty_round_eval()
        self._recent_grades = []
        self._ledger = []
        self._bad_options = {}
        self._score_start = 0
        self._match_eval = [{"play": DecisionStats(), "luck": [], "deal_ins": 0} for _ in range(4)]
        self._undo_stack: List[dict] = []
        self._match_uid: str = f"dojo_{self.seed}_{uuid.uuid4().hex[:6]}"
        self._full_review_cache: Optional[dict] = None
        self._init_env_unlocked(fast_only=False)

    @property
    def state_token(self) -> str:
        return f"{self._match_uid}:{self._revision}"

    def _init_env_unlocked(self, fast_only: bool = False):
        self._revision += 1
        self._bot_policy = miai_policy.Policy(self.game_mode)
        self._bot_notice = ""
        self.replay_steps: List[Dict[str, int]] = []
        self.env = make_env(self.game_mode, self.seed, self.ruleset)
        self.obs_map = self.env.reset(**self.init_state) if self.init_state else self.env.reset()
        self._step_id = 0
        self._table_cues = []
        self._synced_step = [-1, -1, -1, -1]
        self.states = [PlayerView(i, quick_eval=False) for i in range(4)]
        self.mjai_cursor = 0
        self.kyoku_start_idx = 0
        self._pending_round_end_idx: Optional[int] = None
        self._pending_next_kyoku_idx: Optional[int] = None
        self.pending_round_summary: Optional[dict] = None
        self.last_hint: Optional[dict] = None
        self._hint_eval = None
        self._full_review_cache = None
        self._sync_all_present(fast_only=fast_only)
        self._process_new_log_events()

    def _ui_order(self) -> List[int]:
        return [(self.human_seat + i) % 4 for i in range(4)]

    def _ui_diffs(self) -> List[str]:
        return [self.difficulties[(self.human_seat + i) % 4] for i in (1, 2, 3)]

    def _apply_difficulties_unlocked(self, diffs: List[str]):
        h = self.human_seat
        self.difficulties[h] = "human"
        self.names[h] = "你 (自家)"
        pos_names = ["下家", "对家", "上家"]
        for i in range(3):
            seat = (h + i + 1) % 4
            d = diffs[i] if i < len(diffs) and diffs[i] in DIFFICULTY_PRESETS else "konten"
            self.difficulties[seat] = d
            self.names[seat] = f"{DIFFICULTY_PRESETS[d]['short']} ({pos_names[i]})"

    @staticmethod
    def _make_empty_round_eval():
        return {"stats": [DecisionStats() for _ in range(4)], "human_worst": None, "reach": {}}

    def _record_eval(self, seat, res, chosen_idx, move=None):
        ev = self._round_eval
        if chosen_idx == 37:
            # Declaration and its discard are one action.
            if res is not None:
                ev["reach"][seat] = res
            return
        pending = ev["reach"].pop(seat, None)
        if pending is not None and 0 <= chosen_idx < 37:
            res, chosen_idx = pending, 100 + chosen_idx
        if res is None:
            return
        turn = res.get("turn") or max(1, int(self.states[seat].at_turn))
        decision = grade_decision(res, chosen_idx, turn, "live", move)
        if decision is None:
            return
        if res.get("primary") == miai_live.TAG:
            miai_live.annotate(decision, res, chosen_idx, move)
            self._ledger.append((seat, decision))
            # Retain exact candidates for both review grades, including calls and riichi.
            if not decision["is_best"]:
                self._bad_options[f"{seat}/{decision['step']}"] = res["candidates"]
        ev["stats"][seat].add(decision)
        self._match_eval[seat]["play"].add(decision)
        if seat == self.human_seat:
            self._recent_grades.append("ok" if decision["is_best"] else "bad" if decision["is_bad"] else "mid")
            del self._recent_grades[:-10]
            prev = ev["human_worst"]
            if decision["is_bad"] and (prev is None or decision["q_loss"] > prev["q_loss"]):
                ev["human_worst"] = {
                    "turn": turn, "you": decision["actual_label"],
                    "best": decision["best_label"], "q_loss": decision["q_loss"],
                    "step": decision.get("step"),
                }

    def _play_step(self, human_action=None, *, recorded=None):
        """Execute a simultaneous tick, then score actions that actually stood."""
        actions, results = {}, {}
        batch = []
        for p, obs in self.obs_map.items():
            legal = obs.legal_actions()
            if len(legal) == 1:
                actions[p] = legal[0]
                continue
            if p in self._round_eval["reach"]:
                # The initial evaluation already contains all riichi discards.
                if p == self.human_seat:
                    actions[p] = human_action
                    continue
                move = self._round_eval["reach"][p]["mjai"]
                idx = TILE_NAMES_37.index(move["pai"])
                if any(riichienv_action_to_idx(a) == idx for a in legal):
                    self.states[p]._selected = dict(move, type="dahai")
                    actions[p] = match_idx_to_legal(legal, idx, obs=obs, state=self.states[p], actor=p)
                    continue
            difficulty = "konten" if p == self.human_seat else self.difficulties[p]
            batch.append((self.states[p], p, difficulty, legal))
        before = len(self.env.mjai_log)
        if batch:
            try:
                if not miai_policy.available():
                    raise RuntimeError("Miai C 加速引擎不可用")
                cached = self._hint_eval
                pending = [item for item in batch if item[1] != self.human_seat or cached is None]
                predictions = iter(miai_live.evaluate(self._bot_policy, pending) if pending else [])
                for view, p, _, legal in batch:
                    if p == self.human_seat and cached is not None:
                        result = dict(cached)
                        view._selected = result["mjai"]
                    else:
                        result = next(predictions)
                    miai_live.describe(view, self.game_mode, result, len(self.replay_steps),
                                       before - self.kyoku_start_idx, self.human_stats["rounds"])
                    results[p] = result
                    actions[p] = human_action if p == self.human_seat else match_idx_to_legal(
                        legal, result["chosen_idx"], result["kan_tile_idx"], self.obs_map[p], view, p)
            except Exception as exc:
                for view, *_ in batch:
                    view._miai = None
                    view._selected = None
                logging.exception("Miai C live decision unavailable")
                raise HTTPException(503, "Miai C 暂时无法出牌，牌面未改变。请重试或检查本机模型。") from exc
        if recorded is not None:
            actions = recorded
        self._step_env(actions)
        events = self.env.mjai_log[before:]
        if recorded is None:
            self._table_cues.extend(match_room.cues(events, self.human_seat))
        for p, action in actions.items():
            res = results.get(p)
            if res is None and p not in self._round_eval["reach"]:
                continue
            idx = riichienv_action_to_idx(action)
            # A higher-priority call may make the response unobservable on replay.
            if idx in (38, 39, 40, 41, 42, 45) and res and not res["mask"][43]:
                if any(e["type"] in ("hora", "pon", "daiminkan") and e.get("actor") != p
                       for e in events):
                    continue
            move = None
            if 38 <= idx <= 42:
                move = next((e for e in events if e.get("actor") == p and
                             e["type"] in ("pon", "chi", "daiminkan", "ankan", "kakan")), None)
                if move is None:
                    continue
            if 0 <= idx < 37:
                move = next((e for e in events if e.get("actor") == p and e["type"] == "dahai"), None)
            self._record_eval(p, res, idx, move)
        self._sync_all_present()
        return events

    def _compute_round_ratings(self, kyoku_slice: List[dict], snap: dict, hora_evs: List[dict], total_deltas: List[int], ura_markers: List[str]) -> dict:
        ev = self._round_eval
        play_scores = [stats.score for stats in ev["stats"]]
        match_rates = [stats.report()["match_rate"] for stats in ev["stats"]]
        decisions = [stats.decisions for stats in ev["stats"]]

        # Compute 5-dimension Process Luck Score v2 (10..99) + initial shanten per player
        init_shantens = [3, 3, 3, 3]
        luck_scores = []
        luck_tags = []
        for s in range(4):
            lk = compute_kyoku_luck(kyoku_slice, s, hora_evs, total_deltas, ura_markers)
            init_shantens[s] = lk["init_shanten"]
            sc_int = lk["score"]
            luck_scores.append(sc_int)
            luck_tags.append(lk["tag"])
            self._match_eval[s]["luck"].append(sc_int)

        order = self._ui_order()
        return {
            "play_scores": [play_scores[s] for s in order],
            "match_rates": [match_rates[s] for s in order],
            "decisions": [decisions[s] for s in order],
            "luck_scores": [luck_scores[s] for s in order],
            "luck_tags": [luck_tags[s] for s in order],
            "init_shantens": [init_shantens[s] for s in order],
            "human_worst_mistake": ev["human_worst"],
            "model_tag": miai_live.TAG,
            "mistakes": miai_live.mistakes(self._ledger, self.human_seat, self.human_stats["rounds"]),
        }

    def _step_env(self, actions: dict):
        step_rec = {}
        for p, act in actions.items():
            if p in self.obs_map:
                step_rec[str(p)] = find_legal_idx(self.obs_map[p], act)
        self.obs_map = self.env.step(actions)
        self._hint_eval = None
        self.replay_steps.append(step_rec)
        self._revision += 1
        self._step_id += 1

    def _replay_steps_unlocked(self, steps: List[Dict[str, int]], score_start=None):
        total = len(steps)
        for idx_s, sr in enumerate(steps):
            if self.env.done():
                break
            actions = {}
            for p_str, act_idx in sr.items():
                p = int(p_str)
                if p not in self.obs_map:
                    raise HTTPException(status_code=400, detail=f"回放步骤 {idx_s} 座位不匹配")
                la = self.obs_map[p].legal_actions()
                if act_idx < 0 or act_idx >= len(la):
                    raise HTTPException(status_code=400, detail=f"回放步骤 {idx_s} 动作序号越界")
                actions[p] = la[act_idx]
            if score_start is not None and idx_s >= score_start:
                self._play_step(actions.get(self.human_seat), recorded=actions)
            else:
                self._step_env(actions)
                self._sync_all_present(fast_only=(idx_s < total - 1))
            self._process_new_log_events()
            if self.pending_round_summary is not None and idx_s < total - 1:
                self._dismiss_round_summary_unlocked()

    def replay_from_steps(self, steps: List[Dict[str, int]], score_start=None):
        """Deterministically fast-forward this session to an exported exact turn."""
        with self.lock:
            self._score_start = len(steps) if score_start is None else min(len(steps), max(0, score_start))
            self._replay_steps_unlocked(steps, self._score_start)
            return self.get_ui_state()

    def _push_undo_snapshot(self):
        ev = self._round_eval
        self._undo_stack.append({
            "step_count": len(self.replay_steps),
            "ledger_count": len(self._ledger),
            "human_stats": dict(self.human_stats),
            "round_flags": dict(self._round_flags),
            "round_eval": deepcopy(ev),
            "recent_grades": list(self._recent_grades),
            "match_eval": deepcopy(self._match_eval),
        })

    def undo_last_human_action(self):
        """Rewind the current round back to the previous human decision point and roll back its eval."""
        with self.lock:
            if not self._undo_stack:
                raise HTTPException(status_code=400, detail="本局暂无可撤销的操作")
            if self.env.done():
                # A replayed ending is a different result, even for the same seed.
                self._match_uid = f"dojo_{self.seed}_{uuid.uuid4().hex[:6]}"
            snap = self._undo_stack.pop()
            target_steps = list(self.replay_steps[: snap["step_count"]])

            self._init_env_unlocked(fast_only=bool(target_steps))
            if target_steps:
                self._replay_steps_unlocked(target_steps)
            self._sync_all_present(fast_only=False)

            # A snapshot of the next dealer's first decision can end at the
            # exact step that settled the previous round and dealt this one.
            self._dismiss_round_summary_unlocked()
            self.human_stats = snap["human_stats"]
            self._round_flags = snap["round_flags"]
            for seat, row in self._ledger[snap["ledger_count"]:]:
                self._bad_options.pop(f"{seat}/{row['step']}", None)
            del self._ledger[snap["ledger_count"]:]
            self._round_eval = snap["round_eval"]
            self._recent_grades = snap["recent_grades"]
            self._match_eval = snap["match_eval"]
            return self.get_ui_state()

    def _sync_player(self, p: int, obs, fast_only: bool = False):
        if self._synced_step[p] == self._step_id:
            return
        evs = list(obs.new_events())
        do_enc = (not fast_only) and len(obs.legal_actions()) > 1
        self.states[p].update_events(evs, encode_last=do_enc)
        self._synced_step[p] = self._step_id

    def _sync_all_present(self, fast_only: bool = False):
        for p, obs in self.obs_map.items():
            self._sync_player(p, obs, fast_only=fast_only)

    def _process_new_log_events(self) -> bool:
        """Process new events from env.mjai_log. Returns True if a round just ended."""
        log = self.env.mjai_log
        if self.mjai_cursor >= len(log):
            return False

        new_evs = log[self.mjai_cursor:]
        round_ended = False
        hora_evs = []
        ryu_ev = None
        end_idx_in_log = None

        for offset, ev in enumerate(new_evs):
            abs_idx = self.mjai_cursor + offset
            t = ev.get("type")
            if t == "start_kyoku":
                if not round_ended:
                    self.kyoku_start_idx = abs_idx
                    self._round_flags = {"riichi": False, "call": False}
                    self.human_stats["rounds"] += 1
            elif t == "reach_accepted":
                if ev["actor"] == self.human_seat:
                    self._round_flags["riichi"] = True
            elif t in ("pon", "chi", "daiminkan", "kakan"):
                if ev["actor"] == self.human_seat:
                    self._round_flags["call"] = True
            elif t == "hora":
                hora_evs.append(ev)
                round_ended = True
                end_idx_in_log = abs_idx
            elif t == "ryukyoku":
                ryu_ev = ev
                round_ended = True
                end_idx_in_log = abs_idx

        if round_ended:
            if self._round_flags["riichi"]:
                self.human_stats["riichis"] += 1
            if self._round_flags["call"]:
                self.human_stats["calls"] += 1

            # Reconstruct the exact board snapshot right before round end
            kyoku_slice = log[self.kyoku_start_idx : end_idx_in_log + 1]
            snap = reconstruct_kyoku_state(kyoku_slice)

            winners_info = []
            total_deltas = [0, 0, 0, 0]
            ura_markers = []
            if hora_evs:
                # A double ron counts as one deal-in for the discarder.
                for seat in {he["target"] for he in hora_evs if he["actor"] != he["target"]}:
                    self._match_eval[seat]["deal_ins"] += 1
                self.human_stats["deal_ins"] = self._match_eval[self.human_seat]["deal_ins"]
                for he in hora_evs:
                    actor = he["actor"]
                    target = he["target"]
                    deltas = he.get("deltas", [0, 0, 0, 0])
                    for i in range(4):
                        total_deltas[i] += deltas[i]
                    if he.get("ura_markers"):
                        ura_markers = list(he["ura_markers"])
                    is_tsumo = (actor == target)
                    if actor == self.human_seat:
                        self.human_stats["wins"] += 1
                        if is_tsumo:
                            self.human_stats["tsumos"] += 1
                    win_hand = list(snap["hands"][actor])
                    win_tile = snap["last_tile"]
                    if is_tsumo and win_tile and win_tile in win_hand:
                        win_hand.remove(win_tile)
                    win_hand.sort(key=sort_tile_key)
                    winners_info.append({
                        "actor": (actor - self.human_seat) % 4,
                        "actor_name": self.names[actor],
                        "target": (target - self.human_seat) % 4,
                        "target_name": self.names[target],
                        "is_tsumo": is_tsumo,
                        "delta": deltas[actor],
                        "hand": win_hand,
                        "win_tile": win_tile,
                        "melds": snap["melds"][actor],
                    })
            elif ryu_ev:
                total_deltas = list(ryu_ev.get("deltas", [0, 0, 0, 0]))

            # The engine has already applied deposits, multiple wins and any
            # match-end award. Keep settlement payments separate for luck.
            new_scores = list(self.env.scores())
            net = [end - start for end, start in zip(new_scores, kyoku_slice[0]["scores"], strict=True)]
            ratings = self._compute_round_ratings(kyoku_slice, snap, hora_evs, total_deltas, ura_markers)
            order = self._ui_order()
            self._round_eval = self._make_empty_round_eval()
            self.pending_round_summary = {
                "round_label": f"{snap['bakaze_cn']}{snap['kyoku']}局 {snap['honba']}本场",
                "is_ryukyoku": len(hora_evs) == 0,
                "winners": winners_info,
                "deltas": [net[s] for s in order],
                "scores": [new_scores[s] for s in order],
                "dora_markers": snap["dora_markers"],
                "dora_tiles": snap["dora_tiles"],
                "ura_markers": ura_markers,
                "ura_tiles": [dora_from_marker(m) for m in ura_markers],
                "all_hands": [sorted(snap["hands"][s], key=sort_tile_key) for s in order],
                "all_melds": [snap["melds"][s] for s in order],
                "ratings": ratings,
                "game_over": self.env.done(),
            }

            # Hold kyoku_start_idx on the finished round while settlement modal is open
            self._pending_round_end_idx = end_idx_in_log
            self._pending_next_kyoku_idx = None
            for offset, ev in enumerate(new_evs):
                abs_idx = self.mjai_cursor + offset
                if abs_idx > end_idx_in_log and ev.get("type") == "start_kyoku":
                    self._pending_next_kyoku_idx = abs_idx
                    break

        self.mjai_cursor = len(log)
        return round_ended

    def _is_human_auto_riichi_tsumogiri(self) -> bool:
        h = self.human_seat
        if h not in self.obs_map or not self.auto_riichi_tsumogiri:
            return False
        if not self.states[h].self_riichi_accepted:
            return False
        legal_h = self.obs_map[h].legal_actions()
        return len(legal_h) == 1 and legal_h[0].action_type == riichienv.ActionType.DISCARD

    def _needs_bot_step(self) -> bool:
        if self.env.done() or self.pending_round_summary is not None:
            return False
        self._sync_all_present()
        if self.human_seat not in self.obs_map:
            return True
        return self._is_human_auto_riichi_tsumogiri()

    def _step_one_bot_unlocked(self):
        """Advance exactly ONE visible move (discard/call/win/draw), skipping invisible PASS/reach-only ticks."""
        self.last_hint = None
        h = self.human_seat
        visible_types = {"dahai", "pon", "chi", "daiminkan", "ankan", "kakan", "hora", "ryukyoku"}
        safety = 0
        while self._needs_bot_step() and safety < 16:
            safety += 1
            new_evs = self._play_step()
            ended = self._process_new_log_events()
            if ended:
                break
            if any(ev.get("type") in visible_types for ev in new_evs):
                break

    def step_one_bot(self):
        with self.lock:
            self._step_one_bot_unlocked()
            return self.get_ui_state()

    def apply_human_action(self, action_idx: int):
        with self.lock:
            h = self.human_seat
            if self.pending_round_summary is not None:
                raise HTTPException(status_code=400, detail="请先点击继续下一局")
            if self.env.done():
                raise HTTPException(status_code=400, detail="对局已结束")
            if h not in self.obs_map:
                return self.get_ui_state()

            self._sync_all_present()
            obs_h = self.obs_map[h]
            legal_h = obs_h.legal_actions()
            if action_idx < 0 or action_idx >= len(legal_h):
                raise HTTPException(status_code=400, detail="非法动作序号")

            self._push_undo_snapshot()
            self.last_hint = None
            try:
                self._play_step(legal_h[action_idx])
            except HTTPException:
                self._undo_stack.pop()
                raise
            self._process_new_log_events()
            return self.get_ui_state()

    def _dismiss_round_summary_unlocked(self):
        """Advance the log boundary without disturbing the current undo history."""
        self.pending_round_summary = None
        if self._pending_next_kyoku_idx is not None:
            self.kyoku_start_idx = self._pending_next_kyoku_idx
            self._round_flags = {"riichi": False, "call": False}
            self.human_stats["rounds"] += 1
        self._pending_round_end_idx = None
        self._pending_next_kyoku_idx = None

    def continue_next_round(self):
        with self.lock:
            if self.pending_round_summary is None:
                raise HTTPException(status_code=409, detail="当前没有待确认的结算")
            self._revision += 1
            self._dismiss_round_summary_unlocked()
            self._undo_stack.clear()
            return self.get_ui_state()

    def retry_snapshot(self):
        return dict(seed=self.seed, game_mode=self.game_mode, init_state=self.init_state,
                    ruleset=self.ruleset, steps=list(self.replay_steps),
                    choices=self._bad_options.copy(), score_start=self._score_start)

    def get_miai_hint(self):
        with self.lock:
            h = self.human_seat
            if self.env.done() or self.pending_round_summary is not None or h not in self.obs_map:
                return {"available": False, "top": []}
            if self.last_hint:
                return self.last_hint
            self._sync_player(h, self.obs_map[h])
            legal = self.obs_map[h].legal_actions()
            pending = self._round_eval["reach"].get(h)
            shanten = int(riichienv.calculate_shanten(list(self.env.hands[h])))
            if pending:
                self.last_hint = miai_live.hint(pending["candidates"], shanten, declaring=True)
            elif len(legal) <= 1:
                self.last_hint = dict(available=False, forced=True, top=[], model_tag=miai_live.TAG)
            else:
                view = self.states[h]
                old = view._selected
                try:
                    result = miai_live.evaluate(self._bot_policy, [(view, h, "konten", legal)])[0]
                    self.last_hint = miai_live.hint(result["candidates"], shanten)
                    self._hint_eval = result
                except Exception as exc:
                    view._miai = None
                    raise HTTPException(503, "Miai C 暂时无法提供建议，请重试。") from exc
                finally:
                    view._selected = old
            return self.last_hint

    def set_difficulties(self, diffs: List[str]):
        with self.lock:
            self._apply_difficulties_unlocked(diffs)
            self._revision += 1
            return self.get_ui_state()

    def get_ui_state(self) -> dict:
        with self.lock:
            return self._get_ui_state_unlocked()

    def _get_ui_state_unlocked(self) -> dict:
        h = self.human_seat
        order = self._ui_order()
        log = self.env.mjai_log
        if self.pending_round_summary is not None and self._pending_round_end_idx is not None:
            kyoku_evs = log[self.kyoku_start_idx : self._pending_round_end_idx + 1]
        else:
            kyoku_evs = log[self.kyoku_start_idx:]
        snap = reconstruct_kyoku_state(kyoku_evs)
        rot = rotate_kyoku_state(snap, h)

        human_hand = rot["human_hand"]
        legal_ui = []
        if not self.env.done() and self.pending_round_summary is None and h in self.obs_map:
            seen_legal = set()
            obs = self.obs_map[h]
            for idx, act in enumerate(obs.legal_actions()):
                item = action_to_ui(idx, act)
                if item["consume"]:
                    item["consume"] = sorted(item["consume"], key=sort_tile_key)
                if item["kind"] == "discard":
                    item["tsumogiri"] = act.tile == obs.drawn_tile
                dedup_key = (item["kind"], item["tile"], tuple(item["consume"]), item.get("tsumogiri"))
                if dedup_key in seen_legal:
                    continue
                seen_legal.add(dedup_key)
                legal_ui.append(item)

        shanten, waits = compute_hand_shanten_waits(list(self.env.hands[h]), self.states[h])

        # Live and final results share the same Miai C decision ledger.
        current = self._round_eval["stats"][h]
        match = self._match_eval[h]["play"]
        live_eval = {
            "score_version": miai_live.VERSION,
            "primary": miai_live.TAG,
            "round_play_score": (self.pending_round_summary["ratings"]["play_scores"][0]
                                 if self.pending_round_summary else current.score),
            "round_decisions": (self.pending_round_summary["ratings"]["decisions"][0]
                                if self.pending_round_summary else current.decisions),
            "match_play_score": match.score,
            "match_decisions": match.decisions,
            "match_hits": match.matched,
            "match_good": match.good,
            "match_mean_loss": match.report()["mean_loss"],
            "match_bad": match.bad,
            "recent_10": list(self._recent_grades),
            "current_rank": rot["seat_ranks"][0],
            "human_stats": dict(self.human_stats),
        }

        # 2) 0ms exact ukeire map & wait remaining counts (uses rotated board!)
        vis_counts = count_visible_tiles(rot)
        wait_counts = []
        if shanten == 0 and waits:
            for w in waits:
                w34 = TILE_NAMES_37.index(mjai_to_deaka(w))
                wait_counts.append({"pai": w, "rem": max(0, 4 - vis_counts[w34])})

        ukeire_map: Dict[str, dict] = {}
        waiting_bots = self._needs_bot_step()
        if not waiting_bots and not self.env.done() and self.pending_round_summary is None:
            seen_disc = set()
            for a in legal_ui:
                if a["kind"] == "discard" and a["tile"] and a["tile"] not in seen_disc:
                    seen_disc.add(a["tile"])
                    try:
                        ukeire_map[a["tile"]] = compute_discard_ukeire(rot, a["tile"], include_tiles=True, visible=vis_counts)
                    except Exception:
                        pass

        # 3) Exact genbutsu (现物) against any riichi opponents
        riichi_safe = []
        for ui_s in (1, 2, 3):
            eng_s = order[ui_s]
            if not snap["riichi_declared"][eng_s]:
                continue
            gen_set = {mjai_to_deaka(d["pai"]) for d in snap["discards"][eng_s]}
            seen_r = False
            for ev in kyoku_evs:
                et = ev.get("type")
                if et == "reach" and ev.get("actor") == eng_s:
                    seen_r = True
                elif seen_r and et == "dahai":
                    gen_set.add(mjai_to_deaka(ev["pai"]))
            safe_in_hand = []
            added_d = set()
            for p in human_hand:
                dp = mjai_to_deaka(p)
                if dp in gen_set and dp not in added_d:
                    safe_in_hand.append(p)
                    added_d.add(dp)
            riichi_safe.append({
                "seat": ui_s,
                "label": ["自家", "下家", "对家", "上家"][ui_s],
                "wind": rot["seat_winds"][ui_s],
                "safe_tiles": safe_in_hand,
            })

        game_over_info = None
        if self.env.done():
            sc = list(self.env.scores())
            rks = list(self.env.ranks())
            standings = []
            for s in range(4):
                g_luck = aggregate_game_luck(self._match_eval[s]["luck"])
                base_p = self._match_eval[s]["play"].score
                d_ins = self._match_eval[s]["deal_ins"]
                _, mtag = compute_macro_play_bonus(g_luck, rks[s], sc[s], d_ins)
                standings.append({
                    "seat": (s - h) % 4,
                    "name": self.names[s],
                    "difficulty": self.difficulties[s],
                    "score": sc[s],
                    "rank": rks[s],
                    "avg_play": base_p,
                    "avg_luck": g_luck,
                    "deal_ins": d_ins,
                    "macro_tag": mtag,
                })
            standings.sort(key=lambda x: x["rank"])
            game_over_info = {
                "match_uid": self._match_uid,
                "mistake_count": match.bad,
                "standings": standings,
                "human_stats": dict(self.human_stats),
            }

        ui_diffs = self._ui_diffs()
        return {
            "app_version": APP_VERSION,
            "state_token": self.state_token,
            "table_archive": (self._full_review_cache or {}).get("archived_id"),
            "table_recent": match_room.cues(kyoku_evs, h)[-6:],
            "opponent_model": "miai",
            "opponent_notice": self._bot_notice,
            **({"majsoul_meta": dict(self.play_origin)} if self.play_origin else {}),
            "game_mode": self.game_mode,
            "model_tag": miai_live.TAG,
            "difficulties": ui_diffs,
            "presets": DIFFICULTY_PRESETS,
            "names": [self.names[s] for s in order],
            "seat_winds": rot["seat_winds"],
            "seat_ranks": rot["seat_ranks"],
            "round_label": rot["round_label"],
            "honba": rot["honba"],
            "kyotaku": rot["kyotaku"],
            "oya": rot["oya"],
            "live_left": rot["live_left"],
            "scores": rot["scores"],
            "dora_markers": rot["dora_markers"],
            "dora_tiles": rot["dora_tiles"],
            "riichi_declared": rot["riichi_declared"],
            "pending_riichi": rot["pending_riichi"],
            "human_hand": human_hand,
            "has_drawn_gap": rot["has_drawn_gap"],
            "opp_hand_counts": rot["opp_hand_counts"],
            "melds": rot["melds"],
            "discards": rot["discards"],
            "last_actor": rot["last_actor"],
            "last_tile": rot["last_tile"],
            "turn": max(1, int(self.states[h].at_turn)),
            "legal_actions": [] if waiting_bots else legal_ui,
            "waiting_for_bots": waiting_bots,
            "shanten": shanten,
            "waits": waits,
            "wait_counts": wait_counts,
            "ukeire_map": ukeire_map,
            "riichi_safe": riichi_safe,
            "live_eval": live_eval,
            "at_furiten": bool(self.states[h].at_furiten),
            "pending_round_summary": self.pending_round_summary,
            "game_over": game_over_info,
            "hint": self.last_hint,
            "hidden_hands": extract_hidden_hands(self.env, h),
            "ron_tiles": compute_ron_tiles(self.env, h),
            "can_undo": len(self._undo_stack) > 0,
            "auto_riichi_tsumogiri": self.auto_riichi_tsumogiri,
            "replay": {
                "seed": self.seed,
                "game_mode": self.game_mode,
                "ruleset": self.ruleset,
                "difficulties": ui_diffs,
                "pov_seat": h,
                "init_state": self.init_state,
                "steps": list(self.replay_steps),
                "score_start": self._score_start,
            },
        }

    def export_full_game_mjai(self) -> dict:
        """Export the full live-play match as a `dojo_mjai` dict compatible with `review_paipu.py`."""
        with self.lock:
            all_evs = list(self.env.mjai_log)
            final_scores = [int(x) for x in self.env.scores()]
            names = list(self.names)
            human_seat = self.human_seat
            game_mode = self.game_mode
            match_uid = self._match_uid
            finished = self.env.done()

        bakaze_map = {"E": 0, "S": 1, "W": 2, "N": 3}
        raw_rounds: List[List[dict]] = []
        cur: List[dict] = []
        for ev in all_evs:
            et = ev.get("type")
            if et == "start_kyoku":
                if cur:
                    raw_rounds.append(cur)
                cur = [ev]
            elif cur:
                cur.append(ev)
        if cur:
            raw_rounds.append(cur)

        rounds_out: List[dict] = []
        for ridx, evs in enumerate(raw_rounds, 1):
            sk = evs[0]
            chang = bakaze_map.get(sk.get("bakaze", "E"), 0)
            ju = max(0, int(sk.get("kyoku", 1)) - 1)
            ben = int(sk.get("honba", 0))
            liqibang = int(sk.get("kyotaku", 0))
            oya = int(sk.get("oya", 0))
            scores_start = [int(x) for x in (sk.get("scores") or [25000] * 4)]
            doras: List[str] = [sk["dora_marker"]] if sk.get("dora_marker") else []
            uras: List[str] = []
            deltas = [0, 0, 0, 0]
            hora_info: List[dict] = []
            has_end_kyoku = False

            for ev in evs[1:]:
                et = ev.get("type")
                if et == "dora" and ev.get("dora_marker"):
                    doras.append(ev["dora_marker"])
                elif et == "hora":
                    ev_deltas = [int(x) for x in (ev.get("deltas") or [0, 0, 0, 0])]
                    for i in range(4):
                        deltas[i] += ev_deltas[i]
                    if ev.get("ura_markers") and not uras:
                        uras = list(ev["ura_markers"])
                    hora_info.append({
                        "actor": int(ev.get("actor", 0)),
                        "target": int(ev.get("target", ev.get("actor", 0))),
                        "deltas": ev_deltas,
                    })
                elif et == "ryukyoku":
                    ev_deltas = [int(x) for x in (ev.get("deltas") or [0, 0, 0, 0])]
                    for i in range(4):
                        deltas[i] += ev_deltas[i]
                elif et == "end_kyoku":
                    has_end_kyoku = True

            if not has_end_kyoku:
                evs = list(evs) + [{"type": "end_kyoku"}]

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
                "events": evs,
            })

        room = "喵之一手·半庄" if game_mode == "4p-red-half" else "喵之一手·东风"
        payload = {
            "format": "dojo_mjai",
            "game_mode": game_mode,
            "ruleset": self.ruleset,
            "source": "dojo",
            "uuid": match_uid,
            "room": room,
            "players": names,
            "pov_seat": human_seat,
            "final_scores": final_scores,
            "rounds": rounds_out,
        }
        if finished:
            from review_paipu import normalize_scores
            return normalize_scores(payload)
        return payload


@asynccontextmanager
async def _lifespan(app):
    miai_policy.start_worker()
    miai_policy.activate(paipu_store.REPLAYS_DIR)
    study_lab.worker.start()
    try:
        yield
    finally:
        await phone_access.manager.stop()
        study_lab.worker.close()
        miai_api.worker.stop(closing=True)
        rescore_batch.queue.shutdown()
        account_sync.shutdown()
        replay_intake.shutdown()
        shutdown_puzzle_bank()
        miai_policy.stop_worker()


app = FastAPI(title="喵之一手 · Miai C · 本地日麻决策与实战训练台", lifespan=_lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8765", "http://localhost:8765",
        "https://game.maj-soul.com", "https://game.maj-soul.net",
        "https://game.mahjongsoul.com", "https://mahjongsoul.game.yo-star.com",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _response_headers_middleware(request: Request, call_next):
    path = request.url.path
    foreground = ((request.method=="POST" and path.startswith("/api/")
                   and not path.startswith("/api/lab/")) or path=="/")
    if foreground:
        study_lab.worker.touch(1)
    try:
        response = await call_next(request)
    finally:
        if foreground:
            study_lab.worker.touch(-1)
    if request.headers.get("access-control-request-private-network"):
        response.headers["Access-Control-Allow-Private-Network"] = "true"
    p = request.url.path
    if p.startswith(("/api/paipu/", "/api/account-sync/", "/api/miai/", "/api/lab/", "/api/lens/")):
        response.headers["Cache-Control"] = "no-store"
    if p == "/":
        response.headers["X-Frame-Options"] = "DENY"
    if p == "/" or p.startswith("/static/js/") or p.startswith("/static/css/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.post("/api/phone/{operation}")
async def phone_control(operation: str, request: Request):
    return await phone_access.manager.control(request,operation)


@app.post("/api/practice-today")
async def shared_practice(request: Request):
    return await phone_access.practice(request,paipu_store.REPLAYS_DIR,SCORE_VERSION)


app.include_router(coach.router)
app.include_router(sequence_review.router)
app.include_router(south.router)
app.include_router(growth_report.router)
app.include_router(replay_intake.router)
app.include_router(account_sync.router)
account_sync.manager.on_jade_complete = miai_api.after_sync
app.include_router(miai_api.router)
import review_api
app.include_router(review_api.router)
app.include_router(study_lab.router)
app.include_router(practice_sets.router)
app.include_router(shape_router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_session: Optional[GameSession] = None
_session_lock = threading.RLock()
StateToken = Annotated[Optional[str], Header(alias="X-Dojo-State")]


def _current_game():
    device = phone_access.current.get()
    return device.game if device else _session


def _store_game(sess):
    global _session
    device = phone_access.current.get()
    if device:
        device.game = sess
    else:
        _session = sess


def get_session() -> GameSession:
    with _session_lock:
        sess = _current_game()
        if sess is None:
            sess = GameSession("4p-red-half", ["konten", "konten", "konten"], ruleset="mjsoul")
            _store_game(sess)
        return sess


def _check_token(sess, expected):
    if expected == "empty" and sess is None:
        return
    if expected is not None and (sess is None or sess.state_token != expected):
        raise HTTPException(status_code=409, detail="牌面已在其他窗口更新，请确认后再操作")


def _play_request(expected, method, *args):
    # Check and execute under one lock, including against a replacement game.
    with _session_lock:
        sess = get_session()
        with sess.lock:
            _check_token(sess, expected)
            move = method in ("apply_human_action", "step_one_bot")
            if move:
                sess._table_cues = []
            state = getattr(sess, method)(*args)
            if move:
                state["table_cues"] = sess._table_cues
                sess._table_cues = []
    # Finish archiving even if the client disconnects at the last settlement.
    # Use the normal review lock/cache. Never hold the global game lock over I/O.
    if move and state.get("game_over"):
        try:
            state["table_archive"] = api_review_current_play(state["state_token"]).get("archived_id")
        except Exception:
            logging.exception("全局归档未完成，可在终局重试")
    return state


def _replace_game(expected, sess):
    with _session_lock:
        if phone_access.current.get() and expected is None:
            raise HTTPException(409, "请先刷新手机牌面。")
        _check_token(_current_game(), expected)
        _store_game(sess)


class NewGameReq(BaseModel):
    game_mode: str = "4p-red-half"
    difficulties: List[str] = ["konten", "konten", "konten"]
    auto_riichi_tsumogiri: bool = True


class ActionReq(BaseModel):
    action_idx: int


class DiffReq(BaseModel):
    difficulties: List[str]


class PuzzleReq(BaseModel):
    stage: str = "all"
    num_choices: int = 4


class ImportGameReq(BaseModel):
    seed: int
    ruleset: Literal["mjsoul", "tenhou"] = "tenhou"
    original_cut: Optional[dict] = None
    game_mode: str = "4p-red-half"
    difficulties: List[str] = ["konten", "konten", "konten"]
    auto_riichi_tsumogiri: bool = True
    pov_seat: int = 0
    init_state: Optional[dict] = None
    steps: List[Dict[str, int]] = []
    score_start: Optional[StrictInt] = None
    max_choices: int = 2
    actual_idx: Optional[int] = None
    actual_label: Optional[str] = None


class ReviewPaipuReq(BaseModel):
    seat: Optional[int] = None
    filename: str = "paipu.json"
    content_b64: str


class MajsoulImportJobReq(BaseModel):
    paipu_id: Optional[str] = None
    content_b64: Optional[str] = None
    mode: str = "puzzle"  # "puzzle" | "mistakes" | "play"
    pov_seat: int = 0
    player_name: str = ""
    wall_mode: str = "original"  # "original" | "random"
    items: List[dict] = []


class MajsoulLoadTurnReq(BaseModel):
    job_id: str
    item_index: int = 0
    target_mode: str = "puzzle"  # "puzzle" | "play"
    wall_mode: Optional[str] = None  # override job wall_mode ("original" | "random")
    num_choices: int = 4
    difficulties: List[str] = ["konten", "konten", "konten"]
    background: bool = False
    explain_only: bool = False


class SavePaipuReq(BaseModel):
    category: str = "puzzle"  # "puzzle" | "play"
    payload: dict


class OpenSavedMajsoulReq(BaseModel):
    entry_id: str
    mode: str = "mistakes"  # "mistakes" | "puzzle" | "play"
    pov_seat: Optional[int] = None
    item_index: Optional[int] = None  # if single turn from seat's bads list
    wall_mode: str = "original"


class AssociateReportReq(BaseModel):
    entry_id: str
    url: str


class ImportPaipuUrlReq(BaseModel):
    url: str
    provider: str = "local"  # Never submit a shared link to a third party implicitly.


class DeepAnalysisReq(BaseModel):
    puzzle_id: Optional[str] = None
    replay: Optional[dict] = None
    ranked: Optional[List[dict]] = None
    n_rollouts: Optional[int] = None
    picked_option_key: Optional[StrictInt] = None
    perspective: Literal["public", "original"] = "public"
    horizon: Literal["hand", "match"] = "hand"
    smart: bool = False
    seconds: Literal[0,30,60,120,300,600] = 0


_import_lock = threading.Lock()
_paipu_cache: "OrderedDict[str, dict]" = OrderedDict()
_import_jobs: "OrderedDict[str, dict]" = OrderedDict()


def _cache_paipu_game(game: dict) -> str:
    pid = uuid.uuid4().hex[:12]
    with _import_lock:
        _paipu_cache[pid] = game
        while len(_paipu_cache) > 20:
            _paipu_cache.popitem(last=False)
    return pid


def _get_cached_paipu(paipu_id: Optional[str], content_b64: Optional[str]) -> tuple:
    with _import_lock:
        if paipu_id and paipu_id in _paipu_cache:
            _paipu_cache.move_to_end(paipu_id)
            return paipu_id, _paipu_cache[paipu_id]
    if content_b64:
        try:
            raw_bytes = base64.b64decode(content_b64)
            game = load_paipu_bytes(raw_bytes)
        except (ValueError, TypeError, IndexError, KeyError) as exc:
            raise HTTPException(400, "导入牌谱失败，请检查格式和各局开局信息。") from exc
        pid = _cache_paipu_game(game)
        return pid, game
    raise HTTPException(status_code=404, detail="牌谱缓存已过期，请在雀魂页面重新点开该牌谱后再导入")


def _watercolor_installed() -> bool:
    """Only advertise a complete locally installed set to the renderer."""
    folder = os.path.join(STATIC_DIR, "tiles", "watercolor-v5")
    try:
        with os.scandir(folder) as entries:
            names = {entry.name for entry in entries if entry.is_file()}
    except OSError:
        return False
    return all(f"{n}{suit}.png" in names for suit in "mps" for n in range(10)) and all(
        f"{n}z.png" in names for n in range(1, 8)
    )


@app.get("/")
def index():
    with open(os.path.join(STATIC_DIR, "index.html"), "r", encoding="utf-8") as f:
        html = f.read()
    if _watercolor_installed():
        html = html.replace("</head>", '<meta name="watercolor-v5" content="installed"></head>', 1)
    if phone_access.current.get():
        html = html.replace('<html lang="zh-CN">', '<html lang="zh-CN" data-phone="true">', 1)
    html = html.replace("</head>", '<meta name="miai-service" content="integrated"><meta name="miao-fixed-pin" content="1"></head>', 1)
    html = re.sub(r"\?v=[^\"']+", f"?v={APP_VERSION}", html)
    html = re.sub(
        r'(<span id="brandVer"[^>]*>)v[^<]+(</span>)',
        rf"\g<1>v{APP_VERSION}\g<2>",
        html,
        count=1,
    )
    # The desktop launcher needs the running process version even if the
    # user replaced index.html or changed the visible product name.
    return HTMLResponse(content=html, headers={
        "Cache-Control": "no-cache", DESKTOP_VERSION_HEADER: APP_VERSION,
    })


@app.get("/favicon.ico")
def favicon():
    return FileResponse(os.path.join(STATIC_DIR, "icon.ico"), media_type="image/x-icon",
                        headers={"Cache-Control": "no-cache"})


def _local_userscript(source: str, version: str) -> str:
    """Publish only this local release. The fourth component is for script-only fixes."""
    head, sep, body = source.partition("// ==/UserScript==")
    url = "http://127.0.0.1:8765/konten-dojo.user.js"
    tags = re.findall(r"^//[ \t]+@(updateURL|downloadURL)[ \t]+(\S+)", head, re.M | re.I)
    versions = re.findall(r"^//[ \t]+@version[ \t]+(\S+)", head, re.M)
    if (not sep or len(tags) != 2 or dict(tags) != {"updateURL": url, "downloadURL": url}
            or len(versions) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", versions[0])
            or not re.fullmatch(r"\d+\.\d+\.\d+", version)
            or f"const VERSION = '{versions[0]}';" not in body):
        raise HTTPException(409, "复盘脚本来源或版本异常，已暂停发布，请核对本机脚本。")
    old = versions[0]
    # An older still-running server must not downgrade a newer file on disk.
    if tuple(map(int, old.split(".")[:3])) < tuple(map(int, version.split("."))):
        new = version + ".0"
        head = re.sub(r"^(//[ \t]+@version[ \t]+)\S+", lambda m: m[1] + new, head, flags=re.M)
        body = body.replace(f"const VERSION = '{old}';", f"const VERSION = '{new}';", 1)
    return head + sep + body


@app.get("/konten-dojo.user.js")
def userscript_file():
    script_path = os.path.join(BASE_DIR, "scripts", "konten-dojo.user.js")
    if not os.path.isfile(script_path):
        raise HTTPException(status_code=404, detail="未找到油猴脚本文件")
    with open(script_path, encoding="utf-8-sig", newline="") as file:
        content = _local_userscript(file.read(), APP_VERSION)
    return Response(
        content,
        media_type="application/javascript; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/models")
def api_models():
    return miai_policy.status()


@app.get("/api/state")
def api_state(existing: bool = False):
    # Looking at the simulation tab must not create a default game.
    with _session_lock:
        if existing and _current_game() is None:
            return None
        st = _play_request(None, "get_ui_state")
    st["models"] = api_models()
    st["model_device"] = MiaiModel.get().device_label
    st["deep_rollouts"] = ROLLOUTS
    return st


@app.post("/api/new_game")
def api_new_game(req: NewGameReq, expected: StateToken = None):
    sess = GameSession(req.game_mode, req.difficulties, req.auto_riichi_tsumogiri, ruleset="mjsoul")
    state = sess.get_ui_state()
    _replace_game(expected, sess)
    return state


@app.post("/api/action")
def api_action(req: ActionReq, expected: StateToken = None):
    return _play_request(expected, "apply_human_action", req.action_idx)


@app.post("/api/undo")
def api_undo(expected: StateToken = None):
    return _play_request(expected, "undo_last_human_action")


@app.post("/api/step_bot")
def api_step_bot(expected: StateToken = None):
    return _play_request(expected, "step_one_bot")


@app.post("/api/next_round")
def api_next_round(expected: StateToken = None):
    return _play_request(expected, "continue_next_round")


@app.post("/api/hint")
def api_hint(expected: StateToken = None):
    return _play_request(expected, "get_miai_hint")


@app.post("/api/set_difficulty")
def api_set_difficulty(req: DiffReq, expected: StateToken = None):
    return _play_request(expected, "set_difficulties", req.difficulties)


@app.post("/api/puzzle")
def api_puzzle(req: PuzzleReq):
    try:
        return get_puzzle_bank().get_puzzle(req.stage, req.num_choices, on_demand=True)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/puzzle_analysis/{puzzle_id}")
def api_puzzle_analysis(puzzle_id: str):
    return get_puzzle_bank().get_analysis(puzzle_id)


@app.post("/api/puzzle_deep_analysis")
def api_puzzle_deep_analysis(req: DeepAnalysisReq):
    try:
        return get_puzzle_bank().start_deep_analysis(
            puzzle_id=req.puzzle_id,
            replay=req.replay,
            ranked=req.ranked,
            n_rollouts=ROLLOUTS,
            picked_option_key=req.picked_option_key,
            perspective=req.perspective,
            horizon=req.horizon,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/puzzle_cancel_analysis")
def api_puzzle_cancel_analysis(analysis_id: Optional[str] = None, preview_id: Optional[str] = None):
    if preview_id is not None:
        return get_puzzle_bank().cancel_preview(preview_id)
    return get_puzzle_bank().cancel_active_analysis(analysis_id=analysis_id)


@app.post("/api/import_game")
def api_import_game(req: ImportGameReq, expected: StateToken = None):
    sess = GameSession(
        req.game_mode,
        _normalize_diffs(req.difficulties),
        req.auto_riichi_tsumogiri,
        seed=req.seed,
        human_seat=req.pov_seat,
        init_state=req.init_state,
        ruleset=req.ruleset,
    )
    state = sess.replay_from_steps(req.steps, req.score_start)
    _replace_game(expected, sess)
    return state


@app.post("/api/import_as_puzzle")
def api_import_as_puzzle(req: ImportGameReq):
    try:
        return get_puzzle_bank().build_puzzle_from_replay(
            on_demand=True,
            seed=req.seed,
            game_mode=req.game_mode,
            pov_seat=req.pov_seat,
            steps=req.steps,
            difficulties=_normalize_diffs(req.difficulties),
            max_choices=req.max_choices,
            init_state=req.init_state,
            ruleset=req.ruleset,
            original_cut=req.original_cut,
            must_include_idx=req.actual_idx,
            must_include_label=req.actual_label,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _publish_review(entry, raw, game, ledger, record=None):
    """An unavailable optional review never invalidates the underlying archive."""
    if entry.get("source") != "majsoul" or entry.get("room_id") != 12 or entry.get("converted"):
        return None
    try:
        import training_model as teacher
        uid = entry.get("ms_uuid")
        if record is None:
            record = teacher.catalog().get(uid)
        if record and record.get("uuid") == uid:
            teacher.engine.publish_scored(record, entry, raw, game, ledger)
            return teacher.summary(entry, {uid:record})
    except Exception as exc:
        print(f"[单场复盘] 已保留四家评分，逐巡页可补算。{type(exc).__name__}", flush=True)
    return None


def _store_turns(entry, raw, game, rows):
    if not entry or entry.get("source") != "majsoul" or entry.get("pov_seat") not in rows:
        return
    try:
        # The store may return an existing native log for an incoming conversion.
        if analysis_cache.source_bytes(entry) == raw:
            ledger = analysis_cache.analyze(entry, raw, game=game, decisions=rows[entry["pov_seat"]])
            if lead := _publish_review(entry, raw, game, ledger):
                # Display metadata is attached only to this response, never the index.
                entry["lead"] = lead
    except Exception as exc:
        # The archive is authoritative and can always be reprocessed later.
        print(f"[逐巡缓存] 已保留原牌谱，可在补谱页重试。{type(exc).__name__}", flush=True)


def _sync_archive(raw, match):
    """Background imports never evict the active player's interactive review."""
    game = load_paipu_bytes(raw)
    if (game.get("game_mode") != "4p-red-half" or game.get("ruleset") != "mjsoul"
            or game.get("seat_detected") is not True or game.get("pov_seat") != match["seat"]):
        raise ValueError("原谱缺少已确认的本人视角。")
    rows = {}
    with get_puzzle_bank().pause_background(review=True):
        result = evaluate_all_seats(game, model=MiaiModel.get(), decision_rows=rows)
    if result.get("pov_seat") != match["seat"] or match["seat"] not in rows:
        raise ValueError("本场视角未通过复核。")
    entry = paipu_store.archive_majsoul(raw, result, source_uuid=match["uuid"], insert_only=True)
    ledger = analysis_cache.analyze(entry, raw, game=game, decisions=rows[match["seat"]])
    _publish_review(entry, raw, game, ledger, match)
    return entry


account_sync.manager.importer = _sync_archive


def _review_seat(game, requested):
    if requested is not None and (type(requested) is not int or requested not in range(4)):
        raise ReplayIssue("请指定 0 至 3 的座位。")
    if requested is None and game.get("seat_detected") is False:
        raise HTTPException(409, {"code": "choose_seat", "players": game["players"],
                                  "message": "未识别本人，请确认复盘座位。手选视角不计入本人统计。"})
    if requested is not None:
        if requested != game.get("pov_seat"):
            game["seat_detected"] = False
        game["pov_seat"] = requested


def _review_and_archive_paipu(
    raw_bytes: bytes,
    *,
    source_uuid: str = "",
    source: str = "majsoul",
    pov_override: Optional[int] = None,
    upgrade_id: str = "",
    recorded=None,
) -> tuple[dict, Optional[dict]]:
    """Unified review + cache + archive pipeline shared by Tampermonkey upload and URL import."""
    game = load_paipu_bytes(raw_bytes)
    validate_for_score(game)
    _review_seat(game, pov_override)
    pid = _cache_paipu_game(game)
    rows = {}
    if recorded is not None:
        res = evaluate_all_seats(game, recorded=recorded)
    else:
        with get_puzzle_bank().pause_background(review=True):
            res = evaluate_all_seats(game, model=MiaiModel.get(), decision_rows=rows)
    if pov_override is not None:
        res["pov_seat"] = pov_override
        res["seat_confirmed"] = True
    res["paipu_id"] = pid
    entry = None
    try:
        extra = {"upgrade_id": upgrade_id} if upgrade_id else {}
        entry = paipu_store.archive_majsoul(raw_bytes, res, source_uuid=source_uuid, source=source, **extra)
        res["archived_id"] = entry["id"]
        if recorded is None:
            _store_turns(entry, raw_bytes, game, rows)
    except paipu_store.UpgradeConflict:
        raise
    except Exception as arch_exc:
        print(f"[牌谱归档] 自动归档跳过: {arch_exc}", flush=True)
    return res, entry


@app.post("/api/review_all_seats")
def api_review_all_seats(req: ReviewPaipuReq):
    try:
        raw_bytes = base64.b64decode(req.content_b64)
        res, entry = _review_and_archive_paipu(raw_bytes, source="majsoul", pov_override=req.seat)
        if not entry:
            raise HTTPException(503, "牌谱未能保存，请检查本机存储。")
        return res
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/play_mistakes")
def api_play_mistakes(expected: StateToken = None, scope: Literal["round", "match"] = "round"):
    """Pin the prefix and the actual legal options before a wrong move."""
    with _session_lock:
        session = get_session()
        with session.lock:
            _check_token(session, expected)
            if scope == "round" and not session.pending_round_summary:
                raise HTTPException(409, "本局尚未结算。")
            if scope == "match" and not session.env.done():
                raise HTTPException(409, "本场尚未结束。")
            hand = session.human_stats["rounds"] if scope == "round" else None
            seat = session.human_seat
            items = miai_live.mistakes(session._ledger, seat, hand)
            if not items:
                raise HTTPException(404, "没有可重练的恶手。")
            labels = {r["idx"]:r["label"] for r in session.export_full_game_mjai()["rounds"]}
            for item in items:
                item["label"] = labels[item["round_idx"]]
            snap = session.retry_snapshot()
            jid = uuid.uuid4().hex[:12]
            info = dict(job_id=jid, mode="mistakes", pov_seat=seat, player_name=session.names[seat],
                        room="喵之一手", wall_mode="original", items=items, live_miai=True)
    with _import_lock:
        _import_jobs[jid] = dict(info, game={"dojo_replay":snap})
        while len(_import_jobs) > 30:
            _import_jobs.popitem(last=False)
    return info


@app.post("/api/review_current_play")
def api_review_current_play(expected: StateToken = None, retry_archive: bool = False):
    sess = get_session()
    # Coalesce duplicate clicks without holding up the next game during inference.
    with sess._review_lock:
        with _session_lock, sess.lock:
            _check_token(_current_game(), sess.state_token)
            _check_token(sess, expected)
            if not sess.env.done():
                raise HTTPException(status_code=400, detail="当前对局尚未终局")
            cache = sess._full_review_cache
            if cache is not None and (not retry_archive or cache.get("archived_id")):
                return cache
            token, uid, pov = sess.state_token, sess._match_uid, sess.human_seat
            payload = sess.export_full_game_mjai()
            recorded = list(sess._ledger)
            payload["dojo_replay"] = sess.retry_snapshot()
        try:
            if not payload.get("rounds"):
                raise ValueError("对局记录为空")
            raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            res, _ = _review_and_archive_paipu(
                raw_bytes, source_uuid=uid, source="dojo", pov_override=pov, recorded=recorded,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"终局四家复盘失败：{exc}") from exc
        with _session_lock, sess.lock:
            _check_token(_current_game(), token)
            sess._full_review_cache = res
            return res


def _include_improvements(entry, raw=None):
    """Read-only compatibility for scored games outside the personal Jade catalog."""
    if (entry.get("category")!="majsoul" or entry.get("score_version")!=SCORE_VERSION
            or entry.get("model_tag")!=MiaiModel.tag or entry.get("source")!="majsoul"):
        return
    seats = entry.get("seats")
    if not isinstance(seats, list):
        return
    seat = next((s for s in seats if isinstance(s, dict) and s.get("seat")==entry.get("pov_seat")), None)
    if not seat or "improvements" in seat:
        return
    try:
        import analysis_cache
        if raw is None:
            raw=analysis_cache.source_bytes(entry)
        ledger=analysis_cache.get(entry,raw)
        if (not ledger or ledger.get("primary")!=MiaiModel.tag or ledger.get("pov_seat")!=seat["seat"]
                or ledger.get("digest")!=hashlib.sha256(raw).hexdigest()):
            return
        hands={r["round_idx"]:r for r in ledger["rounds"]}
        seat["improvements"]=[paipu_store.turn_item(r,hands[r["round_idx"]]) for r in ledger["decisions"]
                              if not r.get("pending_teacher") and not r["is_best"] and not r["is_bad"]]
    except (KeyError,OSError,ValueError,TypeError):
        return


@app.get("/api/paipu/table_round")
def api_table_round(entry_id: str, hand: int = 1):
    try:
        return match_room.playback(entry_id, hand)
    except FileNotFoundError:
        raise HTTPException(404, "这场牌谱已不在本机。") from None
    except (OSError, ValueError, TypeError, KeyError, IndexError, StopIteration):
        raise HTTPException(400, "无法还原这局，请检查本地全局存档。") from None


@app.get("/api/paipu/list")
def api_paipu_list(category: str = "all", study: bool = False):
    try:
        entries = paipu_store.list_entries(category)
        entries.sort(key=paipu_store.library_order, reverse=True)
    except (ValueError, OSError) as exc:
        raise HTTPException(503, "无法读取本机牌谱索引，已保留原文件。请检查 replays/index.json 和目录权限后重试。") from exc
    import training_model as teacher
    records=teacher.catalog() if entries else {}
    for e in entries:
        e["section"] = paipu_store.library_section(e)
        e["batch_eligible"] = rescore_batch.eligible(e)
        if lead:=teacher.summary(e,records):
            e["lead"]=lead
        elif study:
            _include_improvements(e)
    response = {"entries": entries}
    if study:
        response.update(study_catalog.current(entries if category in ("all","majsoul") else None))
        from player_profile import OWNER
        if OWNER:
            response["trend_profile"] = dict(owner=OWNER, account=paipu_store.account_key(OWNER))
        own, _ = growth_report.personal_data(entries, response)
        eligible = {e["id"] for e in own}
        for entry in entries:
            entry["personal_match"] = entry["id"] in eligible
        response["sequence_featured"] = sequence_review.featured(entries)
        # Never attach a particular browser session or access token to an archive.
        try:
            progress = review_queue.prior(entries,study_progress.read_all())
        except (ValueError, OSError):
            response["study_error"] = "复习记录暂时无法读取，已暂停排题以保护原有记录。"
            return response
        response.update(study_day=date.today().isoformat(), study_rows={})
        for entry in entries:
            for key, bad in _study_items(entry):
                bad["study_key"] = key
                if key in progress:
                    response["study_rows"][key] = progress[key]
    return response


_study_items = review_queue.items


class StudyLoadReq(BaseModel):
    entry_id: str
    key: str


class StudyAnswerReq(BaseModel):
    entry_id: str
    token: str
    action_idx: Optional[StrictInt] = None
    assisted: bool = False


def _study_bad(entry, key):
    bad = next((b for k, b in _study_items(entry) if k == key), None)
    if bad is None:
        raise HTTPException(409, "题目或评分已更新，请返回复习列表重新选题。")
    return bad


class _StudySpecCache:
    """One short-lived CPU replay spec. Never cache a ticket or a scored puzzle."""

    def __init__(self):
        self._cv = threading.Condition()
        self._building = None
        self._cached = None

    def _fresh(self, identity):
        if self._cached and time.monotonic() >= self._cached[2]:
            self._cached = None
        return self._cached is not None and self._cached[0] == identity

    def prepare(self, identity, build):
        with self._cv:
            if self._fresh(identity):
                return True
            if self._building is not None:
                return False  # No backlog, even with multiple tabs.
            self._building = identity
            self._cached = None
        spec = None
        try:
            spec = build()
            return True
        finally:
            with self._cv:
                if spec is not None:
                    self._cached = (identity, spec, time.monotonic() + 300)
                self._building = None
                self._cv.notify_all()

    def take(self, identity):
        with self._cv:
            # A rapid click can coincide with finishing the exact same replay.
            # Never wait for another user's position or a slow background job.
            self._cv.wait_for(lambda: self._building != identity, timeout=0.2)
            if not self._fresh(identity):
                return None
            spec = self._cached[1]
            self._cached = None
            return spec


_study_specs = _StudySpecCache()


def _study_source(req):
    try:
        entry, raw = paipu_store.load_entry_bytes(req.entry_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "这份牌谱已移除，请返回复习列表。") from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(503, "无法读取本机牌谱或索引，请检查文件后重试。") from exc
    bad = _study_bad(entry, req.key)
    try:
        previous = review_queue.prior([entry],study_progress.read_all()).get(req.key)
    except (ValueError, OSError) as exc:
        raise HTTPException(503, "复习记录暂时无法读取。") from exc
    today = date.today()
    if previous and previous["due"] > today.isoformat():
        raise HTTPException(409, "这道题已安排下次复习，返回列表可刷新进度。")
    # The event key includes archive, seat, model, scoring version and action.
    # A replacement file at the same path must invalidate prepared state too.
    return entry, raw, bad, (req.key, hashlib.sha256(raw).digest(), today)


def _study_spec(entry, raw, bad):
    try:
        game = load_paipu_bytes(raw)
    except Exception as exc:
        raise HTTPException(409, "无法还原这份牌谱，请核对原文件。") from exc
    if game["ruleset"] != "mjsoul":
        raise HTTPException(409, "牌谱规则已变化，请在详情中重新评分。")
    if entry.get("source")=="dojo":
        snapshot=json.loads(raw).get("dojo_replay")
        if not snapshot:
            raise HTTPException(409,"本局缺少可核对的全局存档。")
        return {"recorded_game":snapshot}
    return _majsoul_turn_spec(game, bad, entry["pov_seat"], "original")


@app.post("/api/study/prepare")
def api_study_prepare(req: StudyLoadReq):
    entry, raw, bad, identity = _study_source(req)
    return {"prepared": _study_specs.prepare(identity, lambda: _study_spec(entry, raw, bad))}


@app.post("/api/study/load")
def api_study_load(req: StudyLoadReq):
    # Recheck the current archive, eligibility and due date even after preparation.
    entry, raw, bad, identity = _study_source(req)
    spec = _study_specs.take(identity) or _study_spec(entry, raw, bad)
    job = {"job_id": "", "mode": "puzzle", "pov_seat": entry["pov_seat"],
           "items": [bad], "player_name": "", "room": entry.get("room", ""), "wall_mode": "original"}
    if "recorded_game" in spec:
        job["live_miai"]=True
        puzzle=_load_turn(MajsoulLoadTurnReq(job_id="",num_choices=0),job,{"dojo_replay":spec["recorded_game"]})
    else:
        puzzle = _load_turn(MajsoulLoadTurnReq(job_id="", num_choices=0), job, None, spec=spec)
    choices = puzzle["all_legal"]
    actual = next((o for o in choices if o.get("is_actual")), None)
    if (not actual or actual["label"] != bad["actual"]
            or actual.get("action_slot", actual["action_idx"]) != bad["actual_idx"]):
        raise HTTPException(409, "原局动作与当前题目不符，请重新评分。")
    # Check the current policy against the archived decision.
    def native(o):
        return o["q"]
    best_q = max(native(o) for o in choices)
    # Allow ties and small numerical variation, but never present a position
    # as an error when the current model no longer grades it as one.
    if (not any(o["label"] == bad["best"] and native(o) == best_q for o in choices)
            or best_q - native(actual) < Q_BAD_MIN):
        raise HTTPException(409, "首选或恶手等级已变化，请在牌谱详情重新评分。")
    try:
        puzzle["study_token"] = study_progress.mint(req.key, puzzle, source=raw)
    except ValueError as exc:
        raise HTTPException(409, "无法校验复习题的合法候选，请重新评分。") from exc
    return puzzle


@app.post("/api/study/answer")
def api_study_answer(req: StudyAnswerReq):
    try:
        key, verdict = study_progress.resolve(req.token, req.action_idx, req.assisted)
    except ValueError as exc:
        raise HTTPException(409, "本题已过期或动作无效，请重新打开个人复习。") from exc
    try:
        with paipu_store.locked_entry_bytes(req.entry_id) as (entry, raw):
            _study_bad(entry, key)
            row, changed = study_progress.record(key, verdict, token=req.token, source=raw)
    except FileNotFoundError as exc:
        raise HTTPException(404, "这份牌谱已移除，请返回复习列表。") from exc
    except study_progress.StaleQuestion as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "未能保存复习进度，请检查本机存储后重试。") from exc
    return {"key": key, "row": row, "changed": changed}


@app.post("/api/paipu/save")
def api_paipu_save(req: SavePaipuReq):
    if phone_access.current.get():
        hand = req.payload.get("round")
        turn = hand.get("turn") if isinstance(hand, dict) else None
        if (req.category not in ("play","puzzle") or type(turn) is not int
                or not 0 <= turn <= 500 or not isinstance(hand.get("label"),str)
                or not isinstance(req.payload.get("replay"),dict)):
            raise HTTPException(400,"手机局面不完整，请等待牌面就绪再存局。")
    try:
        entry = paipu_store.save_dojo_snapshot(req.payload, req.category)
        return {"ok": True, "entry": entry}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/paipu/file/{entry_id}")
def api_paipu_file(entry_id: str):
    try:
        meta, raw = paipu_store.load_entry_bytes(entry_id)
        import json as _json
        return {"meta": meta, "payload": _json.loads(raw.decode("utf-8"))}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/paipu/impact/{entry_id}")
def api_paipu_impact(entry_id: str):
    from replay_files import impact
    try:
        entry, raw = paipu_store.load_entry_bytes(entry_id)
        # Old v2 items can still have progress even though they are not in
        # the current exercise queue. Count the retained keys in the preview.
        source = (dict(entry, ledger_version=LEDGER_VERSION)
                  if entry.get("ledger_version") == "ledger-v2" else entry)
        return impact(entry, raw, list(review_queue.items(source)), study_progress.read_all())
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "无法核对关联项，未删除。请刷新后重试。") from exc


@app.get("/api/paipu/trash")
def api_paipu_trash():
    from replay_files import label
    try:
        return {"ok": True, "entries": [dict(id=e["id"], label=label(e), at=e["trashed_at"], section=paipu_store.library_section(e))
                                        for e in paipu_store.trash_entries()]}
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "无法读取回收站，请检查本机索引。") from exc


@app.post("/api/paipu/restore/{entry_id}")
def api_paipu_restore(entry_id: str):
    try:
        if not paipu_store.restore_entry(entry_id):
            raise HTTPException(404, "已恢复或记录不存在，请刷新。")
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "恢复失败，记录仍保留。请检查原文件和目录权限。") from exc
    return {"ok": True}


@app.get("/api/paipu/export/{entry_id}")
def api_paipu_export(entry_id: str, mode: Literal["full", "share"], seat: int):
    import replay_files
    try:
        meta, raw = paipu_store.load_entry_bytes(entry_id)
        return replay_files.export(meta, raw, mode, seat)
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise HTTPException(400, "所选牌谱不可读或格式不完整，无法导出。") from exc


@app.delete("/api/paipu/{entry_id}")
def api_paipu_delete(entry_id: str, expected: str = ""):
    try:
        ok = paipu_store.delete_entry(entry_id, expected)
    except (ValueError, OSError) as exc:
        raise HTTPException(503, "未能更新牌谱索引，已保留原牌谱。请检查本机存储后重试。") from exc
    if not ok:
        raise HTTPException(status_code=404, detail="未找到该牌谱记录")
    return {"ok": True}


_remote_import_lock = threading.Lock()


def _saved_match(record_id):
    saved = None
    for entry in paipu_store.list_entries("majsoul"):
        if record_id in (entry.get("ms_uuid"), entry.get("report_key")):
            if not entry.get("converted"):
                import training_model as teacher
                if lead := teacher.summary(entry, teacher.catalog()):
                    entry["lead"] = lead
                return {"ok": True, "entry": entry, "cached": True}
            if saved is None:
                saved = {"ok": True, "entry": entry, "cached": True}
    return saved


def _archive_import(record, record_id="", selected=None):
    # Use original IDs when available, otherwise hash the game, never the report URL.
    record_id = record_id or record.pop("_ms_uuid", "")
    if not record_id:
        content = json.dumps(record["log"], separators=(",", ":")).encode()
        record_id = "review-" + hashlib.sha256(content).hexdigest()
    seat = record.get("_target_actor")
    if selected is not None and (type(selected) is not int or selected not in range(4)):
        raise ReplayIssue("请指定 0 至 3 的座位。")
    if existing := _saved_match(record_id):
        view = selected if selected is not None else seat
        if view is not None and view != existing["entry"]["pov_seat"]:
            return dict(existing, view_seat=view)
        return existing
    rule = str((record.get("rule") or {}).get("disp") or "")
    kind = "东风" if ("東" in rule or "东" in rule) and "南" not in rule else (
        "半庄" if any(v in rule for v in ("南", "半庄", "半荘")) else "四麻")
    room = next((cn for cn, jp in (("王座", "王座"), ("玉", "玉"), ("金", "金"),
                                    ("银", "銀"), ("铜", "銅"))
                 if jp + "の間" in rule or cn + "之间" in rule), None)
    room_label = room + "之间" if room else "检讨报告"
    record["dojo_majsoul"] = {
        "uuid": record_id, "room": room_label + " · " + kind,
        "seat": seat if seat is not None else selected, "seat_detected": seat is not None,
    }
    payload = json.dumps(record, ensure_ascii=False, allow_nan=False).encode()
    try:
        review, entry = _review_and_archive_paipu(payload, source_uuid=record_id, pov_override=selected)
    except (ReplayIssue, paipu_store.UpgradeConflict) as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(422, "Miai C 无法完成评分，请确认模型已就绪且牌谱使用标准四麻规则。") from exc
    except (IndexError, TypeError, KeyError, ValueError, OverflowError) as exc:
        raise HTTPException(400, "无法还原这份牌谱，请确认它是未筛选的标准四麻完整牌谱。") from exc
    if not entry:
        raise HTTPException(500, "复盘已完成，但牌谱写入失败，请检查本地磁盘和目录权限。")
    return {"ok": True, "entry": entry, "review": review, "cached": False}


@app.post("/api/paipu/associate_report")
def api_associate_report(req: AssociateReportReq):
    try:
        share = majsoul_fetch.parse_share(req.url)
        entry = paipu_store.associate_report(req.entry_id, share.uuid)
        return {"ok": True, "entry": entry}
    except (ValueError, majsoul_fetch.FetchError) as exc:
        raise HTTPException(400, str(exc)) from None


def _import_local_replay(raw, upgrade_id="", selected=None):
    # A backup carries only a viewing preference. Never trust its provenance,
    # account, score, or a nested envelope. Run the normal parser and scorer.
    if raw.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"{"):
        try:
            doc = json.loads(raw)
        except ValueError:
            doc = {}
        if doc.get("format") == replay_files.FORMAT:
            raw, view = replay_files.unpack(doc)
            if not upgrade_id:
                existing = paipu_store.matching_archive(raw)
                if existing:
                    return dict(ok=True, entry=existing, cached=True, view_seat=view)
            result = _import_original(raw, upgrade_id, view)
            return dict(result, view_seat=view)
        if doc.get("format") == "miao-public-actions-1":
            raise ValueError("脱敏摘要不能还原整场，请使用完整备份。")
    if len(raw) > replay_files.LIMIT:
        raise ValueError("原始牌谱不能超过 24 MiB。")
    return _import_original(raw, upgrade_id, selected)


def _import_original(raw, upgrade_id, selected):
    """Keep standalone logs distinct from reports converted from Mahjong Soul."""
    if raw.startswith(b"\x1f\x8b"):
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
                raw = f.read(24 * 1024 * 1024 + 1)
        except (OSError, EOFError) as exc:
            raise ValueError("无法解压这份牌谱。") from exc
        if len(raw) > 24 * 1024 * 1024 or raw.startswith(b"\x1f\x8b"):
            raise ValueError("请使用解压后小于 24 MiB 的单层牌谱文件。")
    raw = raw.removeprefix(b"\xef\xbb\xbf").lstrip()
    fmt = detect_paipu_format(raw)
    if upgrade_id:
        if fmt != "majsoul":
            raise ValueError("补原谱需要同一场雀魂原生 JSON 文件。")
        native = json.loads(raw)
        candidate = next((e for e in paipu_store.list_entries("majsoul") if e["id"] == upgrade_id), None)
        if (not candidate or not candidate.get("converted") or not native.get("uuid")
                or native["uuid"] != candidate.get("ms_uuid") or not majsoul_fetch.GAME_ID.fullmatch(str(native["uuid"]))):
            raise ValueError("原谱与所选报告的对局编号不符，请检查关联链接。已保留原记录。")
    if fmt == "unknown":
        return _archive_import(mjai_report.extract_report(raw), selected=selected)
    source = {"tenhou_xml": "tenhou", "dojo_mjai": "dojo"}.get(fmt, "majsoul")
    record_id = ""
    if fmt == "tenhou_json":
        data = json.loads(raw)
        if "split_logs" in data:
            return _archive_import(mjai_report.extract_report(raw), selected=selected)
        if any(isinstance(hand, list) and len(hand) > 2 and not hand[2] for hand in data["log"]):
            raise ReplayIssue("缺少宝牌指示牌，请更换完整牌谱。")
        if isinstance(data.get("dojo_tenhou"), dict) and not data.get("dojo_majsoul"):
            data["_target_actor"] = data["dojo_tenhou"].get("seat")
        record = mjai_report.clean_record(data)
        origin = data.get("dojo_majsoul")
        if isinstance(origin, dict):
            seat = origin.get("seat")
            if origin.get("seat_detected") is False:
                record.pop("_target_actor", None)
            elif type(seat) is int and seat in range(4):
                record["_target_actor"] = seat
        for candidate in (data.get("_ms_uuid"), data.get("ref"), data.get("log_id"),
                          origin.get("uuid") if isinstance(origin, dict) else None):
            if isinstance(candidate, str) and (match := majsoul_fetch.GAME_ID.fullmatch(candidate)):
                record_id = match["uuid"].lower()
                break
        rule = str((record.get("rule") or {}).get("disp") or "")
        if record_id or isinstance(origin, dict) or re.search(r"雀魂|の間|之间", rule):
            return _archive_import(record, record_id, selected)
        # A local Tenhou file does not become a converted Mahjong Soul
        # report just because it uses the same portable log representation.
        source = "tenhou"
        raw = json.dumps(record, ensure_ascii=False, allow_nan=False).encode()
    if source == "tenhou":
        record_id = "tenhou-" + hashlib.sha256(raw).hexdigest()
        if existing := _saved_match(record_id):
            if selected is not None and selected not in range(4):
                raise ReplayIssue("请指定 0 至 3 的座位。")
            return dict(existing, view_seat=selected) if selected is not None else existing
    try:
        review, entry = _review_and_archive_paipu(raw, source_uuid=record_id, source=source, upgrade_id=upgrade_id, pov_override=selected)
    except (ReplayIssue, paipu_store.UpgradeConflict):
        raise
    except (IndexError, KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("无法还原这份牌谱，请确认它是标准四麻完整牌谱。") from exc
    if not entry:
        raise HTTPException(500, "复盘已完成，但牌谱写入失败，请检查本地目录。")
    return {"ok": True, "entry": entry, "review": review, "cached": False}


@app.post("/api/paipu/import_report")
async def api_import_report(request: Request, upgrade_id: str = "", recent: bool = False, seat: Optional[int] = None):
    # Read the user-selected file locally. Do not serve markup or resolve embedded URLs.
    from starlette.concurrency import run_in_threadpool
    raw = bytearray()
    async for part in request.stream():
        if len(raw) + len(part) > 33 * 1024 * 1024:
            raise HTTPException(413, "报告文件过大，请选择小于 24 MiB 的 JSON 或经典 HTML。")
        raw.extend(part)
    try:
        if recent and len(raw) > replay_files.LIMIT:
            raise ValueError("原始牌谱不能超过 24 MiB。")
        if recent:
            return await run_in_threadpool(replay_intake.import_recent, bytes(raw), _import_local_replay)
        return await run_in_threadpool(_import_local_replay, bytes(raw), upgrade_id, seat)
    except (TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError) as exc:
        raise HTTPException(400, "牌谱结构无效，请检查四家座位、规则和完整事件。") from exc
    except OSError as exc:
        raise HTTPException(503, "本机牌谱存储不可用，请检查目录后重试。") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


def _import_remote_replay(raw, provider, selected=None):
    try:
        is_report = "mjai.ekyu.moe/" in raw.lower()
        if is_report:
            url = mjai_report.parse_report_url(raw)
            if provider != "report":
                raise HTTPException(400, "请在牌谱页确认导入检讨报告。")
        else:
            share = majsoul_fetch.parse_share(raw)
            if existing := _saved_match(share.uuid):
                return existing
            return {"ok": True, "needs_provider": True, "web_url": share.url}
        if not _remote_import_lock.acquire(blocking=False):
            raise HTTPException(409, "还有一份牌谱正在获取，请等它完成后再提交。")
        try:
            return _archive_import(mjai_report.fetch_report(url), selected=selected)
        finally:
            _remote_import_lock.release()
    except majsoul_fetch.FetchError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/paipu/import_url")
def api_paipu_import_url(req: ImportPaipuUrlReq, seat: Optional[int] = None):
    raw_url = (req.url or "").strip()
    if not raw_url or len(raw_url) > 4096:
        raise HTTPException(status_code=400, detail="请粘贴天凤、雀魂牌谱链接或检讨报告地址")
    if re.search(r"paipu=|maj-soul|mahjongsoul|雀魂牌[谱譜]|mjai[.]ekyu[.]moe", raw_url, re.I):
        return _import_remote_replay(raw_url, req.provider, seat)

    # Extract Tenhou log ID & optional tw=seat from URL or raw log ID
    log_id = None
    tw_seat: Optional[int] = None
    if "tenhou.net" in raw_url.lower():
        parsed = urllib.parse.urlparse(raw_url if "://" in raw_url else "https://" + raw_url)
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        if "log" in qs and qs["log"]:
            log_id = qs["log"][0].strip()
        if "tw" in qs:
            if len(qs["tw"]) != 1 or qs["tw"][0] not in ("0", "1", "2", "3"):
                raise HTTPException(400, "天凤 tw 必须是唯一的 0 至 3，或删去 tw 后手动选座。")
            tw_seat = int(qs["tw"][0])
    else:
        m = re.search(r"(\d{10}gm-[0-9a-f]{4}-[0-9a-f]{4,}-[0-9a-f]{8})", raw_url, re.I)
        if m:
            log_id = m.group(1)

    if not log_id:
        raise HTTPException(status_code=400, detail="未识别到有效的天凤牌谱链接（示例：https://tenhou.net/0/?log=...）")

    fetch_url = f"https://tenhou.net/0/log/?{urllib.parse.quote(log_id)}"
    try:
        http_req = urllib.request.Request(
            fetch_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) KontenDojo",
                "Accept-Encoding": "gzip",
            },
        )
        with urllib.request.urlopen(http_req, timeout=15) as resp:
            raw_bytes = resp.read()
        if raw_bytes[:2] == b"\x1f\x8b":
            raw_bytes = gzip.decompress(raw_bytes)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取天凤牌谱失败（请检查网络/代理）：{exc}")

    if not raw_bytes or b"<mjloggm" not in raw_bytes[:256]:
        raise HTTPException(status_code=400, detail="天凤返回内容不是有效的 .mjlog 牌谱（可能链接已失效或为三麻）")

    try:
        res, entry = _review_and_archive_paipu(
            raw_bytes,
            source_uuid=log_id,
            source="tenhou",
            pov_override=seat if seat is not None else tw_seat,
        )
        if not entry:
            raise HTTPException(503, "牌谱未保存，请检查本机存储。")
        return {"ok": True, "entry": entry, "review": res}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"天凤牌谱复盘失败：{exc}")


@app.post("/api/paipu/rescore")
def api_rescore(req: OpenSavedMajsoulReq, seat: Optional[int] = None):
    if not rescore_batch.queue.busy.acquire(False):
        raise HTTPException(409, "已有评分任务，请等待完成。")
    try:
        return _rescore(req, seat)
    finally:
        rescore_batch.queue.busy.release()


@app.get("/api/paipu/rescore_batch")
def batch_status():
    return rescore_batch.queue.status()


@app.post("/api/paipu/rescore_batch")
def batch_start(req: rescore_batch.Selection):
    return rescore_batch.queue.start(req, lambda key: _rescore(OpenSavedMajsoulReq(entry_id=key), None, batch=True))


@app.post("/api/paipu/rescore_batch/stop")
def batch_stop(req: rescore_batch.Stop):
    return rescore_batch.queue.stop(req.job)


def _rescore(req, seat, *, batch=False):
    started = time.monotonic()
    try:
        meta, raw = paipu_store.load_entry_bytes(req.entry_id)
        if batch and not rescore_batch.eligible(meta):
            raise ValueError("牌谱已变化，跳过本场。")
        if meta.get("category") != "majsoul":
            raise ValueError("仅支持完整牌谱重新评分")
        if meta.get("source") == "dojo" and meta.get("score_version") == miai_live.VERSION:
            raise ValueError("本场已按 Miai C 对战记录评分，保留原局判定。")
        game = load_paipu_bytes(raw)
        if batch and (game.get("source") != "雀魂" or (
                game.get("seat_detected") is True and game.get("pov_seat") != meta.get("pov_seat"))):
            raise ValueError("来源或本人视角不一致，请在详情中核对原谱。")
        if game.get("seat_detected") is False and not meta.get("seat_confirmed"):
            _review_seat(game, seat)
        elif seat is not None and seat != meta["pov_seat"]:
            raise ReplayIssue("此记录已有固定视角，请在详情中切换查看。")
        if "seat_detected" in game:
            game["seat_detected"] = (game["seat_detected"] is True
                                     and game.get("pov_seat") == int(meta["pov_seat"]))
        game["pov_seat"] = seat if seat is not None else int(meta["pov_seat"])
        rows = {}
        with get_puzzle_bank().pause_background(review=True):
            review = evaluate_all_seats(game, decision_rows=rows)
        if seat is not None:
            review["seat_confirmed"] = True
        entry = paipu_store.update_analysis(meta, review, expected_raw=raw)
        _store_turns(entry, raw, game, rows)
        return {"ok": True, "entry": entry, "review_ms": round((time.monotonic()-started)*1000)}
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/api/paipu/placement/{entry_id}")
def api_paipu_placement(entry_id: str):
    """Read one local log on demand. No re-scoring or changes to the index."""
    import replay_placement
    try:
        meta, raw = paipu_store.load_entry_bytes(entry_id)
        if meta.get("category") != "majsoul":
            raise ValueError("需要整场牌谱")
        return replay_placement.summary(raw)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="找不到本地牌谱") from exc
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail="牌谱点数信息不足，无法还原顺位") from exc


@app.post("/api/paipu/open_majsoul")
def api_paipu_open_majsoul(req: OpenSavedMajsoulReq):
    try:
        meta, raw = paipu_store.load_entry_bytes(req.entry_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if meta.get("category") != "majsoul":
        raise HTTPException(status_code=400, detail="该条目不是雀魂牌谱")
    try:
        game = load_paipu_bytes(raw)
        validate_for_score(game)
    except (ValueError, TypeError, IndexError, KeyError) as exc:
        raise HTTPException(400, str(exc) if isinstance(exc, ReplayIssue) else "存档无法还原，请检查格式和各局开局信息。") from exc
    pid = _cache_paipu_game(game)

    seats = [s for s in meta.get("seats") or [] if isinstance(s,dict) and type(s.get("seat")) is int]
    pov = int(req.pov_seat) if req.pov_seat is not None else int(meta.get("pov_seat", 0))
    if pov not in range(4):
        raise HTTPException(400, "请确认玩家座位。")
    s_rec = next((s for s in seats if s["seat"] == pov), None)
    personal = req.mode in ("miai_mistakes","miai_improve")
    improving = req.mode in ("improvements","miai_improve")
    column = "improvements" if improving else "bads"
    if improving and not personal:
        if not s_rec or s_rec.get("seat") != pov or meta.get("score_version") != SCORE_VERSION:
            raise HTTPException(409,"所选视角的逐巡评分已变化，请重新打开牌谱。")
        _include_improvements(meta, raw)
        if not s_rec.get(column):
            raise HTTPException(409,"此视角没有保存可改进巡目，请核对原谱。")
    if not s_rec or (not personal and not s_rec.get(column)):
        raise HTTPException(status_code=400, detail="该视角在本场没有可导入的恶手记录")

    if meta.get("source") == "dojo" and meta.get("score_version") == miai_live.VERSION:
        snapshot = json.loads(raw).get("dojo_replay")
        if snapshot:
            game = dict(game, dojo_replay=snapshot)
    cached = {}
    if personal:
        try:
            bads, cached = miai_live.personal_job(meta, game, raw, pov, "mid" if improving else "low")
        except (KeyError, ValueError, IndexError) as exc:
            raise HTTPException(409, "无法核对本场所选巡目，请刷新牌谱库。") from exc
    else:
        bads = list(s_rec[column])
        if pov==meta.get("pov_seat") and meta.get("source")=="majsoul":
            import training_model as teacher
            lookup=teacher.archive(meta,hashlib.sha256(raw).hexdigest())
            for bad in bads:
                if not isinstance(bad, dict) or "round_idx" not in bad or "ev_idx" not in bad:
                    continue
                key=(bad["round_idx"],bad["ev_idx"])
                if key in lookup and not lookup[key].get("delayed"):
                    cached[key]=lookup[key]
    if req.item_index is not None:
        idx = int(req.item_index)
        if idx < 0 or idx >= len(bads):
            raise HTTPException(status_code=400, detail="所选巡目不存在，请刷新牌谱库。")
        items = [bads[idx]]
    else:
        items = bads

    if not personal and meta.get("source") != "dojo":
        hands = {r["idx"]: r["events"] for r in game.get("rounds", [])}
        for item in items:
            if (not isinstance(item, dict) or type(item.get("round_idx")) is not int
                    or type(item.get("ev_idx")) is not int
                    or not 0 < item["ev_idx"] < len(hands.get(item["round_idx"], []))):
                raise HTTPException(400, "旧记录未保留可定位的巡目，请在详情中重新评分。")

    historical = not personal and not (
        meta.get("model_tag") == MiaiModel.tag and meta.get("score_version") == SCORE_VERSION
        and (meta.get("ledger_version") == LEDGER_VERSION or meta.get("source") == "dojo"))
    jid = uuid.uuid4().hex[:12]
    job = {
        "job_id": jid,
        "paipu_id": pid,
        "game": game,  # Pin the parsed replay for the whole job lifetime.
        "live_miai": bool(game.get("dojo_replay")),
        "miai_turns": cached,
        "review_keys": {(bad["round_idx"],bad["ev_idx"]):(key,bad["actual"],bad["best"])
                        for key,bad in _study_items(meta)} if pov==meta.get("pov_seat") else {},
        "review_id": req.entry_id, "review_hash": hashlib.sha256(raw).digest(),
        "review_grade": "mid" if improving else "low",
        "review_origin":dict(entry=req.entry_id,digest=hashlib.sha256(raw).hexdigest())
              if not historical and meta.get("source")=="majsoul" and pov==meta.get("pov_seat") else None,
        "mode": req.mode if req.mode in ("puzzle", "mistakes", "play") else "mistakes",
        "pov_seat": s_rec["seat"],
        "player_name": s_rec.get("name") or "",
        "room": meta.get("room") or "雀魂",
        "wall_mode": "random" if req.wall_mode == "random" else "original",
        "items": items,
    }
    with _import_lock:
        _import_jobs[jid] = job
        while len(_import_jobs) > 30:
            _import_jobs.popitem(last=False)
    return {
        "job_id": jid,
        "mode": job["mode"],
        "pov_seat": job["pov_seat"],
        "player_name": job["player_name"],
        "room": job["room"],
        "wall_mode": job["wall_mode"],
        "items": job["items"],
        "historical": historical,
        "live_miai": job.get("live_miai", False),
        "miai_mistakes": personal, "review_grade": "mid" if improving else "low",
    }


@app.post("/api/majsoul_import_job")
def api_majsoul_import_job(req: MajsoulImportJobReq):
    if not req.items:
        raise HTTPException(status_code=400, detail="没有可导入的对局巡目")
    pid, game = _get_cached_paipu(req.paipu_id, req.content_b64)
    if req.pov_seat not in range(4):
        raise HTTPException(400, "无效的复盘座位。")
    if "rounds" in game:
        try:
            validate_for_score(game)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    jid = uuid.uuid4().hex[:12]
    job = {
        "job_id": jid,
        "paipu_id": pid,
        "game": game,  # Pin the parsed replay for the whole job lifetime.
        "mode": req.mode if req.mode in ("puzzle", "mistakes", "play") else "puzzle",
        "pov_seat": req.pov_seat,
        "player_name": req.player_name or "",
        "room": game.get("room") or "雀魂",
        "wall_mode": "random" if req.wall_mode == "random" else "original",
        "items": list(req.items),
    }
    with _import_lock:
        _import_jobs[jid] = job
        while len(_import_jobs) > 30:
            _import_jobs.popitem(last=False)
    return {
        "job_id": jid,
        "url": f"http://127.0.0.1:8765/?import_job={jid}",
        "count": len(job["items"]),
    }


@app.get("/api/majsoul_import_job/{job_id}")
def api_get_majsoul_import_job(job_id: str):
    with _import_lock:
        job = _import_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="导入任务不存在或已过期，请从雀魂复盘面板重新点击导入")
    return {
        "job_id": job["job_id"],
        "mode": job["mode"],
        "pov_seat": job["pov_seat"],
        "player_name": job["player_name"],
        "room": job["room"],
        "wall_mode": job["wall_mode"],
        "items": job["items"],
    }


@app.post("/api/majsoul_load_turn")
def api_majsoul_load_turn(req: MajsoulLoadTurnReq, expected: StateToken = None):
    with _import_lock:
        job = _import_jobs.get(req.job_id)
        game = job.get("game") if job else None
    if not job or not game:
        raise HTTPException(status_code=404, detail="导入任务或牌谱缓存已过期，请从雀魂重新点开导入")
    return _load_turn(req, job, game, expected)


def _majsoul_turn_spec(game, it, pov_seat, w_mode):
    try:
        return build_majsoul_replay_spec(
            game,
            round_idx=int(it["round_idx"]),
            ev_idx=int(it["ev_idx"]),
            pov_seat=int(pov_seat),
            wall_mode=w_mode,
            game_mode=game.get("game_mode") or ("4p-red-east" if re.search(r"东风|東風|四人[东東]", str(game.get("room", "")))
                       else "4p-red-half"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _link_review(pz, job, match):
    """Only verified, unchanged decisions in the archived player's own seat."""
    key, played, best = match
    try:
        choices=pz["all_legal"]
        original=next((o for o in choices if o.get("is_actual")),None)
        top=max(o["q"] for o in choices)
        if (not original or original["label"] != played or top-original["q"] < Q_BAD_MIN
                or not any(o["label"]==best and o["q"]==top for o in choices)):
            return
        row=study_progress.read_all().get(key)
        if row and row["due"]>date.today().isoformat():
            pz["review_next"]=row["due"]
            return
        token=study_progress.mint(key,dict(pz,mode="free"),verified_digest=job["review_hash"])
        pz["linked_review"]=dict(entry_id=job["review_id"],key=key,token=token,limited=pz.get("mode")!="free")
    except (KeyError,TypeError,ValueError,OSError):
        pz["review_warning"]="复习进度未能核对。本次只练习。"


def _load_turn(req, job, game, expected=None, *, spec=None):
    items = job["items"]
    idx = int(req.item_index)
    if idx < 0 or idx >= len(items):
        raise HTTPException(status_code=400, detail="错题索引越界")
    it = items[idx]
    w_mode = req.wall_mode if req.wall_mode in ("original", "random") else job["wall_mode"]
    candidates = None
    if spec is None and job.get("live_miai") and w_mode == "original":
        saved = game["dojo_replay"]
        step = it.get("step")
        candidates = saved["choices"].get(f"{job['pov_seat']}/{step}")
        if not candidates or type(step) is not int or not 0 <= step < len(saved["steps"]):
            raise HTTPException(409, "无法核对该手的原始局面，请重新打开牌谱。")
        spec = dict(seed=saved["seed"], game_mode=saved["game_mode"], init_state=saved["init_state"],
                    ruleset=saved["ruleset"], pov_seat=job["pov_seat"], steps=saved["steps"][:step],
                    meta={"source":"dojo", "wall_source":"recorded"})
    if spec is None:
        spec = _majsoul_turn_spec(game, it, job["pov_seat"], w_mode)

    meta = {
        "job_id": job["job_id"],
        "item_index": idx,
        "total_items": len(items),
        "room": job["room"],
        "player_name": job["player_name"],
        "wall_mode": w_mode,
        "wall_source": spec["meta"].get("wall_source", "unknown"),
        "source": spec["meta"].get("source", "majsoul"),
        "label": it.get("label") or spec["meta"].get("round_label") or "",
        "turn": it.get("turn"),
        "actual": it.get("actual"),
        "best": it.get("best"),
        "q_loss": it.get("q_loss"),
    }

    if req.target_mode == "play":
        sess = GameSession(
            spec["game_mode"],
            _normalize_diffs(req.difficulties),
            True,
            seed=spec["seed"],
            human_seat=spec["pov_seat"],
            init_state=spec["init_state"],
            ruleset=spec["ruleset"],
        )
        sess.play_origin = meta
        state = sess.replay_from_steps(spec["steps"])
        _replace_game(expected, sess)
        return state

    try:
        pz = get_puzzle_bank().build_puzzle_from_replay(
            on_demand=True,
            seed=spec["seed"],
            game_mode=spec["game_mode"],
            pov_seat=spec["pov_seat"],
            steps=spec["steps"],
            difficulties=_normalize_diffs(req.difficulties),
            max_choices=req.num_choices,
            init_state=spec["init_state"],
            ruleset=spec["ruleset"],
            background=req.background,
            **({"defer_analysis":True} if req.explain_only else {}),
            original_cut=spec.get("original_cut"),
            must_include_idx=it.get("actual_idx"),
            must_include_label=it.get("actual"),
            **({"live_candidates":candidates} if candidates else {}),
            **({"cached_turn":job["miai_turns"][(it["round_idx"], it["ev_idx"])]}
               if (it["round_idx"],it["ev_idx"]) in (job.get("miai_turns") or {}) else {}),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job.get("miai_turns"):
        meta["source"] = "majsoul"
    if pz.get("primary"):
        actual=next((o for o in pz["all_legal"] if o.get("is_actual")),None)
        if actual:
            meta.update(best=pz["all_legal"][0]["label"],q_loss=actual["training_loss"],primary=pz["primary"])
    if job.get("review_origin") and pz.get("lens"):
        pz["lens"]["source"]=dict(job["review_origin"],hand=it["round_idx"],event=it["ev_idx"])
    match = job.get("review_keys",{}).get((it["round_idx"],it["ev_idx"]))
    if match and not req.explain_only and job.get("review_grade")!="mid" and w_mode=="original" and (it.get("actual"),it.get("best"))==match[1:]:
        _link_review(pz,job,match)
    pz["majsoul_meta"] = meta
    return pz


class _QuietPollFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return "/api/puzzle_analysis/" not in record.getMessage()


def _open_browser_when_ready(port: int, page: str = ""):
    """A listening socket alone might belong to a previous release."""
    url = f"http://127.0.0.1:{port}/{page}"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if _local_version(port) == APP_VERSION:
            if not webbrowser.open(url):
                print(f"浏览器没有自动打开，请手动访问 {url}", flush=True)
            return
        time.sleep(0.25)
    print(f"等待本机服务响应超时，请检查启动日志和地址 {url}", flush=True)


def _local_version(port):
    """Identify the serving process, even when index.html has been upgraded in place."""
    from http.client import HTTPConnection, HTTPException
    conn = HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        if response.status != 200:
            return None
        version = response.getheader(DESKTOP_VERSION_HEADER)
        if version is not None:
            return version if re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}", version) else None
        # Earlier servers set brandVer from their process version and may
        # already serve a newer UI with the model removed from the title.
        text = response.read(16384).decode("utf-8", "ignore")
        if ('<meta name="miai-service" content="integrated">' not in text
                and not re.search(r"<title>喵之一手(?:</title>| · )", text)):
            return None
        m = re.search(r'<span id="brandVer">v([0-9.]+)</span>', text)
        return m.group(1) if m else None
    except (OSError, HTTPException):
        return None
    finally:
        conn.close()


def _desktop_target():
    """Reuse the installed build even after the old primary process exits."""
    primary = _local_version(8765)
    if primary == APP_VERSION:
        return 8765, True, ""
    secondary = _local_version(8766)
    if secondary == APP_VERSION:
        return 8766, True, "#training"
    # Two older builds can still have an open game or unsaved answer.
    # Prefer an existing upgraded instance before reusing a newly freed port.
    upgraded = _local_version(8767)
    if upgraded == APP_VERSION:
        return 8767, True, "#training"
    if primary is None:
        return 8765, False, ""
    if secondary is None:
        return 8766, False, "#training"
    if upgraded is None:
        return 8767, False, "#training"
    raise SystemExit("三个启动端口都在运行其他版本。请先关闭一个旧版窗口，再双击喵之一手。")


if __name__ == "__main__":
    import uvicorn
    from replay_links import LEGACY, legacy_links, release_for_upgrade

    port, page = 8765, ""
    if "--open" in sys.argv:
        port, existing, page = _desktop_target()
        if existing:
            webbrowser.open(f"http://127.0.0.1:{port}/{page}")
            sys.exit(0)

    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW(f"喵之一手 · Miai C v{APP_VERSION}")
        except Exception:
            pass

    logging.getLogger("uvicorn.access").addFilter(_QuietPollFilter())
    print("=" * 62, flush=True)
    print(f"  喵之一手 · Miai C v{APP_VERSION}", flush=True)
    print("=" * 62, flush=True)
    miai_policy.start_worker()
    print(f"喵之一手 · Miai C v{APP_VERSION} · 正在加载 本机模型权重，请稍候...", flush=True)
    m = MiaiModel.get()
    get_puzzle_bank().start_worker()
    print(f"喵之一手 · Miai C v{APP_VERSION} 就绪 ({m.device_label}) -> http://127.0.0.1:{port}", flush=True)
    if "--open" in sys.argv:
        threading.Thread(target=_open_browser_when_ready, args=(port, page), daemon=True).start()
    if port == LEGACY:
        release_for_upgrade(port)
    with legacy_links(port):
        uvicorn.run(app, host="127.0.0.1", port=port, proxy_headers=False)
