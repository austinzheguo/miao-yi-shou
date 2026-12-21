"""The transfer deck must test the intended skill on unseen public positions."""
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import similar_drills as sim
from move_diagnosis import diagnoses
from puzzle_gen import PuzzleBank


def action(slot, kind, gap=0, pai="3p", **extra):
    return dict(idx=slot, q=-gap, prob=50, label=kind + pai, mjai=dict(type=kind, pai=pai), **extra)


def snap(seed, candidates=None, *, pressure=False, shanten=1):
    return dict(
        turn=8, shanten=shanten, waits=[], at_furiten=False,
        board=dict(human_hand=["4m", "3p", "6s", f"{seed % 9 + 1}m"],
                   riichi_declared=[False, pressure, False, False], melds=[[], [], [], []],
                   round_label="南4局", oya=1, seat_ranks=[3, 4, 1, 2]),
        valid_cands=candidates or [action(41, "pon"), action(45, "none", 1)],
        replay=dict(seed=seed, ruleset="mjsoul"), env_snap=None, kyoku_events=[], pov_seat=0,
    )


def question(row):
    choices = [
        dict(action_idx=c["idx"], mjai_type=c["mjai"]["type"], pai=c["mjai"]["pai"], q=c["q"],
             shanten=c.get("shanten", 1), genbutsu_vs=c.get("genbutsu_vs", []))
        for c in row["valid_cands"]
    ]
    pz = {**row, "all_legal": choices, "mode": "free"}
    pz["diagnoses"] = diagnoses(pz)
    return pz


