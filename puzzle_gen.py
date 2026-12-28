import json
import math
import random
import threading
import time
import uuid
from collections import Counter, deque
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

import riichienv
import miai_policy
from rollout_control import Pilot, ROLLOUTS
from dojo_rules import make_env

from board_utils import (
    compute_hand_shanten_waits,
    compute_ron_tiles,
    extract_hidden_hands,
    find_last_kyoku_start,
    find_legal_idx,
    reconstruct_kyoku_state,
    replay_env_to_steps,
    rotate_kyoku_state,
)
from intent_analyzer import analyze_puzzle_options, compute_discard_ukeire, count_visible_tiles
from mahjong_engine import (
    DISP_TEMP,
    TILE_NAMES_37,
    MiaiModel,
    Q_BAD_MIN,
    Q_BEST_MAX,
    is_near_best,
    PlayerView,
    match_idx_to_legal,
    mjai_to_deaka,
    tile136_to_mjai,
)
from move_scoring import SCORE_VERSION


def open_ron_waits(hand, melds, cut, waits, seat_wind, round_wind):
    """Ordinary ron yaku only. No situational yaku, furiten or hidden tiles.

    Never use payment, han or a nonempty yaku list as a win test. The engine
    can report points and red dora even when is_win is false.
    """
    closed = list(hand)
    face = mjai_to_deaka(cut)
    closed.remove(next(t for t in closed if mjai_to_deaka(tile136_to_mjai(t)) == face))
    evaluator = riichienv.HandEvaluator(closed, list(melds))
    condition = riichienv.Conditions(player_wind="东南西北".index(seat_wind),
                                     round_wind="东南西北".index(round_wind))
    occupied = set(hand).union(*(m.tiles for m in melds))
    result = []
    for wait in waits:
        start = TILE_NAMES_37.index(wait["pai"]) * 4
        tile = next(t for t in range(start, start + 4) if t not in occupied)
        check = evaluator.calc(tile, dora_indicators=[], conditions=condition, ura_indicators=[])
        if check.is_win:
            result.append(wait["pai"])
    return result


@dataclass
class _PreparedPuzzle:
    """Private until claimed. Slow rollouts never gate availability of the puzzle."""
    puzzle: dict
    meta: dict
    result: Optional[dict] = None
    failed: bool = False


