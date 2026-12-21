"""Synthetic replay checks using the real RiichiEnv backend and no network or model."""
import unittest
from unittest.mock import patch

from riichienv import ActionType

from board_utils import replay_env_to_steps
from majsoul_bridge import (
    _synthesize_wall_from_events,
    build_majsoul_replay_spec,
    paishan_to_wall_ids,
    tid_to_mjai,
)


def sample_round(tsumogiri=True):
    # The dealer already holds 6p, draws a second copy, and gives seat 2 a chi.
    hands = [
        "1m 5m 5m 6m 5p 6p 7p 1s 1s 9s E S C",
        "1m 2m 3m 6m 4p 6p 8p 2s 4s 7s S W P",
        "2m 3m 5mr 8m 9m 1p 3p 5p 7p 9p 1s 6s P",
        "6m 7m 8m 3p 6p 7p 7p 1s 3s 4s 6s 8s F",
    ]
    start = dict(type="start_kyoku", oya=1, kyoku=2, bakaze="S", honba=1,
                 kyotaku=2, scores=[24000, 26000, 22000, 26000], dora_marker="S",
                 tehais=[h.split() for h in hands])
    return dict(idx=1, oya=1, chang=1, ben=1, liqibang=2, scores_start=start["scores"],
                events=[start,
                        dict(type="tsumo", actor=1, pai="6p"),
                        dict(type="dahai", actor=1, pai="6p", tsumogiri=tsumogiri),
                        dict(type="chi", actor=2, target=1, pai="6p", consumed=["5p", "7p"]),
                        dict(type="dahai", actor=2, pai="P", tsumogiri=False)])


def restore(rd, stop, mode="original"):
    spec = build_majsoul_replay_spec({"rounds": [rd]}, 1, stop, 2, wall_mode=mode)
    env, obs, views, _ = replay_env_to_steps(
        spec["seed"], spec["game_mode"], spec["steps"], encode_seat=2,
        init_state=spec["init_state"])
    return spec["init_state"]["wall"], env, obs[2], views[2]


class ReplayCompatibilityTests(unittest.TestCase):
    def test_rebuilt_wall_is_never_labelled_as_a_recorded_wall(self):
        rd = sample_round()
        for mode in ("original", "random"):
            spec = build_majsoul_replay_spec({"rounds": [rd]}, 1, 3, 2, wall_mode=mode)
            self.assertEqual(spec["meta"]["wall_source"], "reconstructed")
            self.assertEqual(spec["meta"]["wall_mode"], mode)

    def test_discard_copy_preserves_visible_tsumogiri_and_reaction(self):
        for tsumogiri in (True, False):
            with self.subTest(tsumogiri=tsumogiri):
                rd = sample_round(tsumogiri)
                _, env, obs, view = restore(rd, 3)
                self.assertEqual(env.mjai_log[-1], rd["events"][2])
                self.assertEqual({a.action_type for a in obs.legal_actions()},
                                 {ActionType.Chi, ActionType.Pass})
                self.assertTrue(view.cached_mask[39])  # middle tile in the chi
                self.assertTrue(view.cached_mask[45])
                self.assertEqual(env.scores(), rd["scores_start"])
                self.assertEqual((env.oya, env.round_wind, env.honba, env.riichi_sticks),
                                 (1, 1, 1, 2))
                self.assertEqual([tid_to_mjai(t) for t in env.dora_indicators], ["S"])
                for seat, hand in enumerate(rd["events"][0]["tehais"]):
                    self.assertCountEqual([tid_to_mjai(t) for t in env.hands[seat]], hand)

    def test_post_call_and_shuffled_wall_keep_dealt_state(self):
        rd = sample_round()
        wall, env, _, _ = restore(rd, 4)
        with patch("majsoul_bridge.random.shuffle", side_effect=lambda tiles: tiles.reverse()):
            other, replay, _, _ = restore(rd, 4, "random")
        self.assertEqual(wall[:53], other[:53])
        self.assertEqual(wall[122:], other[122:])
        self.assertNotEqual(wall[53:122], other[53:122])
        self.assertEqual(env.hands, replay.hands)
        self.assertEqual(env.mjai_log[-1]["type"], "chi")
        self.assertEqual(env.mjai_log[-1], replay.mjai_log[-1])
        self.assertEqual(len(env.hands[2]), 11)

    def test_recorded_ura_preserved_without_revealing_it(self):
        rd = sample_round()
        rd["ura_markers"] = ["5pr", "9m"]
        rd["events"] += [dict(type="dora", dora_marker="W")]
        wall, env, _, _ = restore(rd, 3)
        self.assertEqual(sorted(wall), list(range(136)))
        self.assertEqual([tid_to_mjai(wall[n]) for n in (131, 130, 129, 128)],
                         ["S", "5pr", "W", "9m"])
        self.assertEqual([tid_to_mjai(t) for t in env.dora_indicators], ["S"])
        self.assertFalse(any("ura_markers" in ev for ev in env.mjai_log))
        rd["events"].append(dict(type="hora", ura_markers=rd.pop("ura_markers")))
        self.assertEqual(_synthesize_wall_from_events(rd), wall)

    def test_invalid_wall_tokens_rejected(self):
        for token in ("8z", "0z", "0x"):
            with self.assertRaises(ValueError):
                paishan_to_wall_ids(token + "1m" * 135)


if __name__ == "__main__":
    unittest.main()
