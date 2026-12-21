"""Regression tests for the boundary between one hand and an entire match."""
import random
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import riichienv

from board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from dojo_rules import make_env
from intent_analyzer import (_extract_win_yaku_and_bare_pts, _riichi_bonus_flags,
                             analyze_puzzle_options)
from majsoul_bridge import _synthesize_wall_from_events
from match_rollout import MatchStats
from mahjong_engine import TILE_NAMES_37
from puzzle_gen import PuzzleBank


def south_four(draw="W", ruleset="mjsoul"):
    hands = [
        "1m 1m 2m 2m 3m 3m 4m 4m 6m 6m 7m 7m N".split(),
        "1p 1p 2p 2p 3p 3p 4p 4p 6p 6p 7p 7p N".split(),
        "1s 1s 2s 2s 3s 3s 4s 4s 6s 6s 7s 7s N".split(),
        "2m 3m 4m 2s 3s 4s 2p 3p 4p P P P W".split(),
    ]
    events = [{"type": "start_kyoku", "tehais": hands, "dora_marker": "C"},
              {"type": "tsumo", "pai": draw}]
    wall = _synthesize_wall_from_events({"oya": 3, "events": events})
    env = make_env("4p-red-half", 999, ruleset)
    env.reset(oya=3, wall=wall, round_wind=1, scores=[31000, 25600, 15000, 27400], kyotaku=1)
    return env


