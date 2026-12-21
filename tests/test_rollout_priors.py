"""Deterministic public evidence and search constraints for hand sampling."""
from copy import deepcopy
import random
import unittest
from unittest.mock import patch

from dojo_rules import make_env
from mahjong_engine import tile136_to_mjai
from rollout_hands import PublicRolloutSampler, _declaration_weight, _sample_hand, _waits


def opening():
    return {
        "type": "start_kyoku", "bakaze": "E", "kyoku": 1, "oya": 0,
        "scores": [25000] * 4, "honba": 0, "kyotaku": 0, "dora_marker": "F",
        "tehais": ["1m 2m 3m 4m 5mr 6m 1s 2s 3s 3p 5p S S".split(), None, None, None],
    }


def draw(seat):
    return {"type": "tsumo", "actor": seat, "pai": "?"}


def cut(seat, tile, tsumogiri=False):
    return {"type": "dahai", "actor": seat, "pai": tile, "tsumogiri": tsumogiri}


class PublicPriorsTests(unittest.TestCase):
    def test_wait_opportunities_include_closed_kans_and_rare_shapes(self):
        straight = [0, 4, 8, 12, 16, 20, 24, 28, 32]
        edge = straight + [36, 40, 108, 109]
        wide = straight + [40, 44, 108, 109]
        self.assertEqual(_waits(straight + [108]), [27])
        self.assertEqual(_waits(edge), [11])
        self.assertCountEqual(_waits(wide), [9, 12])
        visible = [0] * 34
        fresh = _declaration_weight(wide, _waits(wide), visible)
        self.assertGreater(fresh, _declaration_weight(edge, _waits(edge), visible))
        visible[9] = 4
        reduced = _declaration_weight(wide, _waits(wide), visible)
        self.assertLess(reduced, fresh)
        visible[12] = 4
        exhausted = _declaration_weight(wide, _waits(wide), visible)
        self.assertLess(exhausted, reduced)
        self.assertGreater(exhausted, 0)

    def test_declaration_counts_only_then_public_tiles_and_called_discard_once(self):
        events = [
            opening(), draw(1), cut(1, "5pr"),
            {"type": "pon", "actor": 2, "pai": "5pr", "consumed": ["5p", "5p"], "target": 1},
            cut(2, "9p"), draw(3), {"type": "reach", "actor": 3}, cut(3, "E"),
            {"type": "reach_accepted", "actor": 3},
            {"type": "tsumo", "actor": 0, "pai": "2s"}, cut(0, "N"),
            {"type": "dora", "dora_marker": "W"},
        ]
        # A declaration knows neither POV's last five nor the next dora.
        before = PublicRolloutSampler("4p-red-half", events, 0)
        counts = before.declaration_seen[3]
        self.assertEqual(sum(counts), 6)
        self.assertEqual([counts[i] for i in (13, 17, 27, 29, 30, 32)], [3, 1, 1, 0, 0, 1])
        self.assertNotIn(30, before.safe[3])
        after = PublicRolloutSampler("4p-red-half", events + [draw(1), cut(1, "W")], 0)
        self.assertIn(30, after.safe[3])
        self.assertEqual(after.declaration_seen[3], counts)
        self.assertGreater(after.progress[2], after.exchanges[2])
        self.assertEqual(after.silent_weight[2], 1.0)

    def test_non_declaration_only_counts_as_evidence_when_possible(self):
        events = [opening(), draw(1), cut(1, "9p")]
        sampler = PublicRolloutSampler("4p-red-half", events, 0)
        self.assertLess(sampler.silent_weight[1], 1)
        self.assertGreater(sampler.silent_weight[1], 0)
        self.assertEqual(sampler.silent_weight[2], 1)
        broke = deepcopy(events)
        broke[0]["scores"] = [49500, 500, 25000, 25000]
        self.assertEqual(PublicRolloutSampler("4p-red-half", broke, 0).silent_weight[1], 1)

    def test_safe_hand_cuts_reduce_progress_and_a_push_resets_the_signal(self):
        prefix = [
            opening(), draw(2), cut(2, "7m"), draw(2), cut(2, "8m"),
            draw(1), {"type": "reach", "actor": 1}, cut(1, "N"),
            {"type": "reach_accepted", "actor": 1}, draw(2),
        ]
        defense = PublicRolloutSampler("4p-red-half", prefix + [cut(2, "N")], 0)
        push = PublicRolloutSampler("4p-red-half", prefix + [cut(2, "C")], 0)
        self.assertEqual(defense.exchanges[2], push.exchanges[2])
        self.assertLess(defense.progress[2], push.progress[2])
        self.assertEqual(defense.silent_weight[2], 1.0)
        after = PublicRolloutSampler("4p-red-half", prefix + [cut(2, "N"), draw(2), cut(2, "C")], 0)
        self.assertEqual(after.progress[2], after.exchanges[2])

    def test_weight_rejection_only_falls_back_to_valid_proposals(self):
        hand = [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 108, 109]

        def sample(safe):
            return _sample_hand(hand, len(hand), 0, True, safe, random.Random(4),
                                seen=[0] * 34, silent_weight=1)

        with patch("rollout_hands._declaration_weight", return_value=0.0):
            self.assertCountEqual(sample(set()), hand)
            self.assertIsNone(sample({11}))

    def test_sampled_environment_uses_requested_ruleset(self):
        env = make_env("4p-red-half", 45, "mjsoul")
        env.reset()
        sampler = PublicRolloutSampler(env.game_mode, env.mjai_log[1:], 0, ruleset="mjsoul")
        with patch("rollout_hands.make_env", wraps=make_env) as create:
            world, _ = sampler.sample(random.Random(71))
        self.assertEqual(create.call_args.kwargs["ruleset"], "mjsoul")
        # Rebuilding the wall can assign another copy of the same face.
        self.assertEqual(list(map(tile136_to_mjai, world.hands[0])), list(map(tile136_to_mjai, env.hands[0])))


if __name__ == "__main__":
    unittest.main()
