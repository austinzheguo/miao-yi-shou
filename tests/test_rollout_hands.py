"""Offline rules-engine tests for public and hindsight rollout worlds."""
from copy import deepcopy
import random
import unittest
from unittest.mock import patch

import riichienv

from intent_analyzer import (
    _collect_paired_world, _empty_stats, _summarize_rollout_stats, analyze_puzzle_options,
)
from majsoul_bridge import _synthesize_wall_from_events
from mahjong_engine import tile136_to_mjai
from rollout_hands import PublicRolloutSampler, original_hand_world


A = riichienv.ActionType


def advance(env, observations, actor=None, kind=None):
    moves = {}
    for seat, obs in observations.items():
        target = kind if actor == seat else A.PASS
        moves[seat] = next(a for a in obs.legal_actions() if a.action_type == target
                           and (target != A.DISCARD or obs.drawn_tile is None
                                or a.tile == obs.drawn_tile))
    return env.step(moves)


def response():
    # Seat 2 can chi. Seat 3 has a cached red-five pon in the original.
    env = riichienv.RiichiEnv("4p-red-half", seed=23)
    obs = env.reset()
    for _ in range(65):
        obs = advance(env, obs) if env.current_claims else advance(env, obs, next(iter(obs)), A.DISCARD)
    return env


def see(hand):
    return sorted(map(tile136_to_mjai, hand))