def analyze(env, options, *, ron=False, **kw):
    def choose(state, _seat, _mode, legal):
        if ron and any(a.action_type == riichienv.ActionType.RON for a in legal):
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
        return analyze_puzzle_options(env, events, 3, board, options, perspective="original", **kw)


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.opts = [{"action_idx": 43, "mjai_type": "hora"},
                     {"action_idx": 29, "mjai_type": "dahai", "pai": "W"}]

    def test_three_winners_depend_on_rule(self):
        for ruleset, delta in [("mjsoul", -24000), ("tenhou", 0)]:
            row = analyze(south_four("N", ruleset), [{"action_idx": 30, "mjai_type": "dahai", "pai": "N"}],
                          ron=True, n_rollouts=1, ruleset=ruleset)[30]
            self.assertEqual(row["mean_delta"], delta)
            self.assertEqual(row["placement"]["counts"][3], int(delta < 0))

    def test_only_continue_the_branch_in_which_the_dealer_repeats(self):
        env = south_four()
        initial = list(env.scores())
        out = []
        rows = analyze(env, self.opts, n_rollouts=6, horizon="match", ruleset="mjsoul",
                       on_partial=lambda data, *_: out.append(data))
        self.assertEqual(rows[43]["counts"], [6, 0, 0, 0])
        self.assertEqual([rows[k]["continued"] for k in (43, 29)], [0, 6])
        self.assertEqual(rows[29]["n_rollouts"], 6)
        self.assertEqual(rows[43]["pairs"], [[b, a, n, -d, s] for a,b,n,d,s in rows[29]["pairs"]])
        self.assertEqual(out[0][43]["counts"], [2, 0, 0, 0])
        self.assertEqual(env.scores(), initial)
        self.assertEqual(rows, analyze(env, self.opts, n_rollouts=6, horizon="match", ruleset="mjsoul"))
        self.assertIsNone(analyze(env, self.opts, n_rollouts=2, horizon="match", ruleset="mjsoul",
                                  cancel_check=lambda: True))

    def test_exact_valid_pairs_with_rejected_first_world_both_horizons(self):
        from rollout_control import Pilot
        from intent_analyzer import original_hand_world
        for horizon in ("hand", "match"):
            rngs=[]
            progress=[]
            def sample(*args):
                rngs.append(args[-1].getstate())
                if len(rngs) in (1, 3):
                    return None
                return original_hand_world(*args)
            with patch("intent_analyzer.original_hand_world",side_effect=sample):
                rows=analyze(south_four(), self.opts, n_rollouts=12, horizon=horizon, ruleset="mjsoul",
                             control=Pilot(fixed=True), on_partial=lambda rows,n,_:progress.append(n))
            self.assertEqual(progress,[1,10])
            self.assertEqual(len(set(rngs)),14)
            for r in rows.values():
                self.assertEqual((r["n_rollouts"],r["n_attempted"]),(12,14))
                self.assertEqual(r["smart"]["reason"],"complete")

    def test_exclude_unfinished_pair_and_round_adjustment_per_match(self):
        stats = MatchStats(self.opts, 3, "original", "mjsoul")
        def game(key, scores, done=True):
            env = SimpleNamespace(done=lambda: True, scores=lambda: scores)
            return dict(opt_idx=key, done=done, env=env)
        pair = [game(43, [25000]*4), game(29, [32000, 28000, 22200, 17800])]
        pair2 = [game(43, [25200, 25000, 24000, 25800]), game(29, [34000, 34000, 32100, -100])]
        self.assertTrue(stats.advance([pair, pair2, [], [pair[0], dict(pair[1], done=False)]],
                                      None, random.Random(7)))
        a, b = (stats.report()[k] for k in (43, 29))
        self.assertEqual((a["n_attempted"], a["n_rollouts"]), (4, 2))
        self.assertEqual((a["adjustment_total"], b["adjustment_total"]), (1, -32))
        self.assertEqual(a["pairs"], [[3, 3, 1, 7, 49], [0, 3, 1, 26, 676]])
        with self.assertRaises(ValueError):
            MatchStats(self.opts[:1]*2, 0, "public", "mjsoul")
        with self.assertRaises(ValueError):
            make_env("4p-red-half", 1, "unrecognized")

    def test_pending_declaration_score_and_rotation(self):
        ev = [dict(type="start_kyoku", scores=[28000, 32200, 18000, 21800], oya=3),
              dict(type="tsumo", actor=3, pai="N"), dict(type="reach", actor=3),
              dict(type="dahai", actor=3, pai="N", tsumogiri=True)]
        def read():
            board = rotate_kyoku_state(reconstruct_kyoku_state(ev), 2)
            return board["pending_riichi"], board["scores"][1], board["kyotaku"]
        self.assertEqual(read(), (1, 21800, 0))
        ev.append(dict(type="reach_accepted", actor=3))
        self.assertEqual(read(), (None, 20800, 1))

    def test_double_riichi_and_ippatsu_end_independently(self):
        ev = [dict(type=t, actor=0) for t in ("reach", "dahai", "reach_accepted")]
        self.assertEqual(_riichi_bonus_flags(ev, 0), (True, True))
        self.assertEqual(_riichi_bonus_flags(ev + [dict(type="pon", actor=2)], 0), (True, False))
        self.assertEqual(_riichi_bonus_flags(ev + [dict(type="dahai", actor=0)], 0), (True, False))
        self.assertEqual(_riichi_bonus_flags([dict(type="ankan", actor=2)] + ev, 0), (False, True))
        hand = [4*i+1 for i in range(9)] + [37,41,45,125]
        yaku, pts = _extract_win_yaku_and_bare_pts(hand, [], 126, [111], False, True, 0, 0, 0,
                                                   double_riichi=True, ippatsu=True)
        self.assertTrue({16,18,30}.issubset(yaku), yaku)
        self.assertEqual(pts, 12000)

    def test_actual_cut_does_not_change_another_candidate(self):
        cut = dict(pai="5pr", mjai_type="reach", tsumogiri=True)
        option = dict(cut, tsumogiri=False)
        apply = lambda o: PuzzleBank._with_original_cut(o, {"original_cut": cut})
        self.assertEqual(apply(option), cut)
        self.assertFalse(option["tsumogiri"])
        self.assertFalse(apply(dict(option, pai="5p"))["tsumogiri"])
        self.assertFalse(apply(dict(option, mjai_type="dahai"))["tsumogiri"])


if __name__ == "__main__":
    unittest.main()
