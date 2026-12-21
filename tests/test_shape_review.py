"""Visible information and whole-wait furiten in the comparison panel."""
import unittest

from pydantic import ValidationError

from intent_analyzer import compute_discard_ukeire
from shape_review import ShapeRequest, shape_review


def request(hand="8p 1s 2s 3s 6s 7s 1m 2m 3m 4m 5mr 6m 8m 4s",
            first="8m", second="1s", river="", others="", called="", own=(), other=()):
    own_river = [dict(pai=p, called=False) for p in river.split()]
    own_river.extend(dict(pai=p, called=True) for p in called.split())
    rivers = [own_river, [dict(pai=p, called=False) for p in others.split()], [], []]
    melds = [[x.split() for x in groups] for groups in (own, other, (), ())]
    return ShapeRequest(hand=hand.split(), first=first, second=second, rivers=rivers,
                        melds=melds, dora_markers=["F"])


def after(data, draw):
    return next(t["choices"] for t in data["draws"] if t["pai"] == draw)


def tiles(ts):
    return {t["pai"]: t["rem"] for t in ts}


class ShapeTests(unittest.TestCase):
    def test_identical_draw_reveals_different_waits_and_all_alternatives(self):
        req = request(others="7s")
        before = req.model_dump()
        data = shape_review(req)
        self.assertEqual(req.model_dump(), before)
        a, b = data["sides"]
        self.assertEqual((a["unseen"], b["unseen"]), (19, 14))
        self.assertEqual(tiles(data["shared"]), {"8p": 3, "5s": 4, "8s": 4})
        self.assertEqual(tiles(a["only"]), {"1s": 3, "4s": 3, "7s": 2})
        self.assertEqual(tiles(b["only"]), {"8m": 3})
        left, right = after(data, "5s")
        self.assertEqual([line["cuts"] for line in left], [["8p"], ["1s"], ["4s"], ["7s"]])
        self.assertEqual((left[0]["clean"], right[0]["clean"]), (8, 3))
        self.assertEqual(tiles(left[0]["tiles"]), tiles(a["only"]))
        self.assertEqual(tiles(right[0]["tiles"]), {"8p": 3})

    def test_called_exhausted_wait_blocks_whole_shape_even_if_alternative_is_narrower(self):
        data = shape_review(request(called="1s", other=["1s 1s 1s"]))
        left, _ = after(data, "5s")
        self.assertEqual(left[0]["clean"], 3)
        line = next(k for k in left if k["cuts"] == ["8p"])
        self.assertEqual(line["tiles"][0], {"pai": "1s", "rem": 0, "source": "river"})
        self.assertEqual((line["unseen"], line["furiten"], line["clean"]), (6, True, 0))
        self.assertNotIn("1s", tiles(data["sides"][0]["only"]))

    def test_current_red_discard_and_ordinary_wait_match_even_at_zero_left(self):
        req = request("1m 2m 3m 1p 2p 3p 1s 2s 3s 2m 2m 3s 4s 5sr", "5sr", "2m",
                      others="5s 5s 5s 2m")
        a, b = shape_review(req)["sides"]
        self.assertEqual(a["tiles"][-1], {"pai": "5s", "rem": 0, "source": "now"})
        self.assertEqual((a["unseen"], a["clean"]), (3, 0))
        self.assertEqual((b["unseen"], b["clean"]), (0, 0))

    def test_draw_accounted_once_and_original_discard_still_matters(self):
        req = request("1s 2s 2s 2s 5s 5sr 7s 7s 7s 8s 8s 8s 9s 9s", "2s", "5sr")
        left, right = after(shape_review(req), "5s")
        for branch, tile in ((left, "2s"), (right, "5s")):
            line = next(x for x in branch if x["cuts"] == ["1s"])
            self.assertEqual(line["tiles"][0], {"pai": tile, "rem": 1, "source": "now"})
            self.assertEqual((line["clean"], line["unseen"]), (0, 7))

    def test_special_hands_open_hands_and_kans_match_existing_evaluation(self):
        for req in (
            request("1m 9m 1p 9p 1s 9s E S W N F P C 2m", "2m", "E"),
            request("1p 1p 2p 2p 3p 3p 4m 4m 5s 5sr 6s 6s E N", "E", "N"),
            request("2s 3s 4s 4s 5sr 6s 8s 9s", "8s", "4s", own=["2p 2p 2p 2p", "1m 2m 3m"]),
            request("9p P", "9p", "P", own=["1p 2p 3p", "4p 5p 6p", "1m 2m 3m", "E E E"]),
        ):
            data = shape_review(req)
            self.assertFalse(data["draws"])
            board = dict(human_hand=req.hand, discards=req.model_dump()["rivers"],
                         melds=[[dict(tiles=g) for g in groups] for groups in req.melds],
                         dora_markers=req.dora_markers)
            for side in data["sides"]:
                base = compute_discard_ukeire(board, side["cut"], True, include_furiten=True)
                self.assertEqual(side["shanten"], base["shanten"])
                self.assertEqual(side["unseen"], base["ukeire"])
                self.assertEqual(side.get("furiten"), base.get("discard_furiten"))
                self.assertEqual(tiles(side["only"] + data["shared"]), tiles(base["tiles"]))

    def test_rejects_nonpublic_inputs_malformed_physical_hands_and_duplicate_choices(self):
        req = request().model_dump()
        for changes in (dict(wall=[]), dict(hands=[]), dict(first="1s"), dict(first="5m"),
                        dict(hand=["4p"]*14), dict(first="5sr\n"), dict(hand=req["hand"][:-1]),
                        dict(rivers=[[dict(pai="F",called=True)], [], [], []]),
                        dict(melds=[[], [["C", "1m", "2m"]], [], []])):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                ShapeRequest.model_validate({**req, **changes})
