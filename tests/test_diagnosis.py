"""Concrete, public-information feedback must agree with Miai's existing grade."""
import json
import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from move_diagnosis import LABELS, diagnose, diagnoses
from puzzle_gen import PuzzleBank


def action(key, kind, gap, **extra):
    return dict(action_idx=key, mjai_type=kind, q=-gap, **extra)


def puzzle(*items, board=None):
    return dict(board=board or {}, ranked=items[:2], all_legal=list(items))


class DiagnosisTests(unittest.TestCase):
    def test_family_best_outside_choices_is_used_once_without_mutation(self):
        # Two visible options are both riichi. The legal non-riichi group
        # still has its own optimum, and it isn't the submitted tile.
        p = puzzle(action(100, "reach", 0), action(104, "reach", .01),
                   action(102, "reach", .08), action(105, "reach", .12),
                   action(7, "dahai", 2.8), action(1, "dahai", .15))
        before = json.dumps(p)
        row = diagnose(p, 7)
        self.assertEqual((row["topic"], row["code"], row["grade"]), ("riichi", "riichi_discard", "bad"))
        self.assertEqual(row["branch_best"], 1)
        self.assertAlmostEqual(row["branch_gap"], .15)
        self.assertAlmostEqual(row["choice_gap"], 2.65)
        self.assertEqual(row["gap"], 2.8)
        self.assertEqual(json.dumps(p), before)
        self.assertEqual(diagnoses(p), diagnoses(puzzle(*reversed(p["all_legal"]))))

    def test_decision_and_discard_training_differ(self):
        p = puzzle(action(3, "dahai", 0), action(103, "reach", 1.2),
                   action(104, "reach", 1.21), action(108, "reach", 1.65),
                   action(8, "dahai", 1.4))
        for idx, code in ((103, "riichi_decision"), (104, "riichi_decision"),
                          (108, "riichi_both"), (8, "riichi_discard")):
            d = diagnose(p, idx)
            self.assertEqual(d["code"], code)
            self.assertAlmostEqual(d["gap"], d["branch_gap"] + d["choice_gap"])
        small = puzzle(action(3, "dahai", 0), action(103, "reach", .3), action(108, "reach", .5))
        self.assertEqual(diagnose(small, 108)["code"], "riichi_both")

    def test_red_pon_variants_and_pass(self):
        p = puzzle(action(45, "none", 0), action(41, "pon", .49, action_slot=41),
                   action(200, "pon", 1.6, action_slot=41))
        self.assertEqual(diagnose(p, 41)["code"], "call_decision")
        red = diagnose(p, 200)
        self.assertEqual((red["code"], red["branch_best"]), ("call_both", 41))
        self.assertAlmostEqual(red["choice_gap"], 1.11)
        p["all_legal"][1]["q"] = 1
        self.assertEqual(diagnose(p, 200)["code"], "call_method")
        self.assertEqual(diagnose(p, 45)["choice_gap"], 0)
        self.assertEqual(diagnose(p, 45)["code"], "call_decision")
        self.assertEqual(diagnose(puzzle(action(42, "daiminkan", 0), action(45, "none", 1)), 45)["topic"], "call")

    def test_declining_win_correctly_does_not_label_a_poor_call_as_a_missed_win(self):
        p = puzzle(action(45, "none", 0), action(43, "hora", .001), action(41, "pon", 1.2))
        d = diagnose(p, 41)
        self.assertEqual((d["topic"], d["code"]), ("win", "call_decision"))
        self.assertEqual(diagnose(p, 43)["grade"], "ok")
        for kind, code in (("hora", "win"), ("ankan", "kan"), ("kakan", "kan"), ("ryukyoku", "special")):
            p = puzzle(action(0, "dahai", 0), action(1, kind, 3))
            d = diagnose(p, 1)
            self.assertEqual((d["topic"], d["code"]), (code, code))
            self.assertNotIn("branch_gap", d)

    def test_precise_thresholds_keep_small_differences_out_of_errors(self):
        p = puzzle(*[action(i, "dahai", g) for i, g in enumerate(
            (0, 0, math.nextafter(.4, 0), .4, math.nextafter(1., 0), 1.))])
        rows = list(diagnoses(p).values())
        self.assertEqual([d["grade"] for d in rows], ["ok", "ok", "ok", "mid", "mid", "bad"])
        self.assertEqual([d["code"] for d in rows[:3]], ["near"] * 3)
        self.assertEqual(rows[3]["label"], LABELS["discard_shape"])
        self.assertEqual(json.loads(json.dumps(rows, allow_nan=False)), rows)

    def test_pressure_uses_relative_public_seats_and_each_open_hand_separately(self):
        board = {"riichi_declared": [False, False, False, True],
                 "melds": [[], [{"type": "chi"}, {"type": "ankan"}], [{"type": "pon"}], []]}
        p = puzzle(action(0, "dahai", 0, genbutsu_vs=[3], shanten=1),
                   action(1, "dahai", 2, genbutsu_vs=[2], shanten=1), board=board)
        d = diagnose(p, 1)
        self.assertEqual((d["topic"], d["code"]), ("pressure", "pressure_safe"))
        self.assertIn("首选是上家的现物", d["fact"])
        self.assertNotIn("对家", d["fact"])
        p.update(hidden_hands=["anything"], ron_tiles={"1m": 99}, analysis={"wins": 1000})
        self.assertEqual(diagnose(p, 1), d)
        p["all_legal"][0]["genbutsu_vs"] = []
        self.assertEqual(diagnose(p, 1)["code"], "pressure_push")
        p["all_legal"][1]["shanten"] = 0
        self.assertEqual(diagnose(p, 1)["code"], "pressure_tenpai")
        board["melds"][1].append({"type": "kakan"})
        self.assertEqual(diagnose(p, 1)["code"], "pressure_multi")
        board["riichi_declared"][3] = False
        self.assertEqual(diagnose(p, 1)["code"], "pressure_open")

    def test_shape_diagnoses_avoid_guessing_from_win_rates(self):
        for left, right, code in (
            (dict(shanten=0, ukeire=9), dict(shanten=0, ukeire=3, discard_furiten=True), "discard_wait"),
            (dict(shanten=0), dict(shanten=1), "discard_shanten"),
            (dict(shanten=1, ukeire=11), dict(shanten=1, ukeire=9), "discard_ukeire"),
            (dict(pai="5m"), dict(pai="5mr"), "discard_red"),
            ({}, {}, "discard_shape"),
        ):
            p = puzzle(action(0, "dahai", 0, **left), action(1, "dahai", 1.5, **right))
            d = diagnose(p, 1)
            self.assertEqual((d["topic"], d["code"]), ("discard", code))
            if code == "discard_wait":
                self.assertIn("舍牌振听", d["fact"])

    def test_no_top_k_fallback_or_guessing_missing_actions(self):
        p = puzzle(action(0, "dahai", 0), action(1, "dahai", 1.5))
        for k in (False, True, "1", 5, None):
            self.assertIsNone(diagnose(p, k))
        for invalid in (None, {}, dict(ranked=p["all_legal"]), dict(p, comparison_partial=True),
                        dict(p, _legacyScores=True), puzzle(*p["all_legal"][:1]),
                        puzzle(*p["all_legal"], None), puzzle(*p["all_legal"], action(1, "reach", 4)),
                        puzzle(*p["all_legal"], action(2, "dahai", math.nan))):
            self.assertEqual(diagnoses(invalid), {})

    def test_puzzle_bank_retains_safe_source_only_for_published_questions(self):
        model = SimpleNamespace(tag="test", hw_profile={"prefetch_depth": 1, "batch_rounds": 1})
        with patch("puzzle_gen.MiaiModel.get", return_value=model):
            bank = PuzzleBank()
        cands = [dict(idx=45, label="跳过", q=0, prob=90, mjai=dict(type="none")),
                 dict(idx=41, label="碰北", q=-2, prob=10, mjai=dict(type="pon", pai="N"))]
        for remember in (False, True):
            with (patch("puzzle_gen.extract_hidden_hands", return_value={}),
                  patch("puzzle_gen.compute_ron_tiles", return_value=[])):
                p, meta = bank._finalize_puzzle_obj(
                    stage="call", turn=8, shanten=1, waits=[], at_furiten=False,
                    board={"human_hand":[]}, all_cands=cands, num_choices=0, env_snap=None,
                    kyoku_events=[], pov_seat=0, replay_info={}, remember=remember)
            self.assertEqual(p["diagnoses"]["41"]["code"], "call_decision")
            self.assertEqual(p["puzzle_id"] in bank._job_metas, remember)
            if remember:
                self.assertEqual(meta["coach_source"], p)
                p["study_token"] = "after-finalize"
                self.assertNotIn("study_token", meta["coach_source"])


if __name__ == "__main__":
    unittest.main()
