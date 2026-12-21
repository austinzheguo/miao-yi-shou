"""Player-view evidence for post-discard shapes and riichi safety."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from intent_analyzer import compute_discard_ukeire
from mahjong_engine import TILE_NAMES_37
from puzzle_gen import PuzzleBank


def board_for(hand):
    return {
        "human_hand": hand.split(),
        "discards": [[], [], [], []],
        "melds": [[], [], [], []],
        "dora_markers": [],
    }


def discard(board, tile):
    return compute_discard_ukeire(board, tile, include_tiles=True, include_furiten=True)


class EffectiveTileTests(unittest.TestCase):
    def test_open_hand_called_tile_counted_once_and_red_fives_combined(self):
        board = board_for("1m 2m 3m 1s 2s 3s 3p 4p W W E")
        board["discards"][1] = [{"pai": "5pr", "called": True}, {"pai": "2p"}]
        board["melds"][0] = [{"type": "chi", "tiles": ["5pr", "6p", "7p"]}]
        board["dora_markers"] = ["5p", "2p"]
        board["hidden_hands"] = {"下家": ["2p", "5p"]}
        # Own chi includes the red five previously discarded by another player.
        expected = {"shanten": 0, "ukeire": 4, "ukeire_kinds": 2,
                    "tiles": [{"pai": "2p", "rem": 2}, {"pai": "5p", "rem": 2}]}
        self.assertEqual(compute_discard_ukeire(board, "E", include_tiles=True), expected)
        self.assertEqual(discard(board, "E"), dict(expected, discard_furiten=False))

    def test_exhausted_wait_in_own_called_discard_still_causes_furiten(self):
        board = board_for("1m 2m 3m 6m 7m 8m 1s 2s 3s 3p 4p W W E")
        board["discards"][0] = [{"pai": "5pr", "called": True}]
        board["melds"][2] = [{"type": "kakan", "tiles": ["5pr", "5p", "5p", "5p"]}]
        info = discard(board, "E")
        self.assertEqual(info["tiles"], [{"pai": "2p", "rem": 4}])
        self.assertEqual((info["ukeire"], info["ukeire_kinds"]), (4, 1))
        self.assertTrue(info["discard_furiten"])
        board["discards"][1], board["discards"][0] = board["discards"][0], []
        self.assertFalse(discard(board, "E")["discard_furiten"])

    def test_discard_itself_counts_for_furiten_and_stays_visible(self):
        board = board_for("1m 2m 3m 6m 7m 8m 1s 2s 3s 3p 4p W W 5pr")
        original = deepcopy(board)
        info = discard(board, "5pr")
        self.assertEqual(info["tiles"], [{"pai": "2p", "rem": 4}, {"pai": "5p", "rem": 3}])
        self.assertTrue(info["discard_furiten"])
        self.assertEqual(board, original)

    def test_closed_special_hands_and_non_tenpai(self):
        pairs = board_for("1m 1m 2p 2p 6s 6s 8s 8s N N S S W E")
        self.assertEqual(discard(pairs, "E")["tiles"], [{"pai": "W", "rem": 3}])
        orphans = board_for("1m 9m 1p 9p 1s 9s E S W N P F C 2p")
        info = discard(orphans, "2p")
        self.assertEqual((info["ukeire_kinds"], info["ukeire"]), (13, 39))
        hand = board_for("1m 2m 3m 6m 7m 8m 1s 2s 3s 3p 4p 5p 5pr E")
        info = discard(hand, "1m")
        self.assertEqual(info["shanten"], 1)
        self.assertNotIn("discard_furiten", info)
        self.assertEqual(sum(t["rem"] for t in info["tiles"]), info["ukeire"])


class PuzzleEvidenceTests(unittest.TestCase):
    def test_pending_discard_and_dora_are_not_proof_of_passing(self):
        events = [
            {"type": "reach", "actor": 1},
            {"type": "dahai", "actor": 1, "pai": "E"},
        ]
        self.assertEqual(PuzzleBank._public_genbutsu(events)[1], set())
        events += [
            {"type": "reach_accepted", "actor": 1},
            {"type": "tsumo", "actor": 2},
            {"type": "dahai", "actor": 2, "pai": "5pr"},
            {"type": "dora", "dora_marker": "9s"},
        ]
        safe, accepted = PuzzleBank._public_genbutsu(events)
        self.assertEqual(accepted, {1})
        self.assertEqual(safe[1], {"E"})
        self.assertEqual(safe[2], {"5p"})
        events.append({"type": "pon", "actor": 3, "pai": "5pr"})
        safe, _ = PuzzleBank._public_genbutsu(events)
        self.assertEqual(safe[1], {"E", "5p"})

    def test_all_legal_and_ranked_share_cached_public_evidence(self):
        board = board_for("1m 2m 3m 6m 7m 8m 1s 2s 3s 3p 4p 5p 5pr E")
        # POV 2. Seat 3 is downstream, seat 0 opposite, seat 1 upstream.
        events = [
            {"type": "start_kyoku"},
            {"type": "dahai", "actor": 3, "pai": "5p"},
            {"type": "dahai", "actor": 0, "pai": "E"},
            {"type": "reach", "actor": 1},
            {"type": "dahai", "actor": 1, "pai": "N"},
            {"type": "reach_accepted", "actor": 1},
            {"type": "reach", "actor": 3},
            {"type": "dahai", "actor": 3, "pai": "S"},
            {"type": "tsumo", "actor": 0, "pai": "E"},
            {"type": "dahai", "actor": 0, "pai": "1m"},
            {"type": "tsumo", "actor": 1, "pai": "E"},
            {"type": "dahai", "actor": 1, "pai": "C"},
            {"type": "tsumo", "actor": 2, "pai": "E"},
        ]
        for ev in events:
            if ev["type"] == "dahai":
                board["discards"][(ev["actor"] - 2) % 4].append(ev)
        candidates = []
        for kind, tile in [("reach", "5p"), ("dahai", "5pr"), ("dahai", "5p"),
                           ("reach", "5pr"), ("dahai", "1m"), ("dahai", "E")]:
            idx = TILE_NAMES_37.index(tile) + (100 if kind == "reach" else 0)
            candidates.append({"idx": idx, "label": kind + tile, "prob": 10,
                               "q": -len(candidates), "mjai": {"type": kind, "pai": tile}})
        model = SimpleNamespace(tag="test", hw_profile={"prefetch_depth": 1, "batch_rounds": 1})
        with patch("puzzle_gen.MiaiModel.get", return_value=model):
            bank = PuzzleBank()
        with (patch("puzzle_gen.extract_hidden_hands", return_value={}),
              patch("puzzle_gen.compute_ron_tiles", return_value=[]),
              patch("puzzle_gen.compute_discard_ukeire", wraps=compute_discard_ukeire) as compute):
            puzzle, _ = bank._finalize_puzzle_obj(
                stage="riichi", turn=6, shanten=0, waits=[], at_furiten=True,
                board=board, all_cands=candidates, num_choices=0, env_snap=None,
                kyoku_events=events, pov_seat=2, replay_info={},
            )
        self.assertEqual(compute.call_count, 3)
        self.assertEqual(len(puzzle["all_legal"]), 6)
        self.assertEqual(len(puzzle["ranked"]), 4)
        for opt in puzzle["all_legal"] + puzzle["ranked"]:
            self.assertNotIn("tiles", opt)
            self.assertEqual(sum(t["rem"] for t in opt["effective_tiles"]), opt["ukeire"])
            self.assertEqual(len(opt["effective_tiles"]), opt["ukeire_kinds"])
            if opt["pai"] in ("5p", "5pr"):
                self.assertEqual(opt["genbutsu_vs"], [1])
                self.assertEqual(opt["effective_tiles"], [{"pai": "E", "rem": 2}])
                self.assertFalse(opt["discard_furiten"])
            elif opt["pai"] == "1m":
                self.assertEqual(opt["genbutsu_vs"], [1, 3])
            else:
                self.assertEqual(opt["genbutsu_vs"], [])


if __name__ == "__main__":
    unittest.main()
