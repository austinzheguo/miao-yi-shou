"""Offline adapter checks. Run with python -m unittest discover -s tests."""
import json
import math
import unittest
from unittest.mock import patch

from riichienv import Action, ActionType as A

from mahjong_engine import (
    PlayerView, MiaiModel, SCORE_SCALE, _action_id,
    match_idx_to_legal, riichienv_action_to_idx, tile136_to_mjai,
)


def start_round(kyoku=1):
    return json.dumps({
        "type": "start_kyoku", "kyoku": kyoku, "oya": kyoku - 1, "bakaze": "E",
        "honba": 0, "kyotaku": 0, "scores": [25000] * 4, "dora_marker": "4s",
        "tehais": [
            "1m 2m 3m 4m 5mr 6m 2p 3p 4p 7s 8s 9s E".split(),
            "2m 3m 4m 6m 7m 8m 9m 1p 1p 2s 2s 3s N".split(),
            "1m 1m 2m 3m 1p 3p 4p 5p 6p 7p 7s 8s W".split(),
            "4m 5m 6m 7m 8m 9m 1s 2s 3s 4s 5s 6s C".split(),
        ],
        "seed": 123, "yama": ["1m", "9p"], "ura_markers": ["9m"],
    })


class PolicyAdapterTest(unittest.TestCase):
    def setUp(self):
        # Exercise the real Python and native rules code without starting a JVM.
        self.model = MiaiModel.__new__(MiaiModel)
        self.rank = self.enterContext(patch("miai_policy.Policy.rank"))
        self.view = PlayerView(0)
        self.view.update_events([start_round(), '{"type":"tsumo","actor":0,"pai":"S"}'])

    def evaluate(self, moves, legal=None):
        self.rank.return_value = [sorted([(m["score"],{k:v for k,v in m.items() if k!="score"}) for m in moves],key=lambda p:-p[0])]
        return self.model.evaluate_state(self.view, 0, legal=legal)

    def test_seat_visibility_and_round_boundary(self):
        view = PlayerView(1)
        with self.assertRaises(ValueError):
            view.request()
        view.queue_events([start_round(), '{"type":"tsumo","actor":0,"pai":"S"}',
                           '{"type":"dahai","actor":0,"pai":"S","tsumogiri":true}',
                           '{"type":"tsumo","actor":1,"pai":"7p"}'])
        req = view.request()
        self.assertEqual(req["seat"], 1)
        start, hidden, discard, own = map(json.loads, req["events"])
        self.assertFalse({"seed", "yama", "ura_markers"} & start.keys())
        for i, hand in enumerate(start["tehais"]):
            expected = json.loads(start_round())["tehais"][1] if i == 1 else ["?"] * 13
            self.assertEqual(hand, expected)
        self.assertEqual([hidden["pai"], discard["pai"], own["pai"]], ["?", "S", "7p"])
        view.update(start_round(2))
        self.assertEqual(len(view.request()["events"]), 1)
        self.assertEqual(json.loads(view.request()["events"][0])["kyoku"], 2)
        with self.assertRaises(ValueError):
            self.model.evaluate_state(view, 0)
        self.rank.assert_not_called()

    def test_riichi_pair_keeps_concrete_discard_and_score(self):
        moves = [
            {"type": "reach", "pai": "E", "score": 0.002},
            {"type": "dahai", "pai": "E", "score": 0.006},
            {"type": "reach", "pai": "S", "score": 0.007},
        ]
        result = self.evaluate(moves, [Action(A.RIICHI), Action(A.DISCARD, tile=108)])
        self.assertEqual(result["chosen_idx"], 37)
        self.assertEqual([c["idx"] for c in result["candidates"]], [128, 27, 127])
        self.assertEqual(len(result["q_all"]), 46)
        self.assertEqual([i for i, enabled in enumerate(result["mask"]) if enabled], [27, 37])
        self.assertAlmostEqual(result["q_all"][37], 0.0)
        preceding = list(self.view.request()["events"])
        self.view.update('{"type":"reach","actor":0}')
        self.assertEqual(self.view.request()["events"], preceding)
        follow = self.evaluate(moves, [Action(A.DISCARD, tile=108), Action(A.DISCARD, tile=112)])
        self.assertEqual(follow["chosen_idx"], 28)
        self.assertEqual(follow["mjai"], {"type": "dahai", "pai": "S"})
        self.assertEqual(follow["chosen_q"], result["chosen_q"])
        self.assertAlmostEqual(follow["q_all"][27], -(1-math.exp(-.005)))

    def test_red_fives_and_meld_slots(self):
        for tile, name, slot in [(16, "5mr", 34), (52, "5pr", 35), (88, "5sr", 36)]:
            self.assertEqual(tile136_to_mjai(tile), name)
            self.assertEqual(_action_id({"type": "dahai", "pai": name}), slot)
            self.assertEqual(riichienv_action_to_idx(Action(A.DISCARD, tile=tile)), slot)
        for i, consumed in enumerate([["5mr", "6m"], ["3m", "5mr"], ["2m", "3m"]]):
            self.assertEqual(_action_id({"type": "chi", "pai": "4m", "consumed": consumed}), 38 + i)
        for kind, slot in [("pon", 41), ("ankan", 42), ("daiminkan", 42), ("kakan", 42),
                           ("hora", 43), ("ryukyoku", 44), ("none", 45)]:
            self.assertEqual(_action_id({"type": kind}), slot)
        plain = Action(A.CHI, tile=12, consume_tiles=[8, 17])
        red = Action(A.CHI, tile=12, consume_tiles=[8, 16])
        options = [{"type": "chi", "pai": "4m", "consumed": ["5m", "3m"], "score": 0.01},
                   {"type": "chi", "pai": "4m", "consumed": ["5mr", "3m"], "score": 0.02}]
        self.assertEqual(self.evaluate(options, [plain])["best_q"], 0.0)
        result = self.evaluate(options, [plain, red])
        self.assertEqual(result["chosen_idx"], 39)
        self.assertIs(match_idx_to_legal([plain, red], 39, state=self.view), red)

    def test_batch_maps_multiple_kans_and_honors_the_puzzle_filter(self):
        actions = [Action(A.ANKAN, consume_tiles=tiles)
                   for tiles in ([0, 1, 2, 3], [52, 53, 54, 55])]
        self.rank.return_value = [[(.01,dict(type='ankan',consumed=['5pr','5p','5p','5p'])),(-.03,dict(type='ankan',consumed=['1m']*4))]]
        batch = [(self.view, 0, "konten", actions)]
        [(slot, tile)] = self.model.evaluate_batch_indices(batch)
        self.assertEqual(slot, 42)
        self.assertIs(match_idx_to_legal(actions, slot, tile, state=self.view), actions[1])
        [result] = self.model.evaluate_batch(batch, cand_filter=lambda q, p, mask: mask.sum() > 1)
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["chosen_idx"], 42)

    def test_legal_filter_ranking_duplicate_and_score_scale(self):
        legal = [Action(A.DISCARD, tile=0), Action(A.DISCARD, tile=16)]
        moves = [{"type": "dahai", "pai": tile, "score": score}
                 for tile, score in [("5m", 0.99), ("1m", 0.002), ("5mr", 0.001), ("5mr", 0.007)]]
        result = self.evaluate(moves, legal)
        self.assertEqual([c["idx"] for c in result["top"]], [34, 0])
        self.assertAlmostEqual(result["top"][0]["value"], 0)
        self.assertAlmostEqual(result["best_q"] - result["q_all"][0], 1-math.exp(-.005)/(1+math.exp(-.006)))
        self.assertFalse(result["mask"][4])
        self.assertAlmostEqual(sum(c["prob"] for c in result["top"]), 100, places=1)
        with self.assertRaises(ValueError):
            self.evaluate(moves, [Action(A.PASS)])
        with self.assertRaises(ValueError):
            self.evaluate(moves, [])
        for invalid in [math.inf, -math.inf, math.nan]:
            with self.assertRaises(ValueError):
                self.evaluate([{"type": "none", "score": invalid}])


if __name__ == "__main__":
    unittest.main()
