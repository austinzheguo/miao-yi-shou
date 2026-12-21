"""Offline, with synthetic public positions. No dependency on the player's archive."""
from collections import OrderedDict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import august_course as course
import coach
import coach_records as records
import paipu_store


class AugustTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(paipu_store, "REPLAYS_DIR", self.root))
        self.enterContext(patch.object(coach, "_sessions", OrderedDict()))
        self.entry = dict(category="majsoul", source="majsoul", ruleset="mjsoul", game_mode="4p-red-half",
                          model_tag=course.MiaiModel.tag, score_version=course.SCORE_VERSION,
                          ledger_version=course.LEDGER_VERSION, id="local", ms_uuid="private",
                          pov_name=course.PLAYER, pov_seat=1, time_str="12-02 08:05")
        self.enterContext(patch.object(paipu_store, "list_entries", return_value=[self.entry]))
        self.enterContext(patch.object(coach, "_read", return_value=(self.entry, b"raw", {}, "")))
        self.enterContext(patch.object(coach, "_position", side_effect=self.position))
        self.enterContext(patch.object(coach, "get_puzzle_bank"))
        self.enterContext(patch.object(course, "load_paipu_bytes", return_value=self.entry))
        self.assertEqual(records.stats(), [])

    @staticmethod
    def board(i):
        return dict(round_label="南3局", honba=i, human_hand=["1p", "2p", "3p"], melds=[[]]*4)

    def position(self, bank, game, pov, card):
        legal = [dict(action_idx=i, label=name, mjai_type="dahai", pai=f"{i+1}p", q=q,
                      is_actual=i == 0, shanten=1, ukeire=8+i) for i, name, q in
                 [(2, "C", 2), (0, "A", 1.45), (1, "B", 0.2)]]
        return dict(all_legal=legal, ranked=legal, board=self.board(card["round_idx"]), turn=2,
                    replay=dict(wall="secret", game_mode=game["game_mode"]), shanten=1, waits=[],
                    at_furiten=False, hidden_hands=["secret"])

    def mock_deck(self):
        path = self.root / "unit.json"
        cards = [dict(source=course._reference(self.entry)[0], pov=1, board_hash=records.digest(self.board(i))[:20],
                      round_idx=i, ev_idx=5, actual_idx=0, actual_label="A", best_label="C",
                      explain="annotated", tip="takeaway") for i in range(6)]
        self.enterContext(patch.object(course.analysis_cache,"get",return_value={"decisions":cards}))
        path.write_text(json.dumps([dict(id="test", title="title", guide="guide", evidence="basis",
                                         cards=cards)]), encoding="utf8")
        self.enterContext(patch.object(course, "COURSE", path))

    def start(self, review=False):
        return coach.august_start(coach.AugustStart(unit="test", review=review))

    def submit(self, data, picks):
        return coach.submit(coach.Submit(token=data["token"], picks=picks))

    def test_course_content_is_distinct_and_contains_no_game_logs(self):
        deck = json.loads(course.COURSE.read_text(encoding="utf-8-sig"))
        self.assertEqual(len({u["id"] for u in deck}), 6)
        self.assertTrue(all(len(u["cards"]) == 6 for u in deck))
        cards = [c for u in deck for c in u["cards"]]
        self.assertEqual(len({(c["source"], c["round_idx"]) for c in cards}), 36)
        self.assertEqual(len({c["board_hash"] for c in cards}), 36)
        self.assertEqual(sum(c["actual_label"] == c["best_label"] for c in cards), 7)
        for c in cards:
            self.assertEqual(set(c), {"board_hash", "source", "pov", "round_idx", "ev_idx",
                                      "actual_idx", "best_label", "actual_label", "explain", "tip"})
            self.assertGreater(len(c["explain"]), 48)
            self.assertTrue(c["tip"])

    def test_catalog_blind_grade_rotate_retry_and_isolation(self):
        self.mock_deck()
        first = self.start()
        for forbidden in ("board_hash", "actual_label", "best_label", "annotated", "takeaway",
                          "is_actual", "secret", "private", "q_diff", "action_idx", "replay", "diagnoses"):
            self.assertNotIn(forbidden, str(first) + str(coach.august_catalog()))
        self.assertEqual(coach.august_catalog()["units"][0]["done"], 0)
        self.assertEqual(self.start()["questions"], first["questions"])
        result = self.submit(first, [1, 0, 2])
        self.assertEqual([x["grade"] for x in result["results"]], ["bad", "mid", "ok"])
        self.assertEqual(result["results"][0]["lesson"]["actual"], "A")
        self.assertEqual(result["results"][0]["lesson"]["best"], "C")
        self.assertIn("重复", result["results"][1]["lesson"]["feedback"])
        self.assertEqual(result, self.submit(first, [1, 0, 2]))
        with self.assertRaises(HTTPException):
            self.submit(first, [2, 2, 2])
        second = self.start()
        self.assertEqual([q["board"]["honba"] for q in second["questions"]], [3, 4, 5])
        self.submit(second, [2]*3)
        self.assertEqual(coach.august_catalog()["units"][0]["bad"], 2)
        redo = self.start(review=True)
        self.assertEqual([q["board"]["honba"] for q in redo["questions"]], [0, 1])
        self.submit(redo, [2, 2])
        self.assertEqual(coach.august_catalog()["units"][0]["good"], 6)
        with self.assertRaises(HTTPException):
            self.start(review=True)
        self.assertEqual([q["board"]["honba"] for q in self.start()["questions"]], [2, 3, 4])
        self.assertEqual(records.stats(), [])
        self.assertEqual(records.seen(), set())
        self.assertEqual(records.due(course.SCOPE), [])

    def test_wrong_player_seat_or_model_cannot_supply_a_question(self):
        self.mock_deck()
        for key, value in [("pov_seat", 3), ("pov_name", "other"), ("model_tag", "old"),
                           ("ms_uuid", "changed"), ("score_version", "old")]:
            with patch.dict(self.entry, {key: value}), self.assertRaises(HTTPException):
                self.start()

    def test_stale_position_or_annotation_never_replaces_live_ranking(self):
        self.mock_deck()
        for key, value in [("board_hash", "changed"), ("best_label", "A"), ("actual_label", "C")]:
            unit, selected = course.select("test", False)
            selected[0][-1][key] = value
            with patch.object(course, "select", return_value=(unit, selected)), self.assertRaises(HTTPException):
                self.start()
        self.assertFalse(coach._sessions)