class PuzzleBank:
    """Generate Miai C puzzles and use idle time for the next question, then its rollouts."""

    POOL_CAP = 40
    ANALYSIS_CACHE_LIMIT = 20
    ROLLOUTS_BY_CHOICES_CPU = {0: 40, 2: 50, 4: 40}
    ROLLOUTS_BY_CHOICES_GPU = {0: 80, 2: 100, 4: 80}
    DEEP_ROLLOUTS_CPU = 200
    DEEP_ROLLOUTS_GPU = 500
    SCENARIO_KEYS = ("all", "efficiency", "call", "riichi", "defense", "all_last", "avoid_four")
    SCENARIO_CN = {
        "all": "综合随机",
        "efficiency": "牌效何切",
        "defense": "无现避铳",
        "riichi": "立直抉择",
        "call": "鸣牌判断",
        "all_last": "南四决胜",
        "avoid_four": "南四避四",
    }
    LEGACY_STAGE_MAP = {"early": "efficiency", "mid": "all", "late": "defense"}

    def _rollouts_for_choices(self, n: int, policy=None) -> int:
        return ROLLOUTS

    def deep_rollouts_target(self, policy=None) -> int:
        return ROLLOUTS

    def __init__(self):
        self.lock = threading.Lock()
        self.model = MiaiModel.get()
        self.pool: Dict[str, List[dict]] = {k: [] for k in self.SCENARIO_KEYS}
        self._last_avoid_rank = None
        self._avoid_streak = 0
        self._recent_avoid = deque(maxlen=8)
        self._recent_avoid_sides = deque(maxlen=16)
        self._recent_calls = deque(maxlen=8)

        # Background worker state: analyzes current puzzle first (with instant cancellation on next-puzzle),
        # then pre-warms a small queue of ready puzzles for the active (scenario, num_choices)
        self._prefetch_depth = self.model.hw_profile["prefetch_depth"]
        self._batch_rounds = self.model.hw_profile["batch_rounds"]
        self._worker_cv = threading.Condition()
        self._worker: Optional[threading.Thread] = None
        self._stopping = False
        self._running_job: Optional[dict] = None
        self._pause_bg = 0
        self._scoring_matches = 0
        self._pending_jobs: List[dict] = []
        self._prefetch_target: Optional[Tuple[str, int]] = ("all", 4)
        self._next_ready: Dict[Tuple[str, int], List[_PreparedPuzzle]] = {}
        # One producer for ordinary puzzles. A matching request can adopt a
        # background build or a running analysis without repeating either.
        self._building_key: Optional[Tuple[str, int]] = None
        self._foreground_request: Optional[object] = None
        self._analyses: Dict[str, Dict[str, Any]] = {}
        self._analysis_order: List[str] = []
        self._job_metas: Dict[str, dict] = {}
        self._job_meta_order: List[str] = []

    def start_worker(self):
        with self._worker_cv:
            if self._worker is not None or self._stopping:
                return
            self._worker = threading.Thread(target=self._worker_loop, name="puzzle-intent-worker", daemon=True)
            self._worker.start()

    def shutdown(self):
        """Finish the current inference call before closing the model process."""
        deadline = time.monotonic() + 10
        with self._worker_cv:
            self._stopping = True
            self._prefetch_target = None
            self._cancel_jobs_locked()
            self._worker_cv.notify_all()
            # The current producer can also be a synchronous HTTP request.
            self._worker_cv.wait_for(lambda: self._building_key is None, timeout=10)
        if self._worker is not None:
            self._worker.join(timeout=max(0, deadline - time.monotonic()))

    def _store_analysis(
        self,
        puzzle_id: str,
        status: str,
        data: Optional[dict] = None,
        progress: Optional[Tuple[int, int]] = None,
    ):
        with self.lock:
            self._analyses[puzzle_id] = {
                "status": status,
                "data": data,
                "progress": list(progress) if progress else None,
            }
            if puzzle_id not in self._analysis_order:
                self._analysis_order.append(puzzle_id)
            while len(self._analysis_order) > self.ANALYSIS_CACHE_LIMIT:
                old_id = self._analysis_order.pop(0)
                self._analyses.pop(old_id, None)

    def _store_job_meta(self, puzzle_id: str, job_meta: dict):
        with self.lock:
            self._job_metas[puzzle_id] = job_meta
            if puzzle_id not in self._job_meta_order:
                self._job_meta_order.append(puzzle_id)
            while len(self._job_meta_order) > self.ANALYSIS_CACHE_LIMIT:
                old_id = self._job_meta_order.pop(0)
                self._job_metas.pop(old_id, None)

    def get_analysis(self, puzzle_id: str) -> Dict[str, Any]:
        with self.lock:
            rec = self._analyses.get(puzzle_id)
            if rec is None:
                return {"status": "not_found", "data": None, "progress": None}
            return {"status": rec["status"], "data": rec["data"], "progress": rec.get("progress")}

    def _cancel_jobs_locked(self, analysis_id: Optional[str] = None, *, keep_queued=False, preview=False):
        """Switch the visible job without disturbing an independent coach request."""
        if analysis_id is None:
            self._foreground_request = None
        jobs = list(self._pending_jobs)
        if self._running_job is not None:
            jobs.append(self._running_job)
        for job in jobs:
            if job.get("_warm") is not None:
                # Not visible yet. A switch may be about to claim this very
                # analysis. Other switches interrupt it at the next batch.
                if self._stopping:
                    job["cancelled"] = True
                continue
            if keep_queued and job.get("_queued"):
                continue
            pid = job["puzzle_id"]
            if analysis_id is not None and (pid != analysis_id or pid.startswith("deep_") == preview):
                continue
            if not job.get("cancelled"):
                job["cancelled"] = True
                self._store_analysis(pid, "cancelled")
        self._pending_jobs = [j for j in self._pending_jobs if not j.get("cancelled")]

    def _publish_job(self, job, status, data=None, progress=None):
        # A partial callback can race a switch to the next puzzle. Never
        # overwrite a terminal cancellation with a late partial or result.
        with self._worker_cv:
            if not job.get("cancelled"):
                warm = job.get("_warm")
                if warm is None:
                    self._store_analysis(job["puzzle_id"], status, data, progress)
                elif status == "partial":
                    job["_partial"] = (data, progress)
                elif status == "ready":
                    warm.result = data
                else:
                    # Do not spin on a failed speculative rollout. Retry once
                    # as a normal preview if the user actually takes the puzzle.
                    warm.failed = True
            if status != "partial" and self._running_job is job:
                self._running_job = None
            self._worker_cv.notify_all()

    def _run_analysis(
        self,
        job_meta: dict,
        cancel_check: Optional[Callable[[], bool]] = None,
        on_partial: Optional[Callable[[Dict[str, Any], int, int], None]] = None,
    ) -> Optional[Dict[str, Any]]:
        n_rollouts = ROLLOUTS
        policy = job_meta.get("rollout_model", "miai")

        def tagged(result):
            return {str(k): dict(v, rollout_model=policy) if isinstance(v, dict) else v
                    for k, v in result.items()}

        partial_wrap = None
        if on_partial is not None:
            partial_wrap = lambda raw_res, d_n, t_n: on_partial(tagged(raw_res), d_n, t_n)
        res = Pilot(fixed=True).run(
            analyze_puzzle_options,
            job_meta["env_snap"],
            job_meta["kyoku_events"],
            job_meta["pov_seat"],
            job_meta["board"],
            job_meta["ranked"],
            n_rollouts=n_rollouts,
            cancel_check=cancel_check,
            on_partial=partial_wrap,
            force_all_options=bool(job_meta.get("force_all_options", False)),
            perspective=job_meta.get("perspective", "public"),
            ruleset=job_meta.get("ruleset", "tenhou"),
            horizon=job_meta.get("horizon", "hand"),
            rollout_model=policy,
        )
        if res is None:
            return None
        return tagged(res)

    def foreground_busy(self, *, own_pause: bool = False) -> bool:
        """Signal when a speculative coach build should yield to real work.

        A caller holding one pause_background() context can discount that
        pause only. Another review or an active preview still takes priority.
        """
        with self._worker_cv:
            return (
                self._stopping or self._pause_bg > int(own_pause)
                or self._foreground_request is not None or bool(self._pending_jobs)
                or (self._running_job is not None and self._running_job.get("_warm") is None
                    and not self._running_job.get("cancelled"))
            )

    def pause_background(self, *, review=False):
        """Pause prefetch. Only full-match scoring preempts a user-visible rollout."""
        bank = self
        class _PauseCtx:
            def __enter__(self):
                with bank._worker_cv:
                    bank._pause_bg += 1
                    if review:
                        bank._scoring_matches += 1
                    bank._worker_cv.notify_all()
            def __exit__(self, exc_type, exc, tb):
                with bank._worker_cv:
                    bank._pause_bg = max(0, bank._pause_bg - 1)
                    if review:
                        bank._scoring_matches -= 1
                    bank._worker_cv.notify_all()
        return _PauseCtx()

    def _build_face(self, key, *, background):
        """The producer owns _building_key until it publishes a face or gives up."""
        def should_stop():
            with self._worker_cv:
                if self._stopping or key != self._prefetch_target:
                    return True
                if self._foreground_request is not None:
                    return False  # A matching foreground request is waiting.
                return not background or self._pause_bg > 0 or bool(self._pending_jobs)

        built = None
        try:
            raw = self._build_one_puzzle(*key, cancel_check=should_stop)
            if raw:
                from training_model import prepare
                built = prepare(*raw)
        finally:
            with self._worker_cv:
                self._building_key = None
                if (built is not None and not self._stopping and self._prefetch_target == key
                        and (background or self._foreground_request is not None)):
                    # Publish before the first rollout. Keep a few recent modes
                    # without polluting the visible analysis / coach caches.
                    queue = self._next_ready.setdefault(key, [])
                    queue.append(_PreparedPuzzle(*built))
                    while len(self._next_ready) > 3:
                        oldest = next(k for k in self._next_ready if k != key)
                        self._next_ready.pop(oldest)
                self._worker_cv.notify_all()

    def _run_job(self, job):
        def should_stop():
            with self._worker_cv:
                if job.get("_warm") is not None and (
                    self._pause_bg or self._pending_jobs or self._prefetch_target != job["_key"]
                ):
                    # Sticky even if the puzzle is claimed between this check
                    # and return from the rollout engine.
                    job["cancelled"] = True
                # A review can arrive after an interactive hand or terminal
                # rollout has started. Yield between model calls without
                # abandoning a partially sampled world or holding the GPU.
                while self._scoring_matches and not job.get("cancelled") and not self._stopping:
                    self._worker_cv.wait(timeout=.15)
                return self._stopping or bool(job.get("cancelled"))

        def on_part(result, done, total):
            self._publish_job(job, "partial", result, (done, total))

        pid = job["puzzle_id"]
        t0 = time.monotonic()
        try:
            result = self._run_analysis(job, cancel_check=should_stop, on_partial=on_part)
            if result is None or job.get("cancelled"):
                self._publish_job(job, "cancelled")
            else:
                self._publish_job(job, "ready", result)
                elapsed = time.monotonic() - t0
                first = next(iter(result.values()), {}) if isinstance(result, dict) else {}
                trials = first.get("n_attempted", job.get("n_rollouts", ROLLOUTS)) if isinstance(first,dict) else None
                print(f"[{job.get('rollout_model','miai')} 推演] {pid} 完成 ({elapsed:.2f}s, {trials}盘/项)", flush=True)
        except Exception as exc:
            self._publish_job(job, "error", {"error": str(exc)})
            print(f"[{job.get('rollout_model','miai')} 推演] {pid} 失败: {exc}", flush=True)
        finally:
            if job.get("rollout_model") == "miai":
                miai_policy.release_scratch()

    def _worker_loop(self):
        while True:
            with self._worker_cv:
                while True:
                    if self._stopping:
                        return
                    if not self._pause_bg and self._pending_jobs:
                        job = self._pending_jobs.pop(0)
                        break
                    key = self._prefetch_target
                    if (not self._pause_bg and key is not None and self._prefetch_depth > 0
                            and self._foreground_request is None and self._building_key is None):
                        queue = self._next_ready.get(key, [])
                        if len(queue) < self._prefetch_depth:
                            self._building_key = key
                            job = None
                            break
                        # Defer speculative simulations on the desktop. Prefer active requests.
                        if self.model.hw_profile.get("prefetch_rollout",False):
                            warm=next((p for p in queue if p.result is None and not p.failed),None)
                            if warm is not None:
                                job=dict(warm.meta,_warm=warm,_key=key)
                                break
                    self._worker_cv.wait()
                self._running_job = job

            if job is not None:
                self._run_job(job)
            else:
                try:
                    self._build_face(key, background=True)
                except Exception as exc:
                    print(f"[Miai C 预热] 失败: {exc}", flush=True)
                    with self._worker_cv:
                        if not self._stopping and not self._pending_jobs:
                            self._worker_cv.wait(timeout=0.5)

    @classmethod
    def _normalize_stage(cls, stage: str) -> str:
        s = cls.LEGACY_STAGE_MAP.get(stage, stage)
        return s if s in cls.SCENARIO_KEYS else "all"

    @staticmethod
    def _public_genbutsu(kyoku_slice: Optional[List[dict]]) -> Tuple[List[set], set]:
        """Own rivers plus resolved discards after riichi, in absolute seat order."""
        safe = [set() for _ in range(4)]
        declared, accepted = set(), set()
        pending = None
        for e in kyoku_slice or ():
            et = e.get("type")
            # Seeing the tile is not proof that a riichi player let it pass.
            # Wait for the claim window to close. A dora marker alone cannot
            # settle it. A called tile stays in the discarder’s river.
            if pending and et in ("tsumo", "chi", "pon", "daiminkan", "dahai", "reach_accepted"):
                owner, tile = pending
                for seat in accepted:
                    safe[seat].add(tile)
                if owner in declared:
                    accepted.add(owner)
                pending = None
            actor = e.get("actor")
            if actor not in range(4):
                continue
            if et == "reach":
                declared.add(actor)
            elif et == "reach_accepted":
                accepted.add(actor)
            elif et == "dahai" and e.get("pai"):
                tile = mjai_to_deaka(e["pai"])
                safe[actor].add(tile)
                pending = (actor, tile)
        return safe, accepted

    @classmethod
    def _classify_scenarios(
        cls,
        env,
        p: int,
        all_cands: List[dict],
        board: dict,
        kyoku_slice: Optional[List[dict]] = None,
    ) -> Tuple[str, List[str]]:
        """Classify a position into practical Riichi Mahjong training scenarios."""
        mtypes = {c["mjai"].get("type") for c in all_cands}
        is_call = bool(mtypes & {"chi", "pon", "daiminkan"}) and ("none" in mtypes)
        is_riichi = "reach" in mtypes
        # A defense label must not disclose that an opponent is actually in
        # tenpai or that a particular hand contains a tile they can ron.
        threat_opps = [
            s for s in range(4) if s != p and (
                env.riichi_declared[s] or sum(m["type"] != "ankan" for m in board["melds"][(s - p) % 4]) >= 2
            )
        ]
        is_defense = False
        if (
            threat_opps
            and "dahai" in mtypes
            and not is_call
            and not is_riichi
            and not bool(env.riichi_declared[p])
            and len(env.hands[p]) % 3 == 2
            and kyoku_slice
            and int(riichienv.calculate_shanten(list(env.hands[p]))) >= 1
        ):
            my_hand_norm = {mjai_to_deaka(tile136_to_mjai(t)) for t in env.hands[p]}
            safe, _ = cls._public_genbutsu(kyoku_slice)
            common_safe = set.intersection(*(safe[o] for o in threat_opps))
            is_defense = not (my_hand_norm & common_safe)

        is_all_last = int(env.round_wind) == 1 and int(env.kyoku_idx) == 3
        is_eff = "dahai" in mtypes and not is_call and not is_riichi and not threat_opps

        tags: List[str] = ["all"]
        if is_call:
            tags.append("call")
        if is_riichi:
            tags.append("riichi")
        if is_defense:
            tags.append("defense")
        if is_all_last:
            tags.append("all_last")
            # The rotated public board already accounts for accepted riichi
            # deposits and breaks ties in original seat order.
            ranks = board.get("seat_ranks")
            if ranks and ranks[0] in (3, 4):
                fourth, third = sorted(board["scores"])[:2]
                if third - fourth <= 8000:
                    tags.append("avoid_four")
        if is_eff:
            tags.append("efficiency")

        if is_call:
            primary = "call"
        elif is_riichi:
            primary = "riichi"
        elif is_defense:
            primary = "defense"
        elif is_all_last:
            primary = "all_last"
        elif is_eff:
            primary = "efficiency"
        else:
            primary = "all"
        return primary, tags

    @staticmethod
    def _calc_rel_probs(cands: List[dict]) -> List[float]:
        qs = [c["q"] for c in cands]
        max_q = max(qs)
        exps = [math.exp((q - max_q) / DISP_TEMP) for q in qs]
        s_exp = sum(exps) or 1.0
        return [round(100.0 * e / s_exp, 1) for e in exps]

    @staticmethod
    def _normalize_num_choices(n: int) -> int:
        n_int = int(n)
        if n_int == 0 or n_int >= 6:
            return 0  # 自由切 (free discard/action)
        # Preserve saved and targeted comparison pairs.
        return 4 if n_int >= 4 else 2

    @staticmethod
    def _matches_q_window(qs, ps, num_choices: int) -> bool:
        """Ordinary discard questions use the leading two/four candidates."""
        if len(qs) < 2:
            return False
        q0, q1 = float(qs[0]), float(qs[1])
        dq01 = q0 - q1
        if num_choices == 2:
            return (float(ps[0]) + float(ps[1])) >= 72.0 and 0.18 <= dq01 <= 0.95
        if len(qs) < 4:
            return False
        dq03 = q0 - float(qs[3])
        return float(sum(ps[:4])) >= 72.0 and 0.15 <= dq01 <= 0.90 and 0.60 <= dq03 <= 3.00

    @staticmethod
    def _decision_pair(candidates):
        """Compare the best actions on opposite sides of the actual decision.

        The second-best chi or riichi discard may still be on the same side.
        A win takes precedence over other actions in a response window.
        """
        first = {}
        for c in candidates:
            first.setdefault(c.get("mjai", {}).get("type"), c)
        if "hora" in first:
            other = next((c for c in candidates if c["mjai"]["type"] != "hora"), None)
            if other:
                return "win", first["hora"], other
        if "none" in first:
            call = next((c for c in candidates if c["mjai"]["type"] in ("chi", "pon", "daiminkan")), None)
            if call:
                return "call", call, first["none"]
        if "reach" in first and "dahai" in first:
            return "riichi", first["reach"], first["dahai"]
        return None

    @classmethod
    def _matches_window(cls, all_cands: List[dict], num_choices: int, scenario: str = "all") -> bool:
        if len(all_cands) < 2:
            return False
        pair = cls._decision_pair(all_cands)
        if pair and scenario in (pair[0], "all_last", "avoid_four"):
            kind, a, b = pair
            # Scored exercises must contain a real contrast. Keep close
            # decisions for two-choice warmups. Upper bounds are selection
            # heuristics only and never modify the model's grade.
            minimum = .18 if num_choices == 2 else Q_BEST_MAX
            # A small ron can lock in fourth. A large gap is particularly
            # informative there, whether or not Miai C chooses to pass.
            ceiling = {"call": 3.0, "riichi": 4.0, "win": math.inf}[kind]
            return minimum <= abs(a["q"] - b["q"]) <= ceiling
        eff_k = 4 if num_choices == 0 else num_choices
        sub = all_cands[:eff_k]
        return cls._matches_q_window([c["q"] for c in sub], [c["prob"] for c in sub], eff_k)

    @classmethod
    def _avoid_focus(cls, candidates, board):
        pair = cls._decision_pair(candidates)
        if pair:
            return pair[0]
        if any(board.get("riichi_declared", [])[1:]) or any(
            sum(m["type"] != "ankan" for m in melds) >= 2 for melds in board.get("melds", [])[1:]
        ):
            return "pressure"
        return "discard"

    @staticmethod
    def _sample_kyoku_init(target_scenario: Optional[str] = None) -> dict:
        """Sample round conditions, targeting South 4 for both final-hand drills."""
        r = 0.95 if target_scenario in ("all_last", "avoid_four") else random.random()
        honba = random.choices([0, 1, 2], weights=[68, 24, 8])[0]
        # A carried deposit requires an earlier draw, which increments honba.
        # This is an opening snapshot. New declarations can still add sticks.
        kyotaku = random.choices([0, 1, 2], weights=[76, 18, 6])[0] if honba else 0
        total = 100000 - kyotaku * 1000

        def _rebalance(raw: List[int], lo: int, hi: int) -> List[int]:
            scores = [max(lo, min(hi, int(round(x / 100.0)) * 100)) for x in raw]
            diff = total - sum(scores)
            step = 100 if diff > 0 else -100
            for _ in range(abs(diff) // 100):
                idx = random.randrange(4)
                if lo <= scores[idx] + step <= hi:
                    scores[idx] += step
                else:
                    for k in range(4):
                        if lo <= scores[k] + step <= hi:
                            scores[k] += step
                            break
            return scores

        if target_scenario == "avoid_four":
            # Work in hundreds. Reserve room for two scores at least as high
            # as third, so no rebalancing can distort the requested gap.
            units = total // 100
            gap = random.randint(0, 80)
            fourth = random.randint(95, min(220, (units - 3 * gap) // 4))
            third = fourth + gap
            upper = units - third - fourth
            second = random.randint(max(third, 230), upper // 2)
            scores = [100 * x for x in (upper - second, second, third, fourth)]
            random.shuffle(scores)
            round_wind, oya = 1, 3
        elif r < 0.40:
            round_wind = 0
            oya = random.choices([0, 1, 2, 3], weights=[35, 25, 20, 20])[0]
            if oya == 0:
                # The first hand of a new match cannot start with an arbitrary
                # spread. Draw continuations are sampled in later hands instead.
                return {"round_wind": 0, "oya": 0, "scores": [25000, 25000, 25000, 25000], "honba": 0, "kyotaku": 0}
            std_pts = 5000 if oya <= 1 else 7200
            scores = _rebalance([random.gauss(25000, std_pts) for _ in range(4)], 12000, 44000)
        elif r < 0.85:
            round_wind = 1
            oya = random.choice([0, 1, 2])
            scores = _rebalance([random.gauss(25000, 9500) for _ in range(4)], 6000, 52000)
        else:
            round_wind = 1
            oya = 3
            tpl = random.choice([
                [44000, 26000, 15800, 14200],  # 生死避四（3/4位差1000-2000点）
                [37500, 30200, 19300, 13000],  # 满贯逆一（1/2位差6000-8000点）
                [34200, 33100, 18700, 14000],  # 一二位贴身肉搏（千点逆一）
                [51000, 25000, 19500, 4500],   # 濒临击飞大顺差
                [49000, 18200, 16800, 16000],  # 一骑绝尘 + 三家混战
                [28500, 26200, 23800, 21500],  # 全员胶着大乱斗
            ])
            random.shuffle(tpl)
            scores = _rebalance([a + random.gauss(0, 800) for a in tpl], 2500, 62000)

        return {
            "round_wind": round_wind,
            "oya": oya,
            "scores": scores,
            "honba": honba,
            "kyotaku": kyotaku,
        }

    SCENARIO_TURN_POOL = {
        "all": [4, 5, 6, 7, 8, 9, 10, 11, 12, 13],
        "efficiency": [3, 4, 5, 6, 7, 8],
        "defense": [7, 8, 9, 10, 11, 12, 13, 14, 15, 16],
        "riichi": [4, 5, 6, 7, 8, 9, 10, 11, 12, 13],
        "call": [4, 5, 6, 7, 8, 9, 10],
        "all_last": [5, 6, 7, 8, 9, 10, 11, 12, 13],
        "avoid_four": [5, 6, 7, 8, 9, 10, 11, 12, 13],
    }
    SCENARIO_MIN_TURN = {
        "all": 4,
        "efficiency": 3,
        "defense": 6,
        "riichi": 4,
        "call": 4,
        "all_last": 5,
        "avoid_four": 5,
    }
    MIN_COLLECT_TURN = 3

    @classmethod
    def _sample_target_turn(cls, stage: str) -> int:
        return random.choice(cls.SCENARIO_TURN_POOL.get(stage, [6, 7, 8, 9, 10, 11]))

    def _rollout_batch_rounds(
        self,
        target_stage: Optional[str] = None,
        target_n: int = 4,
        n_rounds: Optional[int] = None,
        min_turn: int = 7,
        cancel_check: Optional[Callable[[], bool]] = None,
        drill_filter: Optional[Callable[[List[dict]], bool]] = None,
    ) -> List[tuple]:
        """Play n_rounds (24 on GPU, 8 on CPU) in parallel with batched Miai C 2612 inference
        and full replay step tracking for cross-mode import.
        """
        if n_rounds is None:
            n_rounds = self._batch_rounds
        game_mode = "4p-red-half"
        rounds = []
        for _ in range(n_rounds):
            seed = random.randint(1, 2147483647)
            init_st = self._sample_kyoku_init(target_stage)
            env = make_env(game_mode, seed, "mjsoul")
            obs_map = env.reset(**init_st)
            rounds.append({
                "seed": seed,
                "init_state": init_st,
                "env": env,
                "obs_map": obs_map,
                "states": [PlayerView(i, quick_eval=True) for i in range(4)],
                "step_id": 0,
                "synced_step": [-1, -1, -1, -1],
                "init_round_key": (int(env.round_wind), int(env.kyoku_idx), int(env.honba)),
                "replay_steps": [],
                "done": False,
            })

        collected: List[tuple] = []
        max_steps = 115
        found_target = False

        for _ in range(max_steps):
            if cancel_check is not None and cancel_check():
                break
            active = [r for r in rounds if not r["done"]]
            if not active or found_target:
                break

            batch_items = []
            batch_refs = []  # (idx_in_active, p, obs)
            step_actions = [{} for _ in active]

            for ri, r in enumerate(active):
                env = r["env"]
                if (
                    env.done()
                    or bool(env.needs_initialize_next_round)
                    or (int(env.round_wind), int(env.kyoku_idx), int(env.honba)) != r["init_round_key"]
                ):
                    r["done"] = True
                    continue

                for p, obs in r["obs_map"].items():
                    evs = list(obs.new_events()) if r["synced_step"][p] != r["step_id"] else []
                    r["synced_step"][p] = r["step_id"]
                    legal = obs.legal_actions()
                    if not legal:
                        if evs:
                            r["states"][p].update_events(evs, encode_last=False)
                        continue
                    if len(legal) == 1:
                        if evs:
                            r["states"][p].update_events(evs, encode_last=False)
                        step_actions[ri][p] = legal[0]
                        continue
                    if evs:
                        r["states"][p].queue_events(evs)
                    diff = "saint" if p % 2 == 1 else "konten"
                    batch_items.append((r["states"][p], p, diff, legal))
                    batch_refs.append((ri, p, obs, legal))

            if batch_items:
                # Early turns only advance the board.
                any_past_early = any(
                    len(active[ri]["env"].discards[p]) + 1 >= self.MIN_COLLECT_TURN
                    for ri, p, _, _ in batch_refs
                )
                # Miai C already constructs concrete candidates. Filtering 46 slots here
                # would aggregate distinct riichi discards and change the Q window.
                batch_res = self.model.evaluate_batch(batch_items)
                for (ri, p, obs, legal), res in zip(batch_refs, batch_res):
                    r = active[ri]
                    step_actions[ri][p] = match_idx_to_legal(
                        legal, res["chosen_idx"], res["kan_tile_idx"], obs=obs, state=r["states"][p], actor=p
                    )
                    # The post-declaration discard belongs to the preceding choice.
                    if r["states"][p]._declaring or (drill_filter is None and not any_past_early):
                        continue
                    turn = max(1, int(r["states"][p].at_turn))
                    if drill_filter is None and (turn < self.MIN_COLLECT_TURN or turn > 15):
                        continue
                    all_cands = res["candidates"]
                    # Personal drills need both sides of a choice and may include early calls,
                    # late pushes and clearer contrasts outside the ordinary practice windows.
                    keep = (drill_filter(all_cands) if drill_filter is not None else
                            any(self._matches_window(all_cands, k, "avoid_four") for k in (2, 4)))
                    if keep:
                        env = r["env"]
                        log = env.mjai_log
                        kyoku_slice = list(log[find_last_kyoku_start(log):])
                        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), p)
                        primary_st, tags = self._classify_scenarios(env, p, all_cands, board, kyoku_slice)
                        focus = self._avoid_focus(all_cands, board)
                        if focus == "win":
                            # Passing up a win deserves its own South 4
                            # context. Never mix it into a generic call quiz.
                            if ("avoid_four" not in tags or board["seat_ranks"][0] != 4
                                    or board["oya"] == 0 or max(board["scores"]) < 30000):
                                continue
                            primary_st, tags = "avoid_four", ["avoid_four"]
                        # For scarce riichi/defense decisions, any turn >= min_turn is an immediate high-value hit
                        eff_min_turn = self.SCENARIO_MIN_TURN.get(target_stage, min_turn) if target_stage in ("riichi", "defense") else min_turn
                        is_target_hit = (
                            drill_filter is None and target_stage in tags
                            and turn >= eff_min_turn
                            and self._matches_window(all_cands, target_n, target_stage)
                        )
                        # Downsample very early turns (3-4) for non-target hits so pool stays well-balanced
                        if drill_filter is None and not is_target_hit and turn <= 4 and "riichi" not in tags and random.random() > 0.35:
                            continue
                        need_any = drill_filter is not None or target_stage in tags or any(len(self.pool[t]) < self.POOL_CAP for t in tags)
                        if not need_any:
                            continue
                        sh, waits = compute_hand_shanten_waits(list(env.hands[p]), r["states"][p])
                        snap = {
                            "stage": primary_st,
                            "focus": focus,
                            "tags": tags,
                            "turn": turn,
                            "shanten": sh,
                            "waits": waits,
                            "at_furiten": bool(r["states"][p].at_furiten),
                            "board": board,
                            "valid_cands": list(all_cands),
                            "env_snap": r["env"].clone(),
                            "kyoku_events": kyoku_slice,
                            "pov_seat": p,
                            "replay": {
                                "seed": r["seed"],
                                "game_mode": game_mode,
                                "ruleset": "mjsoul",
                                "difficulties": ["konten", "konten", "konten"],
                                "pov_seat": p,
                                "init_state": r["init_state"],
                                "steps": list(r["replay_steps"]),
                            },
                        }
                        collected.append((tags, snap))
                        # Stopping at the first eligible discard starves the
                        # pool of later riichi and under-pressure choices.
                        if is_target_hit and (target_stage != "avoid_four" or turn >= 11):
                            found_target = True

            for ri, r in enumerate(active):
                if r["done"]:
                    continue
                acts = step_actions[ri]
                if not acts:
                    r["done"] = True
                    continue
                step_rec = {str(p): find_legal_idx(r["obs_map"][p], act) for p, act in acts.items() if p in r["obs_map"]}
                r["replay_steps"].append(step_rec)
                r["obs_map"] = r["env"].step(acts)
                r["step_id"] += 1
                if r["env"].done():
                    r["done"] = True

        return collected

    def _take_snapshot(self, stage: str, index: int) -> dict:
        """Consume a shared snapshot across its scenario pools under self.lock."""
        selected = self.pool[stage][index]
        if stage == "avoid_four":
            rank = selected["board"]["seat_ranks"][0]
            self._avoid_streak = self._avoid_streak + 1 if rank == self._last_avoid_rank else 1
            self._last_avoid_rank = rank
            self._recent_avoid.append(selected.get("focus", "discard"))
            self._recent_avoid_sides.append(self._decision_side(selected))
        if stage == "call":
            self._recent_calls.append(self._call_profile(selected))
        seed = selected["replay"].get("seed")
        for pool in self.pool.values():
            if seed is not None:
                # Once a hand has been shown, avoid reusing it even at
                # another turn, perspective or difficulty.
                pool[:] = [item for item in pool if item["replay"].get("seed") != seed]
            else:
                pool[:] = [item for item in pool if item is not selected]
        return selected

    @classmethod
    def _decision_side(cls, item):
        pair = cls._decision_pair(item["valid_cands"])
        if pair:
            kind, act, alternative = pair
            return kind, act["q"] > alternative["q"]
        return None

    @classmethod
    def _call_profile(cls, item):
        pair = cls._decision_pair(item["valid_cands"])
        if not pair:
            return None
        _, call, skip = pair
        return (call["q"] > skip["q"], abs(call["q"] - skip["q"]) >= Q_BAD_MIN)

    def _store_snapshot(self, tags, snap):
        """Avoid letting plentiful ordinary discards evict scarce topics."""
        for tag in tags:
            pool = self.pool[tag]
            if len(pool) >= self.POOL_CAP:
                remove = 0
                if tag == "avoid_four":
                    common = Counter(x.get("focus", "discard") for x in pool).most_common(1)[0][0]
                    remove = next(i for i, x in enumerate(pool) if x.get("focus", "discard") == common)
                pool.pop(remove)
            pool.append(snap)

    def _pop_matching(
        self,
        stage: str,
        num_choices: int,
        target_turn: Optional[int] = None,
        max_turn_diff: Optional[int] = None,
        prefer_switch: bool = False,
    ) -> Optional[dict]:
        cands = []
        # Preserve rare situations in which Miai C recommends foregoing a win.
        # Using another turn from that hand would retire all of its snapshots.
        reserved = {
            item["replay"]["seed"] for item in self.pool[stage]
            if stage == "avoid_four" and item.get("focus") == "win" and item["replay"].get("seed") is not None
            and self._decision_side(item) == ("win", False)
            and self._matches_window(item["valid_cands"], num_choices, stage)
        }
        for i, item in enumerate(self.pool[stage]):
            if not self._matches_window(item["valid_cands"], num_choices, stage):
                continue
            dist = abs(item["turn"] - target_turn) if target_turn is not None else 0
            repeat = stage == "avoid_four" and item["board"]["seat_ranks"][0] == self._last_avoid_rank
            # Give a scarce opportunity to get out of fourth priority over
            # exact turn matching. After two questions in the same seat role,
            # try one fresh batch before falling back to the current pool.
            if stage == "avoid_four" and prefer_switch and self._avoid_streak >= 2 and repeat:
                continue
            if max_turn_diff is not None and dist > max_turn_diff and not (
                stage == "avoid_four" and (item.get("focus") == "win" or not repeat and self._avoid_streak >= 2)
            ):
                continue
            frequency = 0
            side_count = 0
            if stage == "avoid_four":
                focus = item.get("focus", "discard")
                side = self._decision_side(item)
                if item["replay"].get("seed") in reserved and side != ("win", False):
                    continue
                if side:
                    side_count = self._recent_avoid_sides.count(side)
                frequency = self._recent_avoid.count(focus)
                if focus == "win":
                    # Opportunities to win are scored separately. Offer
                    # one periodically and leave room for normal practice.
                    if frequency:
                        continue
                    frequency = -2 if side == ("win", False) and not side_count else -1
            elif stage == "call":
                frequency = self._recent_calls.count(self._call_profile(item))
            cands.append((repeat, frequency, side_count, dist, random.random(), i))
        if not cands:
            return None
        cands.sort()
        return self._take_snapshot(stage, cands[0][-1])

    @staticmethod
    def _puzzle_candidates(candidates: List[dict]) -> List[dict]:
        """Keep engine slots intact. Give concrete variants distinct puzzle/rollout keys."""
        options = []
        seen = set()
        reserved = {c["idx"] for c in candidates}
        next_key = 200  # Above all action slots and concrete riichi discards.
        for c in sorted(candidates, key=lambda c: -c["q"]):
            key = c["idx"]
            if key in seen:
                while next_key in reserved:
                    next_key += 1
                key = next_key
                next_key += 1
            seen.add(key)
            options.append(dict(c, option_key=key))
        return options

    @staticmethod
    def _find_matching_candidate(
        all_cands: List[dict],
        must_include_idx: Optional[int] = None,
        must_include_label: Optional[str] = None,
    ) -> Optional[dict]:
        """Prefer the exact action ID. Never conflate a discard with a riichi discard."""
        label = str(must_include_label or "").strip()
        try:
            target = int(must_include_idx) if must_include_idx is not None else None
        except (TypeError, ValueError):
            target = None
        if target is not None:
            same_slot = [c for c in all_cands if c["idx"] == target]
            if len(same_slot) == 1:
                return same_slot[0]
            if same_slot:
                all_cands = same_slot
            elif target != 37:
                return None
        if target == 37 or label == "立直":
            # Legacy archives used one action slot for every riichi discard.
            all_cands = [c for c in all_cands if c["mjai"]["type"] == "reach"]
            if label in ("", "立直"):
                return all_cands[0] if len(all_cands) == 1 else None
        if not label:
            return None

        def normalize(value):
            return value.split("(")[0].strip().removeprefix("打").removeprefix("切").strip()

        exact = [c for c in all_cands if c.get("label", "").strip() == label]
        if exact:
            return exact[0] if len(exact) == 1 else None
        matches = [c for c in all_cands if normalize(c.get("label", "")) == normalize(label)]
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _rollout_option(c: dict, max_q: float) -> dict:
        """Build the same concrete action from a live puzzle or a replay."""
        m = c["mjai"]
        kind = m["type"]
        pai = m.get("pai") if kind in ("dahai", "reach", "pon", "chi", "daiminkan", "kakan") else (
            (m.get("consumed") or [None])[0] if kind == "ankan" else None
        )
        return {
            "action_idx": c["option_key"],
            "option_key": c["option_key"],
            "action_slot": c["idx"],
            "label": c["label"],
            "mjai_type": kind,
            "pai": pai,
            "consumed": m.get("consumed", []),
            "tsumogiri": m.get("tsumogiri", False),
            "q": c["q"],
            "q_diff": max_q - c["q"],
        }

    @staticmethod
    def _with_original_cut(option, replay):
        """Keep one grade per face, but reproduce the public discard signal."""
        cut = replay.get("original_cut")
        if (isinstance(cut, dict) and type(cut.get("tsumogiri")) is bool
                and cut.get("mjai_type") in ("dahai", "reach")
                and option["mjai_type"] == cut["mjai_type"] and option["pai"] == cut.get("pai")):
            return dict(option, tsumogiri=cut["tsumogiri"])
        return option

    @classmethod
    def _four_choices(cls, ranked, actual=None):
        """Keep four buttons without encoding a special action's rank in their count.

        Preserve each side's *best* representative. Allocate remaining slots
        in rounds by action type, so two riichi choices and two ordinary
        discards are shown whenever both routes offer at least two cuts.
        Concrete variants (including red tiles) keep their own option keys.
        """
        if len(ranked) <= 4:
            return ranked
        selected = set()

        def keep(action):
            if action is not None and len(selected) < 4:
                selected.add(action["option_key"])

        keep(ranked[0])
        keep(actual)
        pair = cls._decision_pair(ranked)
        if pair:
            keep(pair[1])
            keep(pair[2])
        by_kind = {}
        for action in ranked:
            by_kind.setdefault(action["mjai"]["type"], []).append(action)
        # Show pass even if the strongest alternative to winning is a call.
        priority = ("hora", "none", "dahai", "reach", "ankan", "kakan", "daiminkan", "pon", "chi")
        order = [k for k in priority if k in by_kind] + sorted(set(by_kind).difference(priority))
        for depth in range(4):
            for kind in order:
                if depth < len(by_kind[kind]):
                    keep(by_kind[kind][depth])
            if len(selected) == 4:
                break
        return [action for action in ranked if action["option_key"] in selected]

    def _finalize_puzzle_obj(
        self,
        *,
        stage: str,
        turn: int,
        shanten: int,
        waits: List[str],
        at_furiten: bool,
        board: dict,
        all_cands: List[dict],
        num_choices: int,
        env_snap: riichienv.RiichiEnv,
        kyoku_events: List[dict],
        pov_seat: int,
        replay_info: dict,
        imported: bool = False,
        must_include_idx: Optional[int] = None,
        must_include_label: Optional[str] = None,
        remember: bool = True,
    ) -> Tuple[dict, dict]:
        all_cands = self._puzzle_candidates(all_cands)
        is_free = (num_choices == 0)
        top_k = 4 if is_free else num_choices
        actual_cand = self._find_matching_candidate(all_cands, must_include_idx, must_include_label)
        actual_idx = actual_cand["option_key"] if actual_cand is not None else None
        cands = all_cands[:top_k]
        visible = None
        if num_choices == 4:
            cands = self._four_choices(all_cands, actual_cand)
            visible = {c["option_key"] for c in cands}
            if actual_cand is not None:
                # A replay may compare more moves *after* submitting. Preserve
                # existing top-four rollouts and both declaration variants.
                compare = set(visible)
                compare.update(c["option_key"] for c in all_cands[:4])
                reaches = [c for c in all_cands if c["mjai"]["type"] == "reach"]
                compare.update(c["option_key"] for c in reaches[:2])
                cands = [c for c in all_cands if c["option_key"] in compare]

        # Preserve both sides of the question, even when several variants
        # of one side outrank the other. Always retain Miai C's best move.
        pair = self._decision_pair(all_cands)
        if visible is None and pair and (stage in ("call", "riichi", "all_last", "avoid_four") or pair[0] == "win"):
            _, action, alternative = pair
            if top_k == 2:
                cands = [all_cands[0], alternative if all_cands[0] is action else action]
            else:
                required = [action, alternative]
                if pair[0] == "win":
                    required.extend(c for c in all_cands if c["mjai"]["type"] == "none")
                for candidate in required:
                    if candidate not in cands:
                        cands.append(candidate)

        if actual_cand is not None and actual_cand["option_key"] not in {c["option_key"] for c in cands}:
            cands = cands + [actual_cand]
        # Extra specials and the player's actual choice may interleave in score.
        cands.sort(key=lambda c: -c["q"])
        rel_probs = self._calc_rel_probs(cands)
        max_q = all_cands[0]["q"]
        policy = miai_policy.current("rollout")
        n_rollouts = self._rollouts_for_choices(num_choices, policy)
        vis_counts = count_visible_tiles(board)
        safe, riichi = self._public_genbutsu(kyoku_events)
        discard_info = {}

        def _build_opt(c: dict, rank_idx: int, rel_p: float) -> dict:
            opt = self._with_original_cut(self._rollout_option(c, max_q), replay_info)
            if opt["mjai_type"] in ("dahai", "reach") and opt["pai"]:
                # Ranking, declaring riichi and discarding a red copy do not
                # change the post-discard shape or the number of unseen tiles.
                face = mjai_to_deaka(opt["pai"])
                if face not in discard_info:
                    info = compute_discard_ukeire(board, opt["pai"], include_tiles=True,
                                                  visible=vis_counts, include_furiten=True)
                    info["effective_tiles"] = info.pop("tiles")
                    if info["shanten"] == 0 and any(
                            m["type"] != "ankan" for m in board.get("melds", [[]])[0]):
                        info["ordinary_ron_yaku"] = open_ron_waits(
                            env_snap.hands[pov_seat], env_snap.melds[pov_seat], opt["pai"],
                            info["effective_tiles"], board["seat_winds"][0], board["round_label"][0])
                    info["genbutsu_vs"] = sorted(
                        (seat - pov_seat) % 4 for seat in riichi
                        if seat != pov_seat and face in safe[seat]
                    )
                    discard_info[face] = info
                opt.update(discard_info[face])
            return {
                **opt,
                "rank": rank_idx + 1,
                "rel_prob": c["prob"],
                "miai_prob": c.get("miai_prob",c["prob"]/100),
                "training_loss": opt["q_diff"],
                "raw_prob": c["prob"],
                "is_best": is_near_best(opt["q_diff"]),
                "is_actual": (actual_idx is not None and c["option_key"] == actual_idx),
            }

        ranked = [_build_opt(c, idx_r, rp) for idx_r, (c, rp) in enumerate(zip(cands, rel_probs))]
        all_rel_probs = self._calc_rel_probs(all_cands)
        all_legal = [_build_opt(c, idx_r, rp) for idx_r, (c, rp) in enumerate(zip(all_cands, all_rel_probs))]

        hand_pos: Dict[str, int] = {}
        for idx_h, p in enumerate(board["human_hand"]):
            if p not in hand_pos:
                hand_pos[p] = idx_h
        non_discard_order = {"reach": 0, "pon": 1, "chi": 2, "daiminkan": 3, "ankan": 4, "kakan": 5, "none": 9}

        def _opt_order_key(opt: dict):
            if opt["mjai_type"] == "dahai" and opt.get("pai") in hand_pos:
                return (0, hand_pos[opt["pai"]], "")
            return (1, non_discard_order.get(opt["mjai_type"], 8), opt.get("label", ""))

        ordered = sorted((o for o in ranked if visible is None or o["action_idx"] in visible), key=_opt_order_key)
        letters = ["A", "B", "C", "D", "E", "F", "G", "H"]
        for i, opt in enumerate(ordered):
            opt["letter"] = letters[i] if i < len(letters) else str(i + 1)

        stage_cn = self.SCENARIO_CN.get(stage, "综合随机")
        puzzle_id = uuid.uuid4().hex[:12]

        pz_obj = {
            "puzzle_id": puzzle_id,
            "_imported": imported,
            "mode": "free" if is_free else "single",
            "n_rollouts": n_rollouts,
            "deep_rollouts": self.deep_rollouts_target(policy),
            "rollout_model": policy,
            "stage": stage,
            "stage_cn": stage_cn,
            "turn": turn,
            # A 4-choice drill can have just two legal calls.
            "requested_num_choices": num_choices,
            "num_choices": 0 if is_free else len(ordered),
            "shanten": shanten,
            "waits": waits,
            "at_furiten": at_furiten,
            "board": board,
            "hidden_hands": extract_hidden_hands(env_snap, pov_seat),
            "ron_tiles": compute_ron_tiles(env_snap, pov_seat),
            "replay": replay_info,
            "options": ordered,
            "ranked": ranked,
            "all_legal": all_legal,
            "model_tag": self.model.tag,
            "primary": self.model.tag,
            "teacher_version": SCORE_VERSION,
            "score_version": SCORE_VERSION,
            "analysis_status": "computing",
            "analysis": None,
        }
        job_meta = {
            "puzzle_id": puzzle_id,
            "env_snap": env_snap,
            "kyoku_events": kyoku_events,
            "pov_seat": pov_seat,
            "board": board,
            "ranked": ranked,
            "all_legal": all_legal,
            # Include the real move even when its estimated loss is large.
            # Imported mistakes need the same number of trials for all choices.
            "force_all_options": imported,
            "ruleset": replay_info.get("ruleset", "tenhou"),
            "n_rollouts": n_rollouts,
            "rollout_model": policy,
        }
        from move_diagnosis import diagnoses
        pz_obj["diagnoses"] = diagnoses(pz_obj)
        import review_reasons
        pz_obj["lens"] = review_reasons.annotate(pz_obj,kyoku_events,pov_seat)
        if remember:
            # Capture before API-specific fields or review tickets are attached.
            job_meta["coach_source"] = pz_obj.copy()
            self._store_job_meta(puzzle_id, job_meta)
        return pz_obj, job_meta

    def _build_one_puzzle(
        self,
        stage: str,
        num_choices: int,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Optional[Tuple[dict, dict]]:
        picked = None
        target_turn = self._sample_target_turn(stage)
        max_batches = 6 if stage in ("call", "riichi", "defense") else 4
        for attempt in range(max_batches):
            if cancel_check is not None and cancel_check():
                return None
            with self.lock:
                max_diff = 2 if attempt == 0 else (3 if attempt == 1 else None)
                picked = self._pop_matching(stage, num_choices, target_turn=target_turn,
                                            max_turn_diff=max_diff, prefer_switch=attempt == 0)
            if picked is not None:
                break
            collected = self._rollout_batch_rounds(
                target_stage=stage,
                target_n=num_choices,
                n_rounds=self._batch_rounds,
                min_turn=target_turn if attempt < 2 else self.SCENARIO_MIN_TURN.get(stage, self.MIN_COLLECT_TURN),
                cancel_check=cancel_check,
            )
            if collected:
                with self.lock:
                    for tags, snap in collected:
                        self._store_snapshot(tags, snap)
            if cancel_check is not None and cancel_check():
                return None

        if picked is None:
            with self.lock:
                # Relax the preferred score window only within this scenario.
                # Borrowing an unrelated puzzle would corrupt practice stats.
                pool_list = self.pool[stage]
                if pool_list:
                    eff_k = 4 if num_choices == 0 else num_choices
                    def _score_fallback(item):
                        vc = item["valid_cands"]
                        enough = 1 if len(vc) >= eff_k else 0
                        dq01 = vc[0]["q"] - vc[1]["q"]
                        has_trap = 1 if (eff_k == 4 and len(vc) >= 4 and (vc[0]["q"] - vc[3]["q"]) >= 0.60) else 0
                        return (enough, has_trap, -abs(dq01 - 0.35))

                    eligible = [
                        i for i, item in enumerate(pool_list)
                        if num_choices == 2 or not is_near_best(
                            item["valid_cands"][0]["q"] - item["valid_cands"][:4][-1]["q"]
                        )
                    ]
                    if eligible:
                        best_i = max(eligible, key=lambda i: _score_fallback(pool_list[i]))
                        picked = self._take_snapshot(stage, best_i)

        if picked is None:
            raise RuntimeError(f"「{self.SCENARIO_CN[stage]}」暂未找到合适题目，请重试或切换场景")

        display_stage = picked["stage"] if stage == "all" else stage
        return self._finalize_puzzle_obj(
            stage=display_stage,
            turn=picked["turn"],
            shanten=picked["shanten"],
            waits=picked["waits"],
            at_furiten=picked["at_furiten"],
            board=picked["board"],
            all_cands=picked["valid_cands"],
            num_choices=num_choices,
            env_snap=picked["env_snap"],
            kyoku_events=picked["kyoku_events"],
            pov_seat=picked["pov_seat"],
            replay_info=picked["replay"],
            remember=False,  # Ordinary puzzles enter the coach cache only on delivery.
        )

    def _enqueue_analysis(
        self,
        pz_obj: dict,
        job_meta: dict,
        prefetch_key: Optional[Tuple[str, int]] = None,
        background: bool = False,
    ) -> dict:
        with self._worker_cv:
            if self._stopping:
                raise ValueError("题库正在关闭")
            if not background:
                self._cancel_jobs_locked(keep_queued=True)
                if prefetch_key is not None:
                    self._prefetch_target = prefetch_key
            self._store_analysis(pz_obj["puzzle_id"], "computing")
            if background:
                self._pending_jobs.append(dict(job_meta))
            else:
                self._pending_jobs.insert(0, dict(job_meta))
            self._worker_cv.notify_all()
        return pz_obj

    def build_puzzle_from_replay(
        self,
        seed: int,
        game_mode: str,
        pov_seat: int,
        steps: List[Dict[str, int]],
        difficulties: Optional[List[str]] = None,
        max_choices: int = 4,
        init_state: Optional[dict] = None,
        background: bool = False,
        ruleset: str = "tenhou",
        original_cut: Optional[dict] = None,
        must_include_idx: Optional[int] = None,
        must_include_label: Optional[str] = None,
        defer_analysis: bool = False,
        on_demand: bool = False,
        live_candidates: Optional[List[dict]] = None,
        cached_turn: Optional[dict] = None,
    ) -> dict:
        """Convert ANY live-game replay snapshot into an interactive 一念之间 puzzle with rollout analysis."""
        if not defer_analysis:
            self.start_worker()
        pov = int(pov_seat) % 4
        env, obs_map, states, kyoku_start = replay_env_to_steps(
            seed, game_mode, steps, encode_seat=pov, init_state=init_state, ruleset=ruleset
        )
        if env.done() or pov not in obs_map:
            raise ValueError("该局面当前不是可操作回合，无法转为一念之间题目")

        if live_candidates:
            all_cands = live_candidates
        else:
            res = self.model.evaluate_state(states[pov], pov, "konten", obs_map[pov].legal_actions())
            all_cands = res.get("candidates") or res["top"]
            if cached_turn:
                from miai_live import apply_cached_weights
                all_cands = apply_cached_weights(all_cands, cached_turn)
        if len(all_cands) < 2:
            raise ValueError("该回合仅有 1 个合法动作，无需抉择")

        target_k = self._normalize_num_choices(max_choices)

        kyoku_slice = list(env.mjai_log[kyoku_start:])
        turn = max(1, int(states[pov].at_turn))
        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), pov)
        stage, _ = self._classify_scenarios(env, pov, all_cands, board, kyoku_slice)
        sh_pov, waits = compute_hand_shanten_waits(list(env.hands[pov]), states[pov])

        replay_info = {
            "seed": int(seed),
            "game_mode": game_mode,
            "ruleset": ruleset,
            **({"original_cut": original_cut} if original_cut else {}),
            "difficulties": difficulties or ["konten", "konten", "konten"],
            "pov_seat": pov,
            "init_state": init_state,
            "steps": list(steps),
        }
        pz_obj, job_meta = self._finalize_puzzle_obj(
            stage=stage,
            turn=turn,
            shanten=sh_pov,
            waits=waits,
            at_furiten=bool(states[pov].at_furiten),
            board=board,
            all_cands=all_cands,
            num_choices=target_k,
            env_snap=env.clone(),
            kyoku_events=kyoku_slice,
            pov_seat=pov,
            replay_info=replay_info,
            imported=True,
            must_include_idx=must_include_idx,
            must_include_label=must_include_label,
            remember=not defer_analysis,
        )
        if defer_analysis:
            pz_obj["analysis_status"] = "idle"
            return pz_obj
        if live_candidates or cached_turn:
            from miai_live import puzzle_view
            pz_obj, job_meta = puzzle_view(pz_obj, job_meta)
        else:
            from training_model import prepare
            pz_obj, job_meta = prepare(pz_obj, job_meta)
        self._store_job_meta(pz_obj["puzzle_id"], job_meta)
        if on_demand:
            # Unlike explain_only we need the complete teacher policy and replay
            # metadata for later verified comparisons, but no automatic job.
            pz_obj.update(analysis_status="idle", analysis=None)
            return pz_obj
        return self._enqueue_analysis(pz_obj, job_meta, background=background)

    def cancel_preview(self, puzzle_id):
        with self._worker_cv:
            self._cancel_jobs_locked(puzzle_id, preview=True, keep_queued=True)
            self._worker_cv.notify_all()
        return {"ok": True}

    def cancel_active_analysis(self, analysis_id: Optional[str] = None) -> dict:
        """An ID targets only that deep request. No ID retains cancel-all behavior."""
        with self._worker_cv:
            self._cancel_jobs_locked(analysis_id)
            self._worker_cv.notify_all()
        return {"ok": True}

    @staticmethod
    def _deep_options(
        legal: List[dict],
        ranked: Optional[List[dict]],
        picked_option_key: Optional[int],
        cached_ranked: Optional[List[dict]] = None,
    ) -> List[dict]:
        """Use client options as identifiers only. Simulate server-verified moves together."""
        by_key = {o["option_key"]: o for o in legal}
        requested = set()
        for saved in ranked or []:
            key = saved.get("option_key", saved.get("action_idx"))
            if (type(key) is not int or key not in by_key or key in requested
                    or saved.get("action_idx", key) != key):
                raise ValueError("推演选项编号与当前局面不符或重复，请重新出题")
            current = by_key[key]
            # A slot may have multiple legal red-five / kan variants. A stale
            # snapshot must never attach one variant's result to another.
            if (any(saved.get(k) is not None and saved[k] != current[k]
                    for k in ("action_slot", "mjai_type", "pai", "tsumogiri"))
                    or (saved.get("consumed") is not None
                        and saved["consumed"] != current["consumed"])):
                raise ValueError("推演选项与还原后的动作不一致，请重新出题")
            if (current["consumed"] and not saved.get("consumed")
                    and sum(o["action_slot"] == current["action_slot"] for o in legal) > 1
                    and saved.get("label") != current["label"]):
                raise ValueError("存档未区分同一动作的不同用牌，请重新出题")
            requested.add(key)

        if cached_ranked is not None:
            # Never drop an imported mistake, even when it ranked below the
            # preview's normal cutoff. Keep cache entries immutable across retries.
            # Keep the optional comparison selected after answering, too.
            requested.update(o["option_key"] for o in cached_ranked)
        elif not requested:
            requested = {o["option_key"] for o in legal[:4]}
        if picked_option_key is not None:
            if type(picked_option_key) is not int or picked_option_key not in by_key:
                raise ValueError("所选动作在当前局面中不合法，请重新作答")
            requested.add(picked_option_key)
        return [o for o in legal if o["option_key"] in requested]

    def start_deep_analysis(
        self,
        puzzle_id: Optional[str] = None,
        replay: Optional[dict] = None,
        ranked: Optional[List[dict]] = None,
        n_rollouts: Optional[int] = None,
        picked_option_key: Optional[int] = None,
        perspective: str = "public",
        horizon: str = "hand",
        queued: bool = False,
        smart: bool = False,
        seconds: int = 0,
    ) -> dict:
        """Start a high-precision deep rollout (fixed valid pairs) for an active or imported puzzle."""
        if perspective not in ("public", "original"):
            raise ValueError("未知的推演视角")
        self.start_worker()
        policy = miai_policy.current("rollout")
        target_n = self.deep_rollouts_target(policy)
        if horizon not in ("hand", "match"):
            raise ValueError("未知的推演范围")
        match = horizon == "match"
        if match and (not ranked or len(ranked) != 2):
            raise ValueError("终局推演需选择两种不同打法")

        base_meta = None
        if puzzle_id:
            with self.lock:
                base_meta = self._job_metas.get(puzzle_id)

        if base_meta is not None:
            ruleset = base_meta.get("ruleset", "tenhou")
            env_snap = base_meta["env_snap"]
            kyoku_events = base_meta["kyoku_events"]
            pov_seat = base_meta["pov_seat"]
            board = base_meta["board"]
            opts_to_run = self._deep_options(
                base_meta["all_legal"], ranked, None if match else picked_option_key,
                cached_ranked=None if match else base_meta["ranked"]
            )
        elif replay and replay.get("seed") is not None:
            ruleset = replay.get("ruleset", "tenhou")
            pov_seat = int(replay.get("pov_seat", 0)) % 4
            env, obs_map, states, kyoku_start = replay_env_to_steps(
                int(replay["seed"]),
                str(replay.get("game_mode") or "4p-red-half"),
                list(replay.get("steps") or []),
                encode_seat=pov_seat,
                init_state=replay.get("init_state"), ruleset=ruleset,
            )
            if env.done() or pov_seat not in obs_map:
                raise ValueError("该局面无法还原到可操作回合，无法启动深度推演")
            env_snap = env.clone()
            kyoku_events = list(env.mjai_log[kyoku_start:])
            board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_events), pov_seat)
            res = self.model.evaluate_state(states[pov_seat], pov_seat, "konten", obs_map[pov_seat].legal_actions())
            all_cands = self._puzzle_candidates(res.get("candidates") or res["top"])
            legal = [self._with_original_cut(self._rollout_option(c, all_cands[0]["q"]), replay)
                     for c in all_cands]
            opts_to_run = self._deep_options(legal, ranked, None if match else picked_option_key)
        else:
            raise ValueError("缺少题目缓存或读档信息，无法启动深度推演")

        analysis_id = f"deep_{uuid.uuid4().hex[:10]}"
        job_meta = {
            "puzzle_id": analysis_id,
            "env_snap": env_snap,
            "kyoku_events": kyoku_events,
            "pov_seat": pov_seat,
            "board": board,
            "ranked": opts_to_run,
            "ruleset": ruleset,
            "horizon": horizon,
            "n_rollouts": target_n,
            "rollout_model": policy,
            "force_all_options": True,
            "perspective": perspective,
        }
        with self._worker_cv:
            if self._stopping:
                raise ValueError("题库正在关闭")
            if not queued:
                self._cancel_jobs_locked(keep_queued=True)
            self._store_analysis(analysis_id, "computing", progress=(0, target_n))
            if queued:
                self._pending_jobs.append(dict(job_meta, _queued=True))
            else:
                self._pending_jobs.insert(0, job_meta)
            self._worker_cv.notify_all()
        return {
            "analysis_id": analysis_id,
            "n_rollouts": target_n,
            "rollout_model": policy,
            "perspective": perspective,
            "horizon": horizon,
            "status": "computing",
        }

    def _claim_face_locked(self, key, on_demand=False):
        prepared = self._next_ready[key].pop(0)
        puzzle = prepared.puzzle
        pid = puzzle["puzzle_id"]
        self._store_job_meta(pid, dict(prepared.meta, coach_source=puzzle.copy()))

        running = self._running_job
        if on_demand:
            if running and running.get("_warm") is prepared:
                running["cancelled"] = True
            puzzle.update(analysis_status="idle", analysis=None)
            return puzzle
        if prepared.result is not None:
            puzzle.update(analysis_status="ready", analysis=prepared.result)
        elif running and running.get("_warm") is prepared and not running.get("cancelled"):
            # Promotion and publication share _worker_cv. Subsequent callbacks
            # write to the polling cache only, never to a response being encoded.
            running.pop("_warm")
            if "_partial" in running:
                data, progress = running.pop("_partial")
                puzzle.update(analysis_status="partial", analysis=data, analysis_progress=list(progress))
        else:
            self._pending_jobs.insert(0, dict(prepared.meta))
        self._store_analysis(pid, puzzle["analysis_status"], puzzle["analysis"], puzzle.get("analysis_progress"))
        return puzzle

    def get_puzzle(self, stage: str = "all", num_choices: int = 4, *, on_demand=False) -> dict:
        # Old ordinary-question clients can still send the retired choice.
        key = (self._normalize_stage(stage), 0 if self._normalize_num_choices(num_choices)==0 else 4)
        request = object()
        try:
            with self._worker_cv:
                if self._stopping:
                    raise RuntimeError("题库正在关闭")
                self._cancel_jobs_locked(keep_queued=True)
                self._foreground_request = request
                self._prefetch_target = key
                self.start_worker()
                self._worker_cv.notify_all()
                # Only wait for a question being built, never for a rollout.
                self._worker_cv.wait_for(lambda: (
                    self._foreground_request is not request
                    or self._next_ready.get(key) or self._building_key is None
                ))
                if self._foreground_request is not request:
                    raise RuntimeError("出题请求已取消")
                if self._next_ready.get(key):
                    return self._claim_face_locked(key, on_demand)
                self._building_key = key

            self._build_face(key, background=False)
            with self._worker_cv:
                if self._foreground_request is not request:
                    raise RuntimeError("出题请求已取消")
                if not self._next_ready.get(key):
                    raise RuntimeError("未能生成足够有效选项的题目，请重试")
                return self._claim_face_locked(key, on_demand)
        finally:
            with self._worker_cv:
                if self._foreground_request is request:
                    self._foreground_request = None
                    self._worker_cv.notify_all()


_bank: Optional[PuzzleBank] = None
_bank_lock = threading.Lock()


def get_puzzle_bank() -> PuzzleBank:
    global _bank
    with _bank_lock:
        if _bank is None:
            _bank = PuzzleBank()
        return _bank


def shutdown_puzzle_bank():
    global _bank
    with _bank_lock:
        if _bank is not None:
            _bank.shutdown()
            _bank = None
