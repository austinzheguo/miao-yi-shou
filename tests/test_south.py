"""South-game opening privacy, placement trajectory, POV isolation and score variants."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

import coach
import coach_records
import paipu_store
from puzzle_gen import PuzzleBank
import score_variations
import south

if __package__:
    from .test_score_variations import ToyPolicy, fixture, replay
else:
    from test_score_variations import ToyPolicy, fixture, replay


def hand(idx, number, scores, honba=0, pot=0):
    wind, ju = divmod(number - 1, 4)
    return dict(idx=idx, chang=wind, ju=ju, ben=honba, liqibang=pot, oya=ju,
                scores_start=scores, paishan="hidden", ura_markers=["1m"],
                events=[dict(type="ryukyoku")], hora_info=[])


class SouthTests(unittest.TestCase):
    def setUp(self):
        self.raw = b"local game"
        self.source = dict(entry_id="game", seat=1)
        self.stamped = dict(self.source, stamp=hashlib.sha256(self.raw).hexdigest())
        self.entry = dict(source="majsoul", category="majsoul", ruleset="mjsoul", game_mode="4p-red-half",
                          seats=[dict(seat=i) for i in range(4)], pov_seat=1)
        self.rounds = [
            hand(5, 5, [32000, 24000, 29000, 15000]),
            hand(6, 6, [32000, 23000, 29000, 15000], 1, 1),
            hand(7, 7, [32000, 12000, 41000, 15000]),
            hand(8, 7, [32000, 4000, 49000, 15000], 1),
        ]
        self.rounds[1].update(hora_info=[dict(actor=2, target=1)], events=[dict(type="hora")])
        self.game = dict(rounds=self.rounds, final_scores=[32000, 20000, 33000, 15000],
                         players=["甲", "乙", "丙", "丁"], ruleset="mjsoul",
                         source="雀魂", game_mode="4p-red-half")
        self.enterContext(patch.object(paipu_store, "load_entry_bytes", return_value=(self.entry, self.raw)))
        self.enterContext(patch.object(south.review_paipu, "load_paipu_bytes", return_value=self.game))

    def test_opening_does_not_reveal_outcomes_or_other_hands(self):
        data = south.menu(south.Source(**self.source))
        self.assertEqual(set(data), {"hands", "name", "stamp", "opening"})
        self.assertEqual(data["name"], "乙")
        self.assertEqual(data["hands"], [dict(hand=6, label="南2局·1本"),
                                         dict(hand=7, label="南3局"),
                                         dict(hand=8, label="南3局·1本")])
        self.assertEqual(data["opening"], dict(hand=6, label="南2局·1本", scores=self.rounds[1]["scores_start"],
                                              oya=1, honba=1, kyotaku=1))
        self.assertEqual(south.opening(south.Opening(**self.stamped, hand=7))["scores"],
                         self.rounds[2]["scores_start"])
        for idx in (5, 99):
            with self.assertRaises(HTTPException):
                south.opening(south.Opening(**self.stamped, hand=idx))

    def test_no_south_or_missing_end(self):
        self.game["rounds"] = [self.rounds[0]]
        self.game["final_scores"] = None
        data = south.menu(south.Source(**self.source))
        self.assertEqual(data["hands"], [])
        self.assertIsNone(data["opening"])
        report = south.trace(south.Stamped(**self.stamped))
        self.assertTrue(report["partial"])
        self.assertIsNone(report["rows"][0]["after"])
        self.assertEqual(report["marks"], {})

    def test_ties_and_fall_from_opening_score_not_pre_deposit_delta(self):
        data = south.trace(south.Stamped(**self.stamped))
        self.assertTrue(data["partial"])  # starts in South 1
        self.assertEqual(data["marks"], {"fall": 6, "behind": 6, "wide": 7, "recover": 8,
                                         "late_fall": 6, "late_recover": 8, "swing": 6})
        row = data["rows"][1]
        self.assertEqual(row["before"], dict(points=23000, rank=3, edge=8000))
        self.assertEqual(row["after"], dict(points=12000, rank=4, edge=-3000))
        self.assertEqual(row["result"], "放铳")
        self.assertEqual(data["rows"][0]["after"]["points"], 23000)
        self.assertEqual(data["rows"][-1]["after"]["points"], 20000)
        self.assertNotIn("paishan", str(data))
        tie = [45000, 15000, 25000, 15000]
        self.assertEqual(south._snapshot(tie, 1), dict(points=15000, rank=3, edge=0))
        self.assertEqual(south._snapshot(tie, 3), dict(points=15000, rank=4, edge=0))

    def test_missing_hand_does_not_create_a_false_drop(self):
        self.game["rounds"] = [self.rounds[0], self.rounds[2], self.rounds[3]]
        report = south.trace(south.Stamped(**self.stamped))
        self.assertIsNone(report["rows"][0]["after"])
        self.assertNotIn("fall", report["marks"])
        self.assertEqual(report["marks"]["wide"], 7)
        self.assertEqual(report["marks"]["recover"], 8)
        self.assertFalse(south._consecutive(hand(1, 1, []), hand(2, 3, [])))
        self.assertTrue(south._consecutive(hand(1, 2, [], 4), hand(2, 3, [], 5)))
        self.assertFalse(south._consecutive(hand(1, 2, [], 4), hand(2, 2, [], 6)))

    def test_multiple_ron_and_tied_start_do_not_invent_placements(self):
        rd = hand(1, 1, [25000]*4)
        rd["hora_info"] = [dict(actor=0, target=3), dict(actor=1, target=3)]
        self.assertEqual(south._result(rd, 3), "放铳 × 2")
        self.assertEqual(south._result(rd, 0), "荣和")
        self.assertEqual(south._result(rd, 2), "他家荣和")
        self.game.update(rounds=[rd], final_scores=[30000, 28000, 25000, 17000])
        data = south._trace(self.game, 3)
        self.assertFalse(data["partial"])
        self.assertNotIn("fall", data["marks"])
        self.assertEqual(data["marks"]["behind"], 1)

    def test_wrong_seat_mode_stamp_or_corrupt_scores(self):
        with self.assertRaises(ValidationError):
            south.Source(entry_id="a", seat=True)
        with self.assertRaises(HTTPException):
            south.trace(south.Stamped(**dict(self.stamped, stamp="a"*64)))
        for item in [dict(game_mode="4p-red-east"), dict(source="tenhou"), dict(seats=[])]:
            with patch.dict(self.entry, item), self.assertRaises(HTTPException):
                south.menu(south.Source(**self.source))
        with patch.dict(self.rounds[1], liqibang=2), self.assertRaises(HTTPException):
            south.menu(south.Source(**self.source))
        with patch.dict(self.rounds[1], idx=7), self.assertRaises(HTTPException):
            south.menu(south.Source(**self.source))

    def test_only_the_same_verified_pov_can_read_cached_decisions(self):
        rows = [dict(round_idx=6), dict(round_idx=7)]
        ledger = dict(digest=self.stamped["stamp"], pov_seat=1, decisions=rows)
        req = dict(self.stamped, hand=6, rival=2)
        with patch.object(south.analysis_cache, "get", return_value=ledger) as cached:
            self.assertEqual(south._read(south.Start(**req))[2], [rows[0]])
            self.assertIsNone(south._read(south.Start(**dict(req, seat=3)))[2])
            cached.assert_called_once()
            ledger["digest"] = "stale"
            self.assertIsNone(south._read(south.Start(**req))[2])

    def test_rival_must_be_adjacent_in_actual_order(self):
        for rival in (0, 1):
            with self.assertRaises(ValueError):
                south._cards(None, self.game, self.rounds[1], 1, rival, [])

    def test_controlled_variants_change_only_two_scores_and_allow_top_ranks(self):
        with patch("puzzle_gen.MiaiModel.get", return_value=ToyPolicy()):
            bank = PuzzleBank()
        for pov, rival in ((1, 2), (2, 1)):
            spec = replay([13000, 33000, 31000, 22000], pov=pov)
            spec["init_state"].update(oya=pov, kyotaku=1, honba=2)
            source = fixture(bank, spec)
            saved = deepcopy(source)
            with self.assertRaises(ValueError):
                score_variations.generate(bank, source)
            for invalid in (pov, 4, True):
                with self.assertRaises(ValueError):
                    score_variations.generate(bank, source, rival=invalid)
            group = score_variations.generate(bank, source, rival=rival)
            self.assertEqual(source, saved)
            self.assertEqual(len({p["variation"]["signed_gap"] for p in group}), 3)
            self.assertEqual(sum(p["variation"]["original"] for p in group), 1)
            for p in group:
                scores = p["replay"]["init_state"]["scores"]
                self.assertEqual(sum(scores), 99000)
                self.assertEqual([scores[0], scores[3]], [13000, 22000])
                self.assertEqual(p["variation"]["other_seat"], (rival - pov) % 4)
                self.assertEqual(p["board"]["human_hand"], source["board"]["human_hand"])
                self.assertNotIn("original_cut", p["replay"])
                self.assertFalse(any(o["is_actual"] for o in p["all_legal"]))

    def test_rival_variants_keep_accepted_and_pending_sticks_and_overtime(self):
        with patch("puzzle_gen.MiaiModel.get", return_value=ToyPolicy()):
            bank = PuzzleBank()
        accepted = replay([23000, 28000, 27000, 21000], 2387, 0, [{"3": 14}, {"3": 0}])
        accepted["init_state"].update(kyotaku=1, honba=1)
        for p in score_variations.generate(bank, fixture(bank, accepted), rival=3):
            self.assertEqual(p["board"]["kyotaku"], 2)
            self.assertEqual(p["replay"]["init_state"]["scores"][3], p["board"]["scores"][3] + 1000)
        pending = replay([28000, 27000, 23000, 22000], 5645, 2, [{"3": 14}, {"3": 1}])
        for p in score_variations.generate(bank, fixture(bank, pending), rival=3):
            self.assertEqual(p["board"]["kyotaku"], 0)
            self.assertEqual(p["board"]["pending_riichi"], 1)
            self.assertEqual(p["replay"]["init_state"]["scores"][3], p["board"]["scores"][1])
        overtime = replay([20000, 20400, 29800, 29800])
        overtime["init_state"].update(round_wind=2)
        variants = score_variations.generate(bank, fixture(bank, overtime), rival=2)
        self.assertEqual({p["variation"]["signed_gap"] for p in variants}, {-200, 0, 200})
        for p in variants:
            self.assertLess(max(p["replay"]["init_state"]["scores"]), 30000)

    def test_ticket_is_blind_and_not_counted_as_previous_variation_mode(self):
        with patch("puzzle_gen.MiaiModel.get", return_value=ToyPolicy()):
            bank = PuzzleBank()
        spec = replay(self.rounds[1]["scores_start"], pov=1)
        spec["init_state"].update(oya=1, honba=1, kyotaku=1)
        group = score_variations.generate(bank, fixture(bank, spec), rival=2)
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(paipu_store, "REPLAYS_DIR", Path(folder)))
        self.enterContext(patch.object(coach, "_sessions", {}))
        self.enterContext(patch.object(coach, "_building", return_value=nullcontext(bank)))
        self.enterContext(patch.object(south, "_cards", return_value=group))
        result = south.start(south.Start(**self.stamped, hand=6, rival=2))
        self.assertEqual(result["mode"], "south")
        self.assertEqual(result["rival"], 1)
        self.assertEqual(len(result["questions"]), 3)
        for q in result["questions"]:
            self.assertEqual(set(q), {"actions", "board", "game_mode", "turn", "shanten", "waits", "at_furiten"})
            self.assertTrue(all(set(a) == {"label", "mjai_type", "pai", "consumed"} for a in q["actions"]))
            self.assertTrue({"wall", "tehais", "hidden_hands", "variation"}.isdisjoint(q["board"]))
        submitted = coach.submit(coach.Submit(token=result["token"], picks=[0, 0, 0]))
        self.assertEqual(len(submitted["results"]), 3)
        self.assertEqual(coach_records.stats(), [])
        with coach_records.db() as db:
            self.assertEqual(db.execute("SELECT mode, count(*) FROM attempts GROUP BY mode").fetchall(),
                             [("south", 3)])
