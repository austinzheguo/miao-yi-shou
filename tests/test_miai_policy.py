"""Offline guards for live model switching and the two rollout horizons."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import miai_policy as ai
from puzzle_gen import PuzzleBank, _PreparedPuzzle


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(ai, "warm"))
        self.enterContext(patch.object(ai, "available", return_value=True))
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        ai.activate(self.folder)
        model = NS(hw_profile={"prefetch_depth": 1, "batch_rounds": 1}, is_cuda=True)
        with patch("puzzle_gen.MiaiModel.get", return_value=model):
            self.bank = PuzzleBank()

    def test_model_is_fixed_and_no_preferences_are_written(self):
        self.assertEqual(ai.current("opponent"), "miai")
        self.assertEqual(ai.current("rollout"), "miai")
        self.assertFalse((self.folder/"model_preferences.json").exists())

    def test_unavailable_is_visible_and_cannot_fall_back(self):
        with patch.object(ai,"available",return_value=False):
            self.assertFalse(ai.status()["available"])
            self.assertEqual(ai.status()["rollout"],"miai")
            self.assertTrue(ai.status()["notice"])

    def test_choice_counts(self):
        self.assertEqual(self.bank.deep_rollouts_target(),200)
        self.assertEqual(self.bank._rollouts_for_choices(4),200)
        self.assertEqual(self.bank._rollouts_for_choices(2),200)

    def test_pinned_model_on_partials_and_finals(self):
        def simulate(*args, **kw):
            self.assertEqual(kw["rollout_model"], "miai")
            self.assertEqual(kw["n_rollouts"], 200)
            self.assertTrue(kw["control"].fixed)
            self.assertFalse(kw["control"].smart)
            self.assertEqual(kw["control"].seconds, 0)
            kw["on_partial"]({5: {"n_rollouts": 2}}, 2, 4)
            return {5: {"n_rollouts": 4}}
        for horizon in ("hand", "match"):
            job = dict(env_snap=None, kyoku_events=[], board={}, pov_seat=0, ranked=[],
                       rollout_model="miai", horizon=horizon, n_rollouts=4)
            with patch("puzzle_gen.analyze_puzzle_options", side_effect=simulate):
                parts = []
                result = self.bank._run_analysis(job, on_partial=lambda rows, *_: parts.append(rows))
                self.assertEqual(result["5"]["rollout_model"], "miai")
                self.assertEqual(parts[0]["5"], {"n_rollouts": 2, "rollout_model": "miai"})

    def test_reach_preserves_specific_discard(self):
        view = NS(seat=2, _declaring=True, _reach_tile="4p", _miai_draw=True)
        policy = ai.Policy("4p-red-east")
        self.assertTrue(policy.east)
        with patch.object(ai, "_matches", return_value=True):
            result = policy.evaluate_batch_indices([(view, 2, "konten", [])])
        self.assertEqual(result, [(ai.TILE_NAMES_37.index("4p"), None)])
        self.assertEqual(view._selected, dict(type="dahai", actor=2, pai="4p", tsumogiri=True))

    def test_choose_legal_red_meld_and_greedy_difficulty(self):
        illegal = dict(type="pon", pai="5p", consumed=["5p", "5p"])
        red = dict(illegal, consumed=["5p", "5pr"])
        legal = [NS(consume_tiles=[0, 1])]
        view = NS()
        with patch.object(ai, "riichienv_action_to_idx", return_value=41), \
                patch.object(ai, "tile136_to_mjai", side_effect=lambda x: red["consumed"][x]):
            self.assertEqual(ai.select(view, [(9, illegal), (8, red)], "konten", legal), (41, None))
        self.assertIs(view._selected, red)

    def test_prefixes_share_only_immutable_history_within_one_world(self):
        worlds = [[dict(states=[NS(events=[None]*10) for _ in range(4)])
                   for _ in range(2)] for _ in range(2)]
        def stream(view, east):
            view.s = NS(top=None, position=6, frames=[], cache=object(), projector=object())
            return view.s
        with patch.object(ai, "_stream", side_effect=stream), patch.object(ai, "_run", return_value=True):
            self.assertTrue(ai.Policy("4p-red-half").prime(worlds, None))
        a, b = (branch["states"][2].s for branch in worlds[0])
        self.assertIs(a.cache, b.cache)
        self.assertIsNot(a.projector, b.projector)
        self.assertIsNot(a.cache, worlds[0][0]["states"][1].s.cache)
        self.assertIsNot(a.cache, worlds[1][0]["states"][2].s.cache)
