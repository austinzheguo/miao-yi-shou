"""Offline checks for scenario selection and server-verified free-choice rollouts."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mahjong_engine import TILE_NAMES_37
from move_scoring import SCORE_VERSION
from puzzle_gen import PuzzleBank, open_ron_waits
import riichienv


def bank_with(candidates):
    model = SimpleNamespace(
        tag="test", is_cuda=False, hw_profile={"prefetch_depth": 1, "batch_rounds": 1},
        evaluate_state=Mock(return_value={"candidates": candidates}),
    )
    with patch("puzzle_gen.MiaiModel.get", return_value=model):
        bank = PuzzleBank()
    bank.start_worker = Mock()  # Inspect the job before the worker consumes it.
    return bank


def discard(idx, gap):
    pai = TILE_NAMES_37[idx % 100]
    return {"idx": idx, "q": -gap, "prob": 10, "label": str(idx),
            "mjai": {"type": "reach" if idx >= 100 else "dahai", "pai": pai}}


REPLAY = dict(seed=3, game_mode="4p-red-half", steps=[], pov_seat=0, init_state={"oya": 0})


class OpenWaitTests(unittest.TestCase):
    def test_shape_and_ordinary_ron_yaku_are_independent(self):
        # 234p 456s 67m SS + 9s. With open 123m neither side has yaku,
        # even when the winning tile is a red five. Open white pon supplies it.
        hand = [4*t+1 for t in (10, 11, 12, 21, 22, 23, 5, 6, 28)] + [114, 105]
        chi = riichienv.Meld(riichienv.MeldType.Chi, [0, 4, 8], True, 3, 0)
        pon = riichienv.Meld(riichienv.MeldType.Pon, [124, 125, 126], True, 3, 124)
        waits = [{"pai": "5m"}, {"pai": "8m"}]
        self.assertEqual(riichienv.calculate_shanten(hand[:-1]), 0)
        self.assertEqual(open_ron_waits(hand, [chi], "9s", waits, "东", "东"), [])
        self.assertEqual(open_ron_waits(hand, [pon], "9s", waits, "东", "东"), ["5m", "8m"])


class DeepAnalysisTests(unittest.TestCase):
    def test_shutdown_stops_an_idle_worker_and_cancels_queued_rollouts(self):
        bank = self.bank
        bank._pause_bg = 1
        PuzzleBank.start_worker(bank)
        bank.shutdown()
        self.assertFalse(bank._worker.is_alive())
        self.assertEqual(bank.get_analysis(self.pid)["status"], "cancelled")

    def setUp(self):
        self.bank = bank_with([discard(key, rank) for rank, key in enumerate([1, 2, 4, 6, 8, 10, 0])])
        self.puzzle = self.bank.build_puzzle_from_replay(**REPLAY, max_choices=0, must_include_idx=8)
        self.pid = self.puzzle["puzzle_id"]

    def test_replay_without_preview_retains_verified_moves(self):
        bank = bank_with([discard(key, rank) for rank, key in enumerate([1, 2, 4, 6, 8, 10])])
        face = bank.build_puzzle_from_replay(**REPLAY, max_choices=0, on_demand=True)
        self.assertEqual(face["analysis_status"], "idle")
        self.assertFalse(bank._pending_jobs)
        self.assertTrue(face["all_legal"])
        bank.start_deep_analysis(face["puzzle_id"], picked_option_key=10)
        self.assertIn(10, [o["option_key"] for o in bank._pending_jobs[0]["ranked"]])

    def test_cached_free_answer_zero_added_to_same_job_including_original_mistake(self):
        self.assertEqual(self.puzzle["score_version"], SCORE_VERSION)
        preview = self.bank._pending_jobs[0]
        with patch("puzzle_gen.analyze_puzzle_options", return_value={}) as roll:
            self.bank._run_analysis(preview)
            self.assertEqual(roll.call_args.kwargs["perspective"], "public")
            self.bank.start_deep_analysis(self.pid, picked_option_key=0, n_rollouts=500,
                                          perspective="original")
            self.assertEqual(len(self.bank._pending_jobs), 1)
            self.bank._run_analysis(self.bank._pending_jobs[0])
            args, kwargs = roll.call_args
            self.assertEqual([o["option_key"] for o in args[4]], [1, 2, 4, 6, 8, 0])
            self.assertTrue(kwargs["force_all_options"])
            self.assertEqual(kwargs["perspective"], "original")
            self.assertEqual(kwargs["n_rollouts"], 200)
        self.bank.start_deep_analysis(self.pid, picked_option_key=8)
        self.assertEqual([o["option_key"] for o in self.bank._pending_jobs[0]["ranked"]], [1, 2, 4, 6, 8])
        self.assertEqual(len(preview["ranked"]), 5)
        self.bank.model.evaluate_state.assert_called_once()

    def test_cached_comparison_runs_with_preview_original_and_free_choice(self):
        other = next(o for o in self.puzzle["all_legal"] if o["action_idx"] == 10)
        self.bank.start_deep_analysis(self.pid, ranked=[dict(other, q=50)], picked_option_key=0)
        actions = self.bank._pending_jobs[0]["ranked"]
        self.assertEqual([a["option_key"] for a in actions], [1, 2, 4, 6, 8, 10, 0])
        self.assertEqual(actions[-2]["q_diff"], 5)
        self.assertEqual(len(self.puzzle["ranked"]), 5)

    def test_after_cache_eviction_recompute_legal_actions_and_ignore_client_scores(self):
        self.bank._job_metas.clear()
        submitted = [dict(o, q=9999) for o in self.puzzle["ranked"]]
        submitted.append(self.puzzle["all_legal"][-1])
        self.bank.start_deep_analysis(self.pid, self.puzzle["replay"], submitted, picked_option_key=0)
        job = self.bank._pending_jobs[0]
        self.assertEqual([o["option_key"] for o in job["ranked"]], [1, 2, 4, 6, 8, 0])
        self.assertEqual(job["ranked"][-1]["q_diff"], 6)
        self.assertEqual(job["perspective"], "public")
        self.assertEqual(self.bank.model.evaluate_state.call_count, 2)
        self.bank.start_deep_analysis(replay=REPLAY, picked_option_key=10)
        self.assertEqual([o["option_key"] for o in self.bank._pending_jobs[0]["ranked"]], [1, 2, 4, 6, 10])

    def test_reject_invalid_keys_and_altered_actions_without_cancelling_current_analysis(self):
        original = self.bank._pending_jobs[0]
        for pid in (self.pid, None):
            for key in (False, "0", 0.0, -1, 999):
                with self.assertRaises(ValueError):
                    self.bank.start_deep_analysis(pid, REPLAY, picked_option_key=key)
            for options in ([{"action_idx": 1, "option_key": 0}],
                            [{"action_idx": 0, "pai": "5mr"}], [{"action_idx": 0}] * 2):
                with self.assertRaises(ValueError):
                    self.bank.start_deep_analysis(pid, REPLAY, options, picked_option_key=0)
        with self.assertRaises(ValueError):
            self.bank.start_deep_analysis(self.pid, perspective="unknown")
        self.assertIs(self.bank._pending_jobs[0], original)

    def test_red_variant_has_independent_option_key(self):
        calls = [{"idx": 39, "q": -i, "label": tile, "mjai": {"type": "chi", "pai": "4m",
                  "consumed": ["3m", tile]}} for i, tile in enumerate(["5m", "5mr"])]
        legal = [self.bank._rollout_option(c, 0) for c in self.bank._puzzle_candidates(calls)]
        selected = self.bank._deep_options(legal, legal[:1], 200)
        self.assertEqual([o["consumed"][-1] for o in selected], ["5m", "5mr"])
        for changed in (dict(legal[1], consumed=[], label="吃"), dict(legal[1], consumed=["3m", "5m"])):
            with self.assertRaises(ValueError):
                self.bank._deep_options(legal, [changed], 200)

    def test_deep_replaces_preview_and_prewarm_and_rejects_late_results(self):
        running = self.bank._pending_jobs.pop(0)
        self.bank._running_job = running
        self.bank._publish_job(running, "partial", {"0": {}}, (10, 50))
        next_id = self.bank.build_puzzle_from_replay(**REPLAY, background=True)["puzzle_id"]
        self.assertEqual(self.bank.get_analysis(next_id)["status"], "computing")
        self.bank.start_deep_analysis(self.pid, picked_option_key=0)
        self.assertTrue(running["cancelled"])
        self.bank._publish_job(running, "partial", {"0": {}}, (20, 50))
        self.bank._publish_job(running, "ready", {"0": {}})
        self.assertIsNone(self.bank._running_job)
        for pid in (self.pid, next_id):
            self.assertEqual(self.bank.get_analysis(pid)["status"], "cancelled")

    def test_stale_cancel_cannot_interrupt_newer_request_or_prewarm(self):
        first = self.bank.start_deep_analysis(self.pid)["analysis_id"]
        second = self.bank.start_deep_analysis(self.pid)["analysis_id"]
        next_id = self.bank.build_puzzle_from_replay(**REPLAY, background=True)["puzzle_id"]
        self.bank.cancel_active_analysis(first)
        self.bank.cancel_active_analysis(next_id)
        self.assertEqual(self.bank.get_analysis(first)["status"], "cancelled")
        self.assertEqual(self.bank.get_analysis(second)["status"], "computing")
        self.bank.cancel_active_analysis(second)
        self.assertEqual(self.bank.get_analysis(second)["status"], "cancelled")
        self.assertEqual(self.bank.get_analysis(next_id)["status"], "computing")
        self.assertEqual([j["puzzle_id"] for j in self.bank._pending_jobs], [next_id])
        self.bank.cancel_active_analysis()
        self.assertEqual(self.bank.get_analysis(next_id)["status"], "cancelled")
        self.assertEqual(self.bank._pending_jobs, [])


class ScenarioTests(unittest.TestCase):
    def test_mode_is_independent_of_the_number_of_legal_choices(self):
        calls = [{"idx": i, "q": -j, "prob": 50, "label": name, "mjai": {"type": name}}
                 for j, (i, name) in enumerate(((41, "pon"), (45, "none")))]
        for mode in (0, 2, 4):
            with self.subTest(mode=mode):
                pz = bank_with(calls).build_puzzle_from_replay(**REPLAY, max_choices=mode)
                self.assertEqual(pz["requested_num_choices"], mode)
                self.assertEqual(len(pz["options"]), 2)
                self.assertEqual(pz["num_choices"], 2 if mode else 0)

    def test_empty_specialized_pool_never_returns_a_generic_position(self):
        bank = bank_with([])
        bank.pool["all"].append({"valid_cands": [discard(1, 0), discard(2, .5)]})
        bank._rollout_batch_rounds = Mock(return_value=[])
        with self.assertRaisesRegex(RuntimeError, "鸣牌判断"):
            bank._build_one_puzzle("call", 2)
        self.assertEqual(len(bank.pool["all"]), 1)

    def test_discard_under_pressure_is_neither_efficiency_nor_assumed_deal_in(self):
        # Only our own hand is accessible. The rotating seat tests public meld mapping.
        env = SimpleNamespace(riichi_declared=[False] * 4, round_wind=0, kyoku_idx=0,
                              hands={3: [0, 4, 8, 17, 24, 32, 40, 64, 68, 104, 105, 108, 128, 132]})
        board = {"melds": [[], [{"type": "pon"}, {"type": "ankan"}], [], []]}
        events = [{"type": "start_kyoku"}]

        def classify():
            return PuzzleBank._classify_scenarios(env, 3, [discard(0, 0), discard(1, .3)], board, events)

        self.assertEqual(classify(), ("efficiency", ["all", "efficiency"]))
        board["melds"][1][1] = {"type": "chi"}
        with patch("puzzle_gen.compute_ron_tiles", side_effect=AssertionError("private information")):
            self.assertEqual(classify(), ("defense", ["all", "defense"]))
            events.append({"type": "dahai", "pai": "1m", "actor": 0})
            self.assertEqual(classify(), ("all", ["all"]))
            env.riichi_declared[1] = True
            self.assertEqual(classify(), ("defense", ["all", "defense"]))
            events.append({"type": "dahai", "pai": "1m", "actor": 1})
            self.assertEqual(classify(), ("all", ["all"]))

    def test_keep_both_sides_of_specialized_choice(self):
        calls = [{"idx": idx, "q": -i, "prob": 20, "label": kind, "mjai": {"type": kind}}
                 for i, (idx, kind) in enumerate([(38, "chi"), (41, "pon"), (45, "none")])]
        for candidates, expected in [
            (calls, ["chi", "none"]),
            ([discard(101, 0), discard(102, .5), discard(1, .7)], ["reach", "dahai"]),
            ([discard(1, 0), discard(2, .5), discard(101, .7)], ["dahai", "reach"]),
        ]:
            puzzle = bank_with(candidates).build_puzzle_from_replay(**REPLAY, max_choices=2)
            self.assertEqual([o["mjai_type"] for o in puzzle["ranked"]], expected)


if __name__ == "__main__":
    unittest.main()
