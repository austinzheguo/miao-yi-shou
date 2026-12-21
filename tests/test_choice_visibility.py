"""Preview size, decision contrast and rollouts must be independent concerns."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from puzzle_gen import PuzzleBank


def legal(types):
    return [
        dict(idx=i, label=f"{name} {i}", mjai={"type":name}, q=-i, prob=100 / len(types))
        for i, name in enumerate(types)
    ]


class ChoiceVisibilityTests(unittest.TestCase):
    def setUp(self):
        model = SimpleNamespace(tag="Miai C 2612", hw_profile={"prefetch_depth":1, "batch_rounds":1})
        with patch("puzzle_gen.MiaiModel.get", return_value=model):
            self.bank = PuzzleBank()

    def build(self, choices, actual=None):
        with (patch("puzzle_gen.extract_hidden_hands", return_value={}),
              patch("puzzle_gen.compute_ron_tiles", return_value=[])):
            puzzle, job = self.bank._finalize_puzzle_obj(
                stage="riichi", turn=8, shanten=0, waits=[], at_furiten=False,
                board={"human_hand":[]}, all_cands=choices, num_choices=4, env_snap=None,
                kyoku_events=[], pov_seat=0, replay_info={}, imported=actual is not None,
                must_include_idx=actual,
            )
        self.assertEqual(len(puzzle["options"]), min(4,len(choices)))
        self.assertEqual(puzzle["num_choices"], len(puzzle["options"]))
        self.assertEqual(puzzle["requested_num_choices"], 4)
        self.assertEqual(puzzle["ranked"], job["ranked"])
        self.assertEqual(len(puzzle["all_legal"]),len(choices))
        self.assertEqual([o["letter"] for o in puzzle["options"]],list("ABCD"[:len(choices)]))
        self.assertIn(puzzle["all_legal"][0]["action_idx"], [o["action_idx"] for o in puzzle["options"]])
        return puzzle

    def test_swapping_single_special_score_does_not_change_buttons_or_reveal_it(self):
        for kind in ("reach","ankan","kakan","hora"):
            options = legal(["dahai"]*6 + [kind])
            original = None
            for rank in range(7):
                with self.subTest(kind=kind, rank=rank):
                    options[-1]["q"] = 0.1 - rank
                    puzzle = self.build(options)
                    self.assertEqual(len(puzzle["ranked"]),4)
                    buttons = [o["action_idx"] for o in puzzle["options"]]
                    self.assertEqual(set(buttons), {0,1,2,6})
                    if original is None:
                        original = buttons
                    self.assertEqual(buttons, original)

    def test_two_best_candidates_per_route_even_when_one_dominates(self):
        for first, second in (("reach","dahai"), ("dahai","reach")):
            puzzle = self.build(legal([first]*5 + [second]*4))
            self.assertEqual([o["action_idx"] for o in puzzle["ranked"]], [0,1,5,6])

    def test_many_variants_keep_pass_and_a_real_choice_without_extra_buttons(self):
        puzzle = self.build(legal(["chi","chi","pon","daiminkan","none","hora"]))
        self.assertEqual({o["mjai_type"] for o in puzzle["options"]}, {"chi","daiminkan","none","hora"})
        self.build(legal(["pon","none"]))
        self.build(legal(["reach","dahai","ankan"]))

    def test_replay_retains_low_rank_actual_and_non_button_rollouts(self):
        puzzle = self.build(legal(["dahai"]*5+["reach","reach"]), actual=4)
        self.assertEqual({o["action_idx"] for o in puzzle["options"]}, {0,1,4,5})
        self.assertEqual([o["action_idx"] for o in puzzle["options"] if o["is_actual"]],[4])
        self.assertEqual(len(puzzle["ranked"]),7)


if __name__ == "__main__":
    unittest.main()
