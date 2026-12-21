"""South 4 third/fourth place drills, without loading model weights."""
import random
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from puzzle_gen import PuzzleBank


def classify(scores, seat, *, wind=1, hand=3, deposits=()):
    events = [{"type": "start_kyoku", "scores": scores, "kyoku": hand + 1,
               "bakaze": "S" if wind == 1 else "E", "oya": hand}]
    events.extend({"type": "reach_accepted", "actor": p} for p in deposits)
    board = rotate_kyoku_state(reconstruct_kyoku_state(events), seat)
    env = SimpleNamespace(round_wind=wind, kyoku_idx=hand, riichi_declared=[False] * 4)
    return PuzzleBank._classify_scenarios(env, seat, [{"mjai": {"type": "dahai"}}], board)


class AvoidFourTests(unittest.TestCase):
    def test_starting_scores_and_winds(self):
        with patch("puzzle_gen.random", random.Random(21)):
            draws = [PuzzleBank._sample_kyoku_init("avoid_four") for _ in range(512)]
        for state in draws:
            self.assertEqual((state["round_wind"], state["oya"]), (1, 3))
            scores = state["scores"]
            self.assertEqual(sum(scores) + 1000 * state["kyotaku"], 100000)
            self.assertTrue(all(p > 0 and p % 100 == 0 for p in scores))
            fourth, third = sorted(scores)[:2]
            self.assertLessEqual(third - fourth, 8000)
        self.assertEqual({s["honba"] for s in draws}, {0, 1, 2})
        self.assertEqual({s["kyotaku"] for s in draws}, {0, 1, 2})
        self.assertEqual({s["scores"].index(min(s["scores"])) for s in draws}, set(range(4)))

    def test_visible_rank_and_gap_are_required(self):
        scores = [10000, 38000, 18000, 34000]
        for seat in range(4):
            primary, tags = classify(scores, seat)
            self.assertEqual(primary, "all_last")
            self.assertIn("all_last", tags)
            self.assertEqual("avoid_four" in tags, seat in (0, 2))
        self.assertNotIn("avoid_four", classify([9900, 38100, 18000, 34000], 0)[1])
        self.assertNotIn("avoid_four", classify(scores, 0, wind=0)[1])
        self.assertNotIn("avoid_four", classify(scores, 0, hand=2)[1])

    def test_tie_order_and_riichi_deposits_at_the_decision(self):
        # Starting order breaks a three-way tie before rotating to the acting seat.
        tied = [40000, 20000, 20000, 20000]
        self.assertNotIn("avoid_four", classify(tied, 1)[1])
        for seat in (2, 3):
            self.assertIn("avoid_four", classify(tied, seat)[1])
        self.assertIn("avoid_four", classify(tied, 1, deposits=[1])[1])
        self.assertNotIn("avoid_four", classify([10000, 38000, 18000, 34000], 2, deposits=[0])[1])

    def test_choose_both_roles_without_reusing_hidden_hands(self):
        fake = SimpleNamespace(hw_profile={"prefetch_depth": 1, "batch_rounds": 1})
        with patch("puzzle_gen.MiaiModel.get", return_value=fake):
            bank = PuzzleBank()
        bank._rollout_batch_rounds = Mock(side_effect=AssertionError("pool is sufficient"))
        bank._sample_target_turn = Mock(return_value=8)
        bank._finalize_puzzle_obj = Mock(side_effect=lambda **kw: kw)
        for seed, rank, turn in [(1, 3, 8), (1, 4, 9), (2, 3, 9), (3, 4, 10)]:
            snap = {"turn": turn, "stage": "all_last", "replay": {"seed": seed},
                    "board": {"seat_ranks": [rank]}, "shanten": 1, "waits": [],
                    "pov_seat": 0, "at_furiten": False, "kyoku_events": [], "env_snap": None,
                    "valid_cands": [{"q": q, "prob": p} for q, p in
                                    [(2, 60), (1.5, 30), (1, 7), (0, 3)]]}
            for tag in ("all", "all_last", "avoid_four"):
                bank.pool[tag].append(snap)
        for mode, expected_seed in [(2, 1), (4, 3), (0, 2)]:
            puzzle = bank._build_one_puzzle("avoid_four", mode)
            self.assertEqual(puzzle["stage"], "avoid_four")
            self.assertEqual(puzzle["num_choices"], mode)
            self.assertEqual(puzzle["replay_info"]["seed"], expected_seed)
        self.assertFalse(bank.pool["avoid_four"])
        self.assertFalse(bank.pool["all_last"])
        self.assertFalse(bank.pool["all"])


if __name__ == "__main__":
    unittest.main()
