"""The same snapshot can qualify for more than one practice scenario."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from puzzle_gen import PuzzleBank


def snapshot(turn=9, gap=.6):
    return {
        "stage": "defense", "turn": turn, "tags": ["all", "defense", "all_last"],
        "valid_cands": [{"q": q, "prob": p} for q, p in
                        [(3, 58), (3 - gap, 32), (1.8, 6), (1.2, 4)]],
        "shanten": 2, "waits": [], "at_furiten": False, "board": {},
        "env_snap": None, "kyoku_events": [], "pov_seat": 0, "replay": {},
    }


class PuzzlePoolTests(unittest.TestCase):
    def setUp(self):
        model = SimpleNamespace(hw_profile={"prefetch_depth": 1, "batch_rounds": 1})
        with patch("puzzle_gen.MiaiModel.get", return_value=model):
            self.bank = PuzzleBank()
        self.bank._sample_target_turn = Mock(return_value=9)
        self.bank._finalize_puzzle_obj = Mock(return_value=({}, {}))

    def test_serving_one_tag_consumes_snapshot_in_every_tag(self):
        item = snapshot()
        self.bank._rollout_batch_rounds = Mock(return_value=[(item["tags"], item)])
        self.bank._build_one_puzzle("defense", 4)
        self.bank._rollout_batch_rounds.assert_called_once()
        self.assertIs(self.bank._finalize_puzzle_obj.call_args.kwargs["all_cands"], item["valid_cands"])
        for tag in item["tags"]:
            self.assertIsNone(self.bank._pop_matching(tag, 2))

    def test_fallback_also_consumes_shared_snapshot(self):
        # Too close for the normal score window. Only the fallback can serve it.
        item = snapshot(gap=.03)
        for tag in item["tags"]:
            self.bank.pool[tag].append(item)
        self.bank._rollout_batch_rounds = Mock(return_value=[])
        self.bank._build_one_puzzle("all", 4)
        self.bank._finalize_puzzle_obj.assert_called_once()
        for tag in item["tags"]:
            self.assertEqual(self.bank.pool[tag], [])

    def test_keep_nearest_turn_and_remove_only_the_selected_object(self):
        near, far, separate = snapshot(), snapshot(turn=12), snapshot()
        self.bank.pool["all"].extend([separate, near, far])
        self.bank.pool["defense"].extend([far, near])
        self.assertIsNone(self.bank._pop_matching("defense", 4, target_turn=5, max_turn_diff=2))
        self.assertIs(self.bank._pop_matching("defense", 0, target_turn=9), near)
        self.assertEqual(len(self.bank.pool["all"]), 2)
        self.assertIs(self.bank.pool["all"][0], separate)
        self.assertIs(self.bank._pop_matching("all", 2, target_turn=12), far)
        self.assertIsNone(self.bank._pop_matching("defense", 4))


if __name__ == "__main__":
    unittest.main()
