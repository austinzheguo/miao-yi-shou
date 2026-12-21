"""Generated training exercises use distinct hands and meaningful legal choices."""
import random
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from puzzle_gen import PuzzleBank


def actions(*entries):
    return [
        {"idx": idx, "mjai": {"type": kind}, "q": -gap,
         "label": kind, "prob": 100 / len(entries)}
        for idx, (kind, gap) in enumerate(entries)
    ]


def sample(seed, candidates, rank=4, focus="call", turn=8):
    return {
        "turn": turn, "valid_cands": candidates, "focus": focus,
        "board": {"seat_ranks": [rank]}, "replay": {"seed": seed},
    }


class PracticeQuality(unittest.TestCase):
    def setUp(self):
        model = SimpleNamespace(tag="test", hw_profile={"prefetch_depth": 1, "batch_rounds": 1})
        with patch("puzzle_gen.MiaiModel.get", return_value=model):
            self.bank = PuzzleBank()

    def test_deposits_can_only_be_carried_after_a_draw(self):
        with patch("puzzle_gen.random", random.Random(20261213)):
            for stage in PuzzleBank.SCENARIO_KEYS:
                states = [PuzzleBank._sample_kyoku_init(stage) for _ in range(512)]
                self.assertTrue(any(s["kyotaku"] > 0 for s in states))
                for s in states:
                    self.assertEqual(sum(s["scores"]) + 1000 * s["kyotaku"], 100000)
                    if s["honba"] == 0:
                        self.assertEqual(s["kyotaku"], 0)
                    if s["round_wind"] == 0 and s["oya"] == 0 and s["honba"] == 0:
                        self.assertEqual(s["scores"], [25000] * 4)

    def test_scored_calls_include_costly_alternatives_and_close_warmups(self):
        for mode in (0, 4):
            for stage in ("call", "avoid_four", "all_last"):
                for gap in (.4, .8, 1.5):
                    pair = actions(("none", 0), ("pon", gap))
                    self.assertTrue(PuzzleBank._matches_window(pair, mode, stage))
                close = actions(("chi", 0), ("none", .25))
                self.assertFalse(PuzzleBank._matches_window(close, mode, stage))
                self.assertTrue(PuzzleBank._matches_window(close, 2, stage))

    def test_opposing_choices_are_compared_even_when_the_top_two_agree(self):
        for a, b in (("chi", "none"), ("reach", "dahai")):
            options = actions((a, 0), (a, .04), (b, 1.3))
            self.assertTrue(PuzzleBank._matches_window(options, 4, "avoid_four"))
            with (patch("puzzle_gen.extract_hidden_hands", return_value={}),
                  patch("puzzle_gen.compute_ron_tiles", return_value=[])):
                q, _ = self.bank._finalize_puzzle_obj(
                    stage="avoid_four", turn=8, shanten=1, waits=[], at_furiten=False,
                    board={"human_hand":[]}, all_cands=options, num_choices=2, env_snap=None,
                    kyoku_events=[], pov_seat=0, replay_info={},
                )
            self.assertEqual([o["mjai_type"] for o in q["ranked"]], [a, b])
            self.assertEqual(len(q["all_legal"]), 3)

    def test_win_contrast_uses_best_non_win_and_preserves_large_gap_decisions(self):
        near = actions(("hora", 0), ("pon", .04), ("none", 1.3))
        self.assertFalse(PuzzleBank._matches_window(near, 4, "avoid_four"))
        win = actions(("hora", 0), ("none", 50))
        pass_up = actions(("none", 0), ("hora", 98))
        for options in (win, pass_up):
            self.assertTrue(PuzzleBank._matches_window(options, 4, "avoid_four"))
        self.bank.pool["avoid_four"].extend([
            sample(1, win, focus="win"), sample(2, pass_up, focus="win", turn=6),
            sample(2, actions(("chi", 0), ("none", .5)), rank=3),
        ])
        selected = self.bank._pop_matching("avoid_four", 4, target_turn=8)
        self.assertEqual(selected["replay"]["seed"], 2)
        self.assertEqual(selected["focus"], "win")
        self.assertEqual(selected["valid_cands"][0]["mjai"]["type"], "none")
        self.assertIsNone(self.bank._pop_matching("avoid_four", 4))
        self.bank._recent_avoid.extend(["call"] * 8)
        self.assertEqual(self.bank._pop_matching("avoid_four", 4)["replay"]["seed"], 1)

    def test_reject_all_good_even_when_only_fallback_is_available(self):
        self.bank._rollout_batch_rounds = Mock(return_value=[])
        self.bank.pool["call"].append(sample(10, actions(("chi", 0), ("none", .3))))
        with self.assertRaisesRegex(RuntimeError, "鸣牌判断"):
            self.bank._build_one_puzzle("call", 4)

    def test_all_scenarios_consume_the_entire_seed(self):
        options = actions(("none", 0), ("pon", 1))
        for stage in ("call", "all", "avoid_four"):
            self.bank.pool[stage].extend([sample(1, options), sample(1, options, rank=3, turn=9),
                                          sample(2, options)])
        self.bank._take_snapshot("call", 0)
        for stage in ("call", "all", "avoid_four"):
            self.assertEqual([s["replay"]["seed"] for s in self.bank.pool[stage]], [2])

    def test_rare_topics_survive_capacity_and_pressure_uses_public_information(self):
        pair = actions(("reach", 0), ("dahai", .6))
        cuts = actions(("dahai", 0), ("dahai", .6))
        self.assertEqual(self.bank._avoid_focus(cuts, {"riichi_declared": [False,True,False,False]}),
                         "pressure")
        self.assertEqual(self.bank._avoid_focus(pair, {}), "riichi")
        self.bank._store_snapshot(["avoid_four"], sample(1, pair, focus="riichi"))
        for seed in range(2, self.bank.POOL_CAP + 7):
            self.bank._store_snapshot(["avoid_four"], sample(seed, cuts, focus="discard"))
        self.assertEqual(len(self.bank.pool["avoid_four"]), self.bank.POOL_CAP)
        self.bank._recent_avoid.append("discard")
        chosen = self.bank._pop_matching("avoid_four", 2)
        self.assertEqual(chosen["focus"], "riichi")


if __name__ == "__main__":
    unittest.main()
