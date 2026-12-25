"""Per-hand rank snapshots and same-world fourth-place comparisons."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import riichienv

from board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from intent_analyzer import (
    _collect_paired_world, _empty_stats, _summarize_rollout_stats, analyze_puzzle_options,
)
from majsoul_bridge import _synthesize_wall_from_events
from mahjong_engine import TILE_NAMES_37


def south_four(draw, scores):
    # Two non-dealers wait on North. The dealer (POV, last in a tie)
    # waits on West. One stick is already on the table.
    hands = [
        "2m 3m 5pr 6p 7p 3s 4s 6s 8s E S W C".split(),
        "1m 1m 2m 2m 3m 3m 4m 4m 6m 6m 7m 7m N".split(),
        "1p 1p 2p 2p 3p 3p 4p 4p 6p 6p 7p 7p N".split(),
        "1s 1s 2s 2s 3s 3s 4s 4s 6s 6s 7s 7s W".split(),
    ]
    events = [{"type": "start_kyoku", "tehais": hands, "dora_marker": "C"},
              {"type": "tsumo", "pai": draw}]
    wall = _synthesize_wall_from_events({"oya": 3, "events": events})
    env = riichienv.RiichiEnv("4p-red-half", seed=123)
    env.reset(oya=3, wall=wall, round_wind=1, scores=scores, kyotaku=1)
    return env


def analyze(env, options, *, take_ron=False, perspective="original", n=1, on_partial=None, control=None):
    # Use real legal actions and settlements with deterministic non-Miai
    # continuation play. If ron is disabled all players simply draw/discard.
    def choose(state, _seat, _mode, legal):
        if take_ron and any(a.action_type == riichienv.ActionType.RON for a in legal):
            return 43, None
        if any(a.action_type == riichienv.ActionType.PASS for a in legal):
            return 45, None
        return TILE_NAMES_37.index(state.last_self_tsumo()), None

    model = SimpleNamespace(hw_profile={"rollout_chunk_cap": 10},
                            _encode_pool=SimpleNamespace(map=map),
                            evaluate_batch_indices=lambda items: [choose(*item) for item in items])
    events = env.mjai_log[1:]
    board = rotate_kyoku_state(reconstruct_kyoku_state(events), 3)
    model.prime=lambda *_:True
    with patch("miai_policy.Policy",return_value=model), patch("miai_policy.batch_budget",return_value=20), patch("intent_analyzer.MiaiModel.get", return_value=model), \
            patch("intent_analyzer.random.randint", return_value=3422):
        return analyze_puzzle_options(env, events, 3, board, options, n_rollouts=n,
                                      perspective=perspective, on_partial=on_partial, control=control)


class RankRolloutTests(unittest.TestCase):
    def test_draw_with_accepted_riichi_counts_stick_and_original_seat_order(self):
        # Three tenpai seats gain 1,000 each at the exhaustive draw.
        # After declaring, the dealer ties seat 2 at 21,500 and ranks fourth.
        env = south_four("P", [30000, 27000, 20500, 21500])
        rows = analyze(env, [{"action_idx": 31, "mjai_type": "dahai", "pai": "P"},
                             {"action_idx": 131, "mjai_type": "reach", "pai": "P"}], n=4)
        self.assertEqual([rows[k]["mean_delta"] for k in [31, 131]], [1000, 0])
        self.assertEqual(rows[31]["placement"], {"counts": [0, 0, 4, 0], "paired": {"131": [0, 4]}})
        self.assertEqual(rows[131]["placement"], {"counts": [0, 0, 0, 4], "paired": {"31": [4, 0]}})

    def test_first_pair_and_full_200_match_uninterrupted_batch(self):
        from rollout_control import Pilot, ROLLOUTS
        def run(callback):
            env = south_four("N", [31000, 25600, 15000, 27400])
            choices = [{"action_idx": 30, "mjai_type": "dahai", "pai": "N"},
                       {"action_idx": 130, "mjai_type": "reach", "pai": "N"}]
            return analyze(env, choices, n=ROLLOUTS, take_ron=True, on_partial=callback,
                           control=Pilot(fixed=True))
        seen = []
        live = run(lambda rows, k, limit: seen.append((k, limit, rows)))
        self.assertEqual([k for k, _, _ in seen[:2]], [1, 2])
        for k, limit, rows in seen:
            self.assertEqual(limit, 200)
            self.assertEqual([r["n_rollouts"] for r in rows.values()], [k, k])
        self.assertEqual(live, run(None))
        self.assertEqual([r["n_rollouts"] for r in live.values()], [200, 200])

    def test_double_ron_changes_rank_only_after_second_payment(self):
        # After paying one 8,000 ron the dealer would still beat seat 2.
        # Neither branch pays a declaration stick on the losing discard.
        env = south_four("N", [31000, 25600, 15000, 27400])
        rows = analyze(env, [{"action_idx": 30, "mjai_type": "dahai", "pai": "N"},
                             {"action_idx": 130, "mjai_type": "reach", "pai": "N"}], take_ron=True)
        for key, other in ((30, 130), (130, 30)):
            row = rows[key]
            self.assertEqual((row["mean_delta"], row["deal_ins"]), (-16000, 1))
            self.assertEqual(row["placement"], {"counts": [0, 0, 0, 1], "paired": {str(other): [0, 0]}})

    def test_public_draw_win_from_fourth_and_stable_partial(self):
        env = south_four("W", [31000, 25600, 23000, 19400])
        previews = []
        rows = analyze(env, [{"action_idx": 43, "mjai_type": "hora"}], n=12, perspective="public",
                       on_partial=lambda data, *_: previews.append(data[43]["placement"]))
        self.assertEqual(previews, [{"counts": [2, 0, 0, 0], "paired": {}}])
        self.assertEqual(rows[43]["placement"], {"counts": [12, 0, 0, 0], "paired": {}})
        self.assertEqual(rows[43]["mean_delta"], 49000)
        self.assertEqual(env.scores(), [31000, 25600, 23000, 19400])

    def test_unusable_sample_has_no_placement_observations(self):
        env = south_four("W", [31000, 25600, 23000, 19400])
        with patch("intent_analyzer.PublicRolloutSampler.sample", return_value=None):
            row = analyze(env, [{"action_idx": 43, "mjai_type": "hora"}], perspective="public")[43]
        self.assertEqual((row["n_attempted"], row["n_rollouts"]), (1, 0))
        self.assertEqual(row["placement"], {"counts": [0, 0, 0, 0], "paired": {}})

    def test_only_completed_matched_worlds_contribute_to_all_pairs(self):
        stats = {k: _empty_stats() for k in (2, 102, 42)}
        options = [{"action_idx": k} for k in stats]

        def add(ranks, keys=(2, 102, 42)):
            games = []
            for k, rank in zip(keys, ranks, strict=True):
                result = _empty_stats()
                result["round_deltas"].append(0)
                games.append({"opt_idx": k, "done": rank is not None, "end_rank": rank, "result": result})
            _collect_paired_world(stats, games)

        add([4, 4, 1])
        add([4, 1, 4])
        early = _summarize_rollout_stats(options, stats, {}, False)
        add([1, 4, 3])
        add([4, 1, 1])
        add([2, 3, 4])
        add([4, None, 1])
        add([4, 2, 1], keys=(2, 2, 42))
        add([4, 3], keys=(2, 42))
        rows = _summarize_rollout_stats(options, stats, {}, False)
        self.assertEqual(early[2]["placement"], {"counts": [0, 0, 0, 2],
                                                "paired": {"102": [1, 0], "42": [1, 0]}})
        self.assertEqual(rows[2]["placement"], {"counts": [1, 1, 0, 3],
                                               "paired": {"102": [2, 1], "42": [2, 1]}})
        self.assertEqual(rows[102]["placement"]["paired"], {"2": [1, 2], "42": [2, 2]})
        self.assertEqual(rows[42]["placement"]["paired"], {"2": [1, 2], "102": [2, 2]})
        for row in rows.values():
            self.assertEqual(sum(row["placement"]["counts"]), row["n_rollouts"])


if __name__ == "__main__":
    unittest.main()
