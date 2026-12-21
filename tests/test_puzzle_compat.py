"""Offline regression checks for the puzzle and rollout adapters."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import riichienv

from intent_analyzer import (
    _forced_action, _opt_to_mjai, _summarize_rollout_stats,
    _win_hand_points, analyze_puzzle_options,
)
from mahjong_engine import TILE_NAMES_37, is_near_best, tile136_to_mjai
from puzzle_gen import PuzzleBank


A = riichienv.ActionType
Action = riichienv.Action


def choices(*actions, drawn=None):
    return SimpleNamespace(legal_actions=lambda: list(actions), drawn_tile=drawn)


def initial(hand):
    env = riichienv.RiichiEnv("4p-red-half", seed=34)
    slots = env.reset(oya=0, wall=list(range(136)))[0].hand
    ordered = dict(zip(slots, hand, strict=True))
    other = iter(sorted(set(range(136)) - set(hand)))
    wall = [ordered[i] if i in ordered else next(other) for i in range(136)]
    obs = env.reset(oya=0, wall=wall)[0]
    return env, obs


def candidate(index, gap):
    tile = TILE_NAMES_37[index % 100]
    kind = "reach" if index >= 100 else "dahai"
    label = ("立直·" if kind == "reach" else "") + f"切 {tile}"
    return {"idx": index, "q": -gap, "prob": 5.0, "label": label,
            "mjai": {"type": kind, "pai": tile, "tsumogiri": False}}


class PuzzleCompatibilityTests(unittest.TestCase):
    def test_honba_deposits_double_ron_and_liability(self):
        # In four-player RiichiEnv only the first winner receives honba and sticks.
        first = {"actor": 0, "deltas": [15600, 0, 0, -12600]}
        second = {"actor": 2, "deltas": [0, 0, 2000, -2000]}
        liability = {"actor": 1, "deltas": [-16600, 34600, -16000, 0]}
        self.assertEqual(_win_hand_points(first, 2, True), 12000)
        self.assertEqual(_win_hand_points(second, 2, False), 2000)
        self.assertEqual(_win_hand_points(liability, 2, True), 32000)

    def test_settlement_denominators_unfinished_and_no_wins(self):
        stats = {"attempted": 5, "deal_ins": 1, "hand_points": [16000, 8000],
                 "round_deltas": [18300, 8000, -14000, -1000],
                 "win_pts_list": [12000, 8000], "yaku_cnt": {}, "calls": 0, "riichis": 1}

        def summarize():
            return _summarize_rollout_stats([{"action_idx": 0}], {0: stats}, {}, False)[0]

        row = summarize()
        self.assertEqual((row["n_rollouts"], row["wins"], row["deal_ins"]), (4, 2, 1))
        self.assertEqual((row["win_rate"], row["deal_in_rate"]), (50.0, 25.0))
        self.assertEqual((row["mean_delta"], row["mean_win_points"]), (2825, 12000))
        stats.update(hand_points=[], win_pts_list=[], round_deltas=[-1000], deal_ins=0)
        self.assertIsNone(summarize()["mean_win_points"])
        self.assertEqual(summarize()["win_rate"], 0)
        stats["round_deltas"] = []
        row = summarize()
        self.assertEqual(row["n_rollouts"], 0)
        for key in ("mean_win_points", "mean_delta", "win_rate", "deal_in_rate"):
            self.assertIsNone(row[key])

    def test_same_world_for_every_option_even_across_preview_chunks(self):
        env, _ = initial([0, 1, 4, 5, 8, 9, 12, 13, 17, 18, 20, 21, 24, 25])
        model = SimpleNamespace(hw_profile={"rollout_chunk_cap": 10}, _encode_pool=SimpleNamespace(map=map))
        options = [{"action_idx": i, "mjai_type": "hora", "q_diff": gap}
                   for i, gap in enumerate([0, .8, 3])]
        with patch("intent_analyzer.MiaiModel.get", return_value=model):
            result = analyze_puzzle_options(env, env.mjai_log[1:], 0, {}, options, n_rollouts=12)
        for row in result.values():
            self.assertEqual(row["n_rollouts"], 12)
            self.assertEqual(row["mean_delta_se"], 0)
            self.assertEqual(row["perspective"], "public")

    def test_immediate_win_is_actually_played(self):
        env, _ = initial([0, 1, 4, 5, 8, 9, 12, 13, 17, 18, 20, 21, 24, 25])
        model = SimpleNamespace(hw_profile={"rollout_chunk_cap": 80}, _encode_pool=SimpleNamespace(map=map))
        with patch("intent_analyzer.MiaiModel.get", return_value=model):
            result = analyze_puzzle_options(env, env.mjai_log[1:], 0, {},
                                            [{"action_idx": 43, "mjai_type": "hora"}], n_rollouts=1)
        self.assertEqual(result[43]["win_rate"], 100)
        # Dealer wins on the opening draw. Neither tenhou nor a large payout
        # should disappear in the displayed averages.
        self.assertEqual(result[43]["mean_delta"], 48000)
        self.assertEqual(result[43]["mean_win_points"], 48000)
        self.assertEqual(result[43]["n_rollouts"], 1)
        self.assertEqual(result[43]["n_attempted"], 1)
        self.assertLess(result[43]["robust_ev"], result[43]["mean_delta"])
        ron = Action(A.RON, tile=88)
        self.assertIs(_forced_action(choices(Action(A.PASS), ron), {"type": "hora"}), ron)
        with self.assertRaises(ValueError):
            _forced_action(choices(Action(A.PASS)), {"type": "hora"})

    def test_riichi_discards_are_concrete_and_keep_red_fives(self):
        env, ob = initial([0, 1, 4, 5, 8, 9, 12, 13, 16, 17, 20, 21, 24, 25])
        with self.assertRaises(ValueError):
            _opt_to_mjai({"mjai_type": "reach"}, None, 0)
        reach = _opt_to_mjai({"mjai_type": "reach", "pai": "5mr"}, None, 0)
        after = env.step({0: _forced_action(ob, reach)})[0]
        for tile in ("5mr", "5m"):
            forced = _forced_action(after, {"type": "dahai", "pai": tile})
            self.assertEqual(tile136_to_mjai(forced.tile), tile)
        for drawn in (True, False):
            forced = _forced_action(after, {"type": "dahai", "pai": "7m", "tsumogiri": drawn})
            self.assertEqual(forced.tile == after.drawn_tile, drawn)

    def test_call_variant_kan_and_old_label(self):
        plain = Action(A.CHI, tile=12, consume_tiles=[8, 17])
        red = Action(A.CHI, tile=12, consume_tiles=[8, 16])
        obs = choices(plain, red, Action(A.PASS))
        old = {"mjai_type": "chi", "pai": "4m", "label": "吃 四万 (3m5mr)"}
        self.assertIs(_forced_action(obs, _opt_to_mjai(old, None, 0)), red)
        with self.assertRaises(ValueError):
            _forced_action(obs, {"type": "chi", "pai": "4m"})
        with self.assertRaises(ValueError):
            _forced_action(choices(plain), {"type": "chi", "pai": "4m", "consumed": ["5mr", "3m"]})
        kan = Action(A.ANKAN, tile=16, consume_tiles=[16, 17, 18, 19])
        added = Action(A.KAKAN, tile=52, consume_tiles=[53, 54, 55])
        obs = choices(kan, added)
        self.assertIs(_forced_action(obs, {"type": "ankan", "pai": "5m",
                                          "consumed": ["5m", "5m", "5m", "5mr"]}), kan)
        self.assertIs(_forced_action(obs, {"type": "kakan", "pai": "5pr",
                                          "consumed": ["5p"] * 3}), added)

    def test_closed_kan_forces_the_correct_tile_and_replacement_draw(self):
        env = riichienv.RiichiEnv("4p-red-half", seed=123)
        obs = env.reset(oya=0, wall=list(range(136)))[0]
        chosen = _forced_action(obs, {"type": "ankan", "pai": "5m",
                                      "consumed": ["5m", "5m", "5m", "5mr"]})
        env.step({0: chosen})
        events = env.mjai_log
        kan = next(event for event in events if event["type"] == "ankan")
        self.assertCountEqual(kan["consumed"], ["5m", "5m", "5m", "5mr"])
        self.assertEqual(events[-1]["type"], "tsumo")
        self.assertEqual(events[-1]["actor"], 0)

    def test_imported_discard_does_not_become_riichi(self):
        opts = [candidate(104, 0), candidate(134, .1), candidate(4, 1.2)]
        find = PuzzleBank._find_matching_candidate
        self.assertIs(find(opts, 104), opts[0])
        self.assertIs(find(opts, None, "打 5m"), opts[2])
        self.assertIs(find(opts, 37, "立直·切 5mr"), opts[1])
        self.assertIsNone(find(opts, 37, "立直"))
        self.assertIsNone(find(opts, 34, "切 5m"))
        self.assertIs(find(opts[:1], 37, "立直"), opts[0])

    def test_variants_have_unique_rollout_keys_and_unambiguous_actuals(self):
        red = {"idx": 39, "q": 1, "label": "吃 四万 (3m5mr)", "mjai": {"type": "chi"}}
        plain = {"idx": 39, "q": .5, "label": "吃 四万 (3m5m)", "mjai": {"type": "chi"}}
        variants = PuzzleBank._puzzle_candidates([plain, red])
        self.assertEqual([c["idx"] for c in variants], [39, 39])
        self.assertEqual(len({c["option_key"] for c in variants}), 2)
        find = PuzzleBank._find_matching_candidate
        self.assertIs(find(variants, 39, plain["label"]), variants[1])
        self.assertIsNone(find(variants, 39, "吃 四万"))
        with self.assertRaises(ValueError):
            analyze_puzzle_options(None, [], 0, {}, [{"action_idx": 39}] * 2)

    def test_rank_after_adding_reaches_and_actual_move(self):
        model = SimpleNamespace(tag="test", is_cuda=False, hw_profile={"prefetch_depth": 1, "batch_rounds": 1})
        with patch("puzzle_gen.MiaiModel.get", return_value=model):
            bank = PuzzleBank()
        env, ob = initial([0, 1, 4, 5, 8, 9, 12, 13, 16, 17, 20, 21, 24, 25])
        opts = [candidate(idx, gap) for idx, gap in
                [(0, 0), (1, .399999), (2, .4), (3, .5), (4, .8), (104, 1.6), (134, 3)]]
        puzzle, job = bank._finalize_puzzle_obj(
            stage="riichi", turn=1, shanten=0, waits=[], at_furiten=False,
            board={"human_hand": [tile136_to_mjai(t) for t in ob.hand]},
            all_cands=opts, num_choices=4, env_snap=env, kyoku_events=env.mjai_log[1:],
            pov_seat=0, replay_info={}, imported=True, must_include_idx=4,
        )
        ranked = puzzle["ranked"]
        self.assertTrue(job["force_all_options"])
        self.assertEqual(job["ranked"], ranked)
        self.assertEqual([x["rank"] for x in ranked], list(range(1, 8)))
        self.assertEqual([x["action_idx"] for x in ranked], [c["idx"] for c in opts])
        self.assertEqual([x["action_idx"] for x in ranked if x["is_actual"]], [4])
        self.assertEqual([x["pai"] for x in ranked if x["mjai_type"] == "reach"], ["5m", "5mr"])
        for x in ranked + puzzle["all_legal"]:
            self.assertEqual(x["q_diff"], -x["q"])
            self.assertEqual(x["is_best"], is_near_best(x["q_diff"]))


if __name__ == "__main__":
    unittest.main()