class RolloutHandsTests(unittest.TestCase):
    def test_tsumogiri_does_not_improve_a_closed_hand(self):
        env = response()
        events = env.mjai_log[1:]
        sampler = PublicRolloutSampler(env.game_mode, events, 2)
        self.assertEqual(sampler.exchanges, [0, 0, 0, 0])
        changed = deepcopy(events)
        discard = next(e for e in changed if e["type"] == "dahai" and e["actor"] != 2)
        discard["tsumogiri"] = False
        after = PublicRolloutSampler(env.game_mode, changed, 2)
        self.assertEqual(after.exchanges[discard["actor"]], 1)
        self.assertEqual(sum(after.exchanges), 1)

    def test_only_paired_settlements_count_and_standard_error_uses_settled_n(self):
        totals = {i: _empty_stats() for i in (0, 1)}
        for delta, completed in [(1000, True), (-50000, False), (-1000, True)]:
            games = []
            for i in totals:
                totals[i]["attempted"] += 1
                result = _empty_stats()
                result["round_deltas"].append(delta)
                games.append({"opt_idx": i, "result": result, "done": i == 0 or completed})
            _collect_paired_world(totals, games)
        rows = _summarize_rollout_stats([{"action_idx": i} for i in totals], totals, {}, False)
        for row in rows.values():
            self.assertEqual((row["n_rollouts"], row["n_attempted"]), (2, 3))
            self.assertEqual((row["mean_delta"], row["mean_delta_se"]), (0, 1000))

    def test_same_seed_same_world_even_if_private_history_is_missing(self):
        env = response()
        events = env.mjai_log[1:]
        masked = deepcopy(events)
        for seat in (0, 1, 3):
            masked[0]["tehais"][seat] = None
        masked[0]["wall"] = "PRIVATE_WALL"
        for ev in masked:
            if ev["type"] == "tsumo" and ev["actor"] != 2:
                del ev["pai"]
        sampler = PublicRolloutSampler(env.game_mode, events, 2)
        redacted = PublicRolloutSampler(env.game_mode, masked, 2)
        a, ah = sampler.sample(random.Random(42))
        b, bh = redacted.sample(random.Random(42))
        self.assertEqual(a.wall, b.wall)
        self.assertEqual(a.hands, b.hands)
        self.assertEqual(ah, bh)
        self.assertNotIn("wall", ah[0])
        self.assertEqual(events, env.mjai_log[1:])
        self.assertEqual(ah[1:], events[1:])  # All past turns were tsumogiri.
        self.assertCountEqual(sum(a.hands + a.discards, []) + a.wall, range(136))

    def test_response_claims_rebuilt_for_sampled_hands(self):
        env = response()
        self.assertEqual(set(env.current_claims), {2, 3})
        self.assertIn(52, env.current_claims[3][0].consume_tiles)
        sampler = PublicRolloutSampler(env.game_mode, env.mjai_log[1:], 2)
        worlds = [sampler.sample(random.Random(i))[0] for i in range(8)]
        self.assertTrue(any(3 not in w.current_claims for w in worlds))
        self.assertGreater(len({tuple(w.hands[3]) for w in worlds}), 1)
        self.assertGreater(len({tuple(w.wall) for w in worlds}), 1)
        self.assertGreater(len({tuple(w._get_ura_markers()) for w in worlds}), 1)
        for world in worlds:
            self.assertEqual(see(world.hands[2]), see(env.hands[2]))
            self.assertEqual(see(world.dora_indicators), see(env.dora_indicators))
            self.assertIn(2, world.current_claims)
            for seat, claims in world.current_claims.items():
                for claim in claims:
                    self.assertTrue(set(claim.consume_tiles).issubset(world.hands[seat]))

    def test_original_hands_fixed_but_wall_shuffled(self):
        env = response()
        events = env.mjai_log[1:]
        world, history = original_hand_world(env, events, random.Random(4))
        self.assertEqual(history, events)
        self.assertEqual(world.hands, env.hands)
        self.assertNotEqual(world.wall, env.wall)
        self.assertCountEqual(world.wall, env.wall)
        for i, tile in enumerate(env.wall):
            if tile in env.dora_indicators:
                self.assertEqual(world.wall[i], tile)
        self.assertEqual(set(world.current_claims), {2, 3})

    def test_riichi_hand_discard_is_replayed_and_tenpai_preserved(self):
        env = riichienv.RiichiEnv("4p-red-half", seed=34)
        slots = env.reset(oya=0, wall=list(range(136)))[0].hand
        hand = [0, 1, 4, 5, 8, 9, 12, 13, 17, 18, 20, 21, 24, 25]
        ordered = dict(zip(slots, hand, strict=True))
        other = iter(sorted(set(range(136)) - set(hand)))
        wall = [ordered[i] if i in ordered else next(other) for i in range(136)]
        obs = env.reset(oya=0, wall=wall, round_wind=1, honba=2, kyotaku=1)
        obs = advance(env, obs, 0, A.RIICHI)
        obs = env.step({0: next(a for a in obs[0].legal_actions() if a.tile == 0)})
        if env.current_claims:
            advance(env, obs)
        sampler = PublicRolloutSampler(env.game_mode, env.mjai_log[1:], 1)
        for seed in range(5):
            world, history = sampler.sample(random.Random(seed))
            self.assertTrue(world.riichi_declared[0])
            self.assertEqual(world.scores(), env.scores())
            self.assertEqual(world.riichi_sticks, env.riichi_sticks)
            self.assertEqual(world.round_wind, env.round_wind)
            self.assertEqual(world.honba, env.honba)
            self.assertEqual(riichienv.calculate_shanten(world.hands[0]), 0)
            self.assertNotEqual(see(world.hands[0]), see(env.hands[0]))
            self.assertFalse(next(e for e in history if e["type"] == "dahai")["tsumogiri"])

    def test_concealed_kan_rinshan_and_dora(self):
        env = riichienv.RiichiEnv("4p-red-half", seed=0)
        obs = env.reset(oya=0, wall=list(range(136)))
        obs = advance(env, obs, 0, A.ANKAN)
        obs = advance(env, obs, 0, A.DISCARD)
        if env.current_claims:
            advance(env, obs)
        world, history = PublicRolloutSampler(env.game_mode, env.mjai_log[1:], 1).sample(random.Random(2))
        self.assertEqual(see(world.dora_indicators), see(env.dora_indicators))
        self.assertEqual(world.rinshan_draw_count, 1)
        self.assertEqual(len(world.hands[0]), 10)
        self.assertEqual(history[2:4], env.mjai_log[3:5])

    def test_red_pon_and_chankan_window(self):
        hands = [
            "5mr 5m 2m 2m 3m 3m 5s 5s 8s 8s E E S".split(),
            "9p 9p 1s 1s 2s 2s 3s 3s 6s 6s 7s 7s S".split(),
            "P P P 4m 3m 1p 2p 3p 5p 6p 7p W W".split(),
            "9m 9m F F C C 1m 1m 8p 8p 9s 9s N".split(),
        ]
        events = [{"tehais": hands, "type": "start_kyoku", "dora_marker": "C"}]
        events.extend({"type": "tsumo", "pai": tile} for tile in "S 5m 7m 8m 7m 5m".split())
        wall = _synthesize_wall_from_events({"oya": 0, "events": events})
        env = riichienv.RiichiEnv("4p-red-half", seed=0)
        obs = env.reset(oya=0, wall=wall)
        for seat, action in [(0, A.DISCARD), (1, A.DISCARD), (0, A.PON),
                             *((s, A.DISCARD) for s in range(4)), (0, A.KAKAN)]:
            if env.current_claims and action != A.PON:
                obs = advance(env, obs)
            obs = advance(env, obs, seat, action)
        sampler = PublicRolloutSampler(env.game_mode, env.mjai_log[1:], 2)
        self.assertEqual(sampler.exchanges[0], sum(e["type"] == "tsumo" and e["actor"] == 0
                                                   for e in env.mjai_log))
        world, history = sampler.sample(random.Random(2))
        self.assertEqual(world.current_claims[2][0].action_type, A.RON)
        self.assertEqual(history[-1]["type"], "kakan")
        self.assertEqual(history[-1]["consumed"], ["5mr", "5m", "5m"])
        self.assertEqual(len(world.hands[0]), 10)

    def test_no_fallback_when_public_history_cannot_be_sampled(self):
        env = response()
        with patch.object(PublicRolloutSampler, "_history", return_value=None):
            self.assertIsNone(PublicRolloutSampler(env.game_mode, env.mjai_log[1:], 2).sample(random.Random()))
        with self.assertRaises(ValueError):
            analyze_puzzle_options(env, env.mjai_log[1:], 2, {}, [], perspective="bad")
        with self.assertRaises(ValueError):
            PublicRolloutSampler(env.game_mode, [], 2)


if __name__ == "__main__":
    unittest.main()