class FreshDrills(unittest.TestCase):
    def setUp(self):
        model = SimpleNamespace(hw_profile={"prefetch_depth": 1, "batch_rounds": 1})
        with patch("puzzle_gen.MiaiModel.get", return_value=model):
            self.bank = PuzzleBank()
        self.pool = []
        self.bank._rollout_batch_rounds = Mock(side_effect=lambda **kw: [
            ([], s) for s in self.pool if kw["drill_filter"](s["valid_cands"])])
        self.bank._finalize_puzzle_obj = Mock(side_effect=lambda **kw: (
            question(dict(board=kw["board"], valid_cands=kw["all_cands"], turn=kw["turn"],
                          replay=kw["replay_info"], shanten=kw["shanten"])), {}))
        self.source = question(snap(0))
        self.d = self.source["diagnoses"]["45"]

    def test_identity_depends_only_on_own_tiles_and_own_melds(self):
        original = sim.fingerprint(self.source)
        other = copy.deepcopy(self.source)
        other["board"]["human_hand"].reverse()
        other["board"]["melds"][2].append(dict(type="pon", tiles=["3m"] * 3))
        other.update(puzzle_id="new", replay=dict(seed=5), hidden_hands={"1": ["E"]})
        other["board"].update(scores=[50000, 12000, 9000, 29000])
        self.assertEqual(original, sim.fingerprint(other))
        other["board"]["melds"][0].append(dict(type="pon", tiles=["5m", "5mr", "5m"]))
        self.assertNotEqual(original, sim.fingerprint(other))
        with self.assertRaises(ValueError):
            sim.fingerprint({"board": {"human_hand": []}})

    def test_same_seed_old_hands_and_different_rules_never_fill_a_deck(self):
        self.pool = [snap(0), snap(1), snap(2), snap(3), snap(4)]
        self.pool[2]["replay"]["ruleset"] = "tenhou"
        self.pool[3]["replay"]["seed"] = 4
        seen = {sim.fingerprint(self.pool[1])}
        rows = sim.generate(self.bank, self.source, self.d, exclude=seen)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["replay"], {"ruleset": "mjsoul", "seed": 4})
        self.assertEqual(len(seen), 1)
        self.assertEqual(rows[0]["analysis_status"], "idle")
        self.assertEqual(self.bank._rollout_batch_rounds.call_args.kwargs["target_stage"], "avoid_four")
        self.assertTrue(all(not c.kwargs["remember"] and c.kwargs["num_choices"] == 0
                            for c in self.bank._finalize_puzzle_obj.call_args_list))
        self.assertEqual((self.bank._pending_jobs, self.bank._job_metas), ([], {}))
        self.assertTrue(all(not entries for entries in self.bank.pool.values()))

    def test_mix_opposite_answers_without_leaking_them_in_the_title(self):
        self.pool = [snap(1), snap(2), snap(3, [action(45, "none"), action(41, "pon", .8)])]
        with patch.object(sim.random, "random", return_value=.5):
            pair = sim.generate(self.bank, self.source, self.d)
        self.assertEqual({sim._side(x, "call") for x in pair}, {False, True})
        for x in pair:
            self.assertEqual(x["stage_cn"], "同类新题")
            self.assertEqual(x["similar"]["level"], "close")
            self.assertIn("可碰", x["similar"]["matches"])

    def test_declaring_and_discarding_have_different_training_requirements(self):
        candidates = [action(102, "reach"), action(2, "dahai", .41), action(4, "dahai", 1, "5m")]
        self.assertTrue(sim._contrast(candidates, "riichi", "riichi_decision"))
        self.assertFalse(sim._contrast(candidates, "riichi", "riichi_discard"))
        candidates.append(action(104, "reach", 2, "5m"))
        self.assertTrue(sim._contrast(candidates, "riichi", "riichi_discard"))
        candidates[1]["q"] = -.3
        self.assertFalse(sim._contrast(candidates, "riichi", "riichi_decision"))
        self.assertFalse(sim._contrast(candidates, "discard", "discard_shanten"))

    def test_concrete_call_method_and_no_win_or_forced_pass_substitution(self):
        call = [action(45, "none"), action(41, "pon", .6)]
        self.assertFalse(sim._contrast(call, "call", "call_method"))
        self.assertTrue(sim._contrast(call + [action(41, "pon", 1.6)], "call", "call_method"))
        self.assertFalse(sim._contrast(call + [action(43, "hora", .6)], "call", "call_decision"))
        self.assertFalse(sim._contrast([call[0]], "call", "call_decision"))
        self.assertFalse(sim._contrast([call[0], action(41, "pon", .39)], "call", "call_decision"))

    def test_multiple_calls_do_not_tell_the_player_to_pass_or_call(self):
        passed = [action(45, "none"), action(38, "chi", .6), action(41, "pon", 1.2)]
        called = [action(38, "chi"), action(45, "none", .6), action(41, "pon", 1.2)]
        for code in ("call_method", "call_both"):
            self.assertTrue(sim._contrast(passed, "call", code))
            self.assertTrue(sim._contrast(called, "call", code))
            self.assertFalse(sim._contrast(passed[:2], "call", code))
            self.assertFalse(sim._contrast(called[:2], "call", code))
            self.assertFalse(sim._contrast(passed[:2] + [action(41, "pon", .7)], "call", code))

    def test_under_pressure_lesson_includes_genbutsu_with_no_hidden_condition(self):
        cuts = [action(2, "dahai", genbutsu_vs=[1]), action(4, "dahai", 1, "5m")]
        source = question(snap(0, cuts, pressure=True))
        self.pool = [snap(1, cuts), snap(2, cuts, pressure=True)]
        rows = sim.generate(self.bank, source, source["diagnoses"]["4"], count=1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["replay"]["seed"], 2)
        self.assertEqual(rows[0]["similar"]["code"], "pressure_safe")
        self.assertIn("面对立直", rows[0]["similar"]["matches"])

    def test_same_topic_fallback_is_explicit_and_shanten_distance_is_bounded(self):
        source = question(snap(0, [action(2, "dahai"), action(4, "dahai", .55, "5m", shanten=2)]))
        cuts = [action(2, "dahai"), action(4, "dahai", 1, "5m")]
        self.pool = [snap(1, cuts, shanten=3), snap(2, cuts, pressure=True), snap(3, cuts, shanten=2)]
        rows = sim.generate(self.bank, source, source["diagnoses"]["4"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["similar"]["level"], "topic")
        self.assertIn("未匹配", rows[0]["similar"]["note"])
        self.assertIn("1 向听 → 2 向听", rows[0]["similar"]["differences"])

    def test_wrong_threat_does_not_fill_a_genbutsu_drill(self):
        cuts = [action(2, "dahai", genbutsu_vs=[1]), action(4, "dahai", 1, "5m")]
        source = question(snap(0, cuts, pressure=True))
        no_safe = snap(1, [action(2, "dahai"), action(4, "dahai", 1, "5m")], pressure=True)
        open_only = snap(2, cuts)
        open_only["board"]["melds"][2] = [dict(type="chi"), dict(type="pon")]
        self.pool = [no_safe, open_only]
        self.assertEqual(sim.generate(self.bank, source, source["diagnoses"]["4"]), [])

    def test_no_forced_reversal_when_either_side_is_near_best_or_no_genbutsu(self):
        pairs = [
            ("call", [action(41, "pon"), action(45, "none", .39)]),
            ("riichi", [action(102, "reach"), action(2, "dahai", .3)]),
            ("pressure", [action(2, "dahai"), action(4, "dahai", 1, "5m")]),
        ]
        for topic, choices in pairs:
            self.assertIsNone(sim._side(question(snap(2, choices, pressure=True)), topic))

    def test_point_gap_and_public_dora_include_own_melds_and_red_five(self):
        row = snap(0)
        board = row["board"]
        board["scores"] = [19500, 17500, 32000, 31000]
        board["dora_tiles"] = ["5m"]
        board["melds"][0].append(dict(type="chi", tiles=["4m", "5mr", "6m"]))
        board["melds"][1].append(dict(type="pon", tiles=["5m"] * 3))
        board["ura_dora"] = ["3p"]
        a = sim._features(row)
        self.assertEqual((a["bonus"], a["point_gap"]), (2, 0))
        board["scores"] = [20500, 16500, 32000, 31000]
        self.assertEqual(sim._features(row)["point_gap"], 1)

    def test_near_best_source_has_no_false_mistake_feedback(self):
        self.pool = [snap(1), snap(2)]
        rows = sim.generate(self.bank, self.source, self.source["diagnoses"]["41"])
        self.assertEqual(len(rows), 2)
        self.assertIn("原题达到妙手", rows[0]["similar"]["note"])
        self.assertEqual(self.bank._rollout_batch_rounds.call_count, 1)

    def test_rejects_unsupported_or_stale_sources_and_honours_shutdown(self):
        for d in (dict(topic="win", code="win"), dict(self.d, code="call_method")):
            with self.assertRaises(ValueError):
                sim.generate(self.bank, self.source, d)
        for count in (True, 0, 6):
            with self.assertRaises(ValueError):
                sim.generate(self.bank, self.source, self.d, count)
        self.bank._stopping = True
        self.assertEqual(sim.generate(self.bank, self.source, self.d), [])
        self.bank._rollout_batch_rounds.assert_not_called()


if __name__ == "__main__":
    unittest.main()
