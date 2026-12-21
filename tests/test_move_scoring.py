"""Regression tests for the common live and replay scoring path."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from paipu_store import _compact_seats
from riichienv import Action, ActionType
from mahjong_engine import MiaiModel, match_idx_to_legal
from move_scoring import DecisionStats, grade_decision
from server import GameSession


def candidate(idx, value, label="tile"):
    return {"idx": idx, "value": value, "label": label}


def decision(loss):
    results = {"candidates": [candidate(0, 0), candidate(1, -loss)]}
    return grade_decision(results, 1, 1, "dahai")


class ScoringTest(unittest.TestCase):
    def test_exact_near_and_both_boundaries(self):
        self.assertTrue(decision(0)["is_match"])
        self.assertFalse(decision(0.00000001)["is_match"])
        self.assertTrue(decision(0.00199999)["is_best"])
        self.assertFalse(decision(0.002)["is_best"])
        self.assertFalse(decision(0.00499999)["is_bad"])
        self.assertTrue(decision(0.005)["is_bad"])

    def test_raw_mean_and_unrounded_rates(self):
        stats = DecisionStats()
        self.assertIsNone(stats.score)
        self.assertIsNone(stats.report()["match_rate"])
        self.assertIsNone(stats.report()["mean_loss"])
        for loss in (0, .001, .002, .017):
            stats.add(decision(loss))
        self.assertEqual(stats.score, 50.0)
        self.assertEqual(stats.report(), {
            "decisions": 4, "mean_loss": .005, "match_rate": 25.0,
            "good_rate": 50.0, "mistake_rate": 25.0,
        })
        stats.add(decision(.05))
        self.assertAlmostEqual(stats.report()["mean_loss"], .014)
        self.assertEqual(stats.score, 26.3)

    def test_forced_missing_and_wrong_red_discard_have_no_score(self):
        results = {"candidates": [candidate(4, 0)]}
        self.assertIsNone(grade_decision(results, 4, 1, "dahai"))
        results["candidates"].append(candidate(5, -0.2))
        self.assertIsNone(grade_decision(results, 34, 1, "dahai"))
        self.assertIsNone(grade_decision(results, 45, 1, "call"))

    def test_live_riichi_is_one_decision_including_forced_followup(self):
        game = GameSession.__new__(GameSession)
        game.human_seat = 0
        game._round_eval = game._make_empty_round_eval()
        game._recent_grades = []
        game._match_eval = [{"play": DecisionStats()}]
        game.states = [SimpleNamespace(at_turn=3)]
        result = {"candidates": [candidate(128, 0, "立直·切南"), candidate(27, -.001),
                                 candidate(127, -.005, "立直·切东")]}
        game._record_eval(0, result, 37)
        stats = game._match_eval[0]["play"]
        self.assertEqual(stats.decisions, 0)
        game._record_eval(0, None, 27)
        self.assertEqual((stats.decisions, stats.bad, stats.score), (1, 1, 50))
        self.assertEqual(game._round_eval["human_worst"]["you"], "立直·切东")
        game._record_eval(0, result, 27)
        game._record_eval(0, result, 34)
        self.assertEqual((stats.decisions, stats.matched, stats.good), (2, 0, 1))
        self.assertEqual(game._recent_grades, ["bad", "ok"])

    def test_red_calls_and_kans_are_independent_choices(self):
        model = MiaiModel.__new__(MiaiModel)
        rank=self.enterContext(__import__("unittest.mock").mock.patch("miai_policy.Policy.rank"))
        state = SimpleNamespace(seat=0,_reach_tile=None, _declaring=False, request=lambda: {})
        for idx, first, second in [
            (41, dict(type="pon", pai="5s", consumed=["5s", "5sr"]),
             dict(type="pon", pai="5s", consumed=["5s", "5s"])),
            (39, dict(type="chi", pai="4m", consumed=["3m", "5mr"]),
             dict(type="chi", pai="4m", consumed=["5m", "3m"])),
            (42, dict(type="ankan", consumed=["E"]*4),
             dict(type="ankan", consumed=["C"]*4)),
        ]:
            rank.return_value = [[(0.,first),(-7.,second)]]
            res = model.evaluate_state(state, 0)
            self.assertEqual(len(res["candidates"]), 2)
            self.assertIsNone(grade_decision(res, idx, 1, "call"))
            self.assertTrue(grade_decision(res, idx, 1, "call", first)["is_match"])
            actual = grade_decision(res, idx, 1, "call", second)
            self.assertTrue(actual["is_bad"])
            self.assertNotEqual(actual["actual_label"], actual["best_label"])

    def test_bot_preserves_tsumogiri_when_tiles_are_identical(self):
        legal = [Action(ActionType.DISCARD, tile=i) for i in (0, 1)]
        obs = SimpleNamespace(drawn_tile=1)
        for tsumogiri in (True, False):
            state = SimpleNamespace(_selected=dict(type="dahai", pai="1m", tsumogiri=tsumogiri))
            action = match_idx_to_legal(legal, 0, obs=obs, state=state)
            self.assertEqual(action.tile, int(tsumogiri))

    def test_archive_keeps_one_decimal_and_missing_scores(self):
        stats = DecisionStats()
        blank = {"seat": 0, "overall_play": stats.score, **stats.report()}
        stats.add(decision(.002))
        one = {"seat": 1, "overall_play": stats.score, "overall_luck": 65, **stats.report()}
        a, b = _compact_seats([blank, one])
        self.assertIsNone(a["overall_play"])
        self.assertIsNone(a["overall_luck"])
        self.assertEqual(b["overall_luck"], 65)
        self.assertEqual(b["overall_play"], 71.4)
        self.assertEqual(b["mean_loss"], .002)
        self.assertEqual(b["match_rate"], 0.0)


if __name__ == "__main__":
    unittest.main()
