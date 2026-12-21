"""Exercise personal review routes with local fixtures and no model process or network."""
from collections import OrderedDict
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from pydantic import ValidationError

import paipu_store as store
import server
import study_progress
from mahjong_engine import riichienv_action_to_idx
from puzzle_gen import PuzzleBank


def record():
    # South can pon or pass after East's first discard. No other action is legal.
    row = [[0, 0, 0], [25000] * 4, [21], []]
    hands = [
        [11, 12, 13, 14, 15, 16, 31, 32, 33, 24, 26, 41, 41],
        [11, 11, 11, 12, 13, 14, 16, 31, 32, 33, 24, 44, 44],
        [17, 18, 19, 21, 22, 23, 25, 26, 27, 29, 47, 46, 46],
        [17, 18, 19, 21, 22, 23, 25, 26, 27, 29, 47, 47, 46],
    ]
    for i, hand in enumerate(hands):
        row.extend([hand, [44] if i == 0 else [], [60] if i == 0 else []])
    row.append(["流局", [0] * 4])
    return dict(name=list("ABCD"), dojo_majsoul={"seat": 1, "seat_detected": True},
                log=[row], rule=dict(disp="玉の間東喰赤"))


def choices(state, seat, difficulty, legal):
    assert seat == 1 and {riichienv_action_to_idx(a) for a in legal} == {41, 45}
    return dict(candidates=[
        dict(idx=41, q=0.0, prob=90.0, label="碰 北 (NN)",
             mjai=dict(type="pon", actor=1, target=0, pai="N", consumed=["N", "N"])),
        dict(idx=45, q=-2.0, prob=10.0, label="跳过", mjai=dict(type="none")),
    ])


class StudyApiTests(unittest.TestCase):
    def setUp(self):
        # These fixtures assert native Miai grades and mock only Miai.
        # Keep their results deterministic on machines with Mikiri installed.

        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(
            store, REPLAYS_DIR=self.root, INDEX_PATH=self.root / "index.json",
            SUBDIRS={key: self.root / key for key in store.SUBDIRS}))
        self.enterContext(patch.object(study_progress, "_tokens", OrderedDict()))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.progress = self.root / "study_progress.json"
        self.bad = dict(round_idx=1, ev_idx=3, label="东1局", turn=1, actual="跳过", best="碰 北 (NN)",
                        actual_idx=45, kind="pass", topic="call", avoid_four=False, q_loss=2.0)
        self.seat = dict(seat=1, by_topic={"call": dict(decisions=1, bad_count=1)}, bads=[self.bad])
        self.entry = dict(id="local-study", category="majsoul", source="majsoul", ruleset="mjsoul",
                          game_mode="4p-red-east", score_version=server.SCORE_VERSION,
                          ledger_version=server.LEDGER_VERSION, model_tag=server.MiaiModel.tag,
                          pov_seat=1, rel_path="test.json", seats=[dict(deepcopy(self.seat), seat=0), self.seat])
        self.raw = self.root / self.entry["rel_path"]
        self.raw.write_bytes(json.dumps(record()).encode())
        self.save()
        self.key = study_progress.key_for(self.entry, 1, self.bad)
        # Keep the real action reconstruction and puzzle builder. Only inference
        # and background queue submission are replaced.
        bank = PuzzleBank.__new__(PuzzleBank)
        bank.start_worker = Mock()
        bank.model = SimpleNamespace(tag=server.MiaiModel.tag, evaluate_state=choices)
        bank._store_job_meta = Mock()
        bank._enqueue_analysis = lambda puzzle, *args, **kwargs: puzzle
        self.bank = self.enterContext(patch.object(server, "get_puzzle_bank", return_value=bank))

    def save(self):
        store._save_index_unlocked([self.entry])

    def load(self, key=None):
        return server.api_study_load(server.StudyLoadReq(entry_id=self.entry["id"], key=key or self.key))

    def answer(self, token, idx=41, **kwargs):
        return server.api_study_answer(server.StudyAnswerReq(
            entry_id=self.entry["id"], token=token, action_idx=idx, **kwargs))

    def error(self, status, function, *args):
        with self.assertRaises(server.HTTPException) as caught:
            function(*args)
        self.assertEqual(caught.exception.status_code, status)

    def test_old_data_unrelated_sources_and_other_seats_never_supply_questions(self):
        for attr, value in (("category", "puzzle"), ("source", "dojo"), ("source", "tenhou"),
                            ("ruleset", "tenhou"), ("score_version", "old"),
                            ("ledger_version", "old"), ("model_tag", "old")):
            self.assertEqual(list(server._study_items(dict(self.entry, **{attr: value}))), [])
        other_key = study_progress.key_for(self.entry, 0, self.bad)
        self.assertEqual(list(server._study_items(self.entry)), [(self.key, self.bad)])
        self.error(409, self.load, other_key)
        for field in ("topic", "ev_idx", "round_idx"):
            original = self.bad.pop(field)
            self.assertEqual(list(server._study_items(self.entry)), [])
            self.bad[field] = original
        del self.seat["by_topic"]
        self.assertEqual(list(server._study_items(self.entry)), [])
        self.bank.assert_not_called()

    def test_listing_annotates_default_seat_without_writing_to_archive(self):
        initial = store.INDEX_PATH.read_bytes()
        listed = server.api_paipu_list(study=True)
        first, default = listed["entries"][0]["seats"]
        self.assertNotIn("study_key", first["bads"][0])
        self.assertEqual(default["bads"][0]["study_key"], self.key)
        self.assertNotIn("study_rows", server.api_paipu_list())
        self.assertEqual(listed["study_rows"], {})
        self.assertEqual(store.INDEX_PATH.read_bytes(), initial)

    def test_malformed_questions_do_not_break_listing_of_other_items(self):
        self.entry["seats"].insert(0, None)
        self.seat["bads"].extend([
            None, {}, dict(self.bad, ev_idx=True), dict(self.bad, round_idx=-1),
            dict(self.bad, topic="invalid"), dict(self.bad, actual=""), dict(self.bad, best=None),
            dict(self.bad, topic=[]), dict(self.bad, topic={}), dict(self.bad, q_loss=0.99),
        ])
        self.save()
        server.api_paipu_list(study=True)
        self.assertEqual(list(server._study_items(self.entry)), [(self.key, self.bad)])
        self.seat["bads"] = None
        self.assertEqual(list(server._study_items(self.entry)), [])
        self.entry["seats"] = None
        self.assertEqual(list(server._study_items(self.entry)), [])

    def test_two_choice_puzzle_and_answer_follow_event_key_after_reorder(self):
        self.seat["bads"].insert(0, dict(self.bad, round_idx=2, ev_idx=15))
        self.save()
        puzzle = self.load()
        self.assertEqual(puzzle["mode"], "free")
        self.assertEqual(puzzle["replay"]["ruleset"], "mjsoul")
        self.assertEqual(puzzle["replay"]["game_mode"], "4p-red-east")
        self.assertEqual([a["action_idx"] for a in puzzle["all_legal"]], [41, 45])
        self.assertEqual([a["is_actual"] for a in puzzle["all_legal"]], [False, True])
        self.seat["bads"].reverse()
        self.save()
        token = puzzle["study_token"]
        response = self.answer(token)
        self.assertTrue(response["changed"])
        self.assertEqual(response["row"]["verdict"], "ok")
        retry = self.answer(token, 45)
        self.assertFalse(retry["changed"])
        self.assertEqual(retry["row"], response["row"])
        self.assertEqual(server.api_paipu_list(study=True)["study_rows"], {self.key: response["row"]})
        self.error(409, self.load)

    def test_invalid_action_or_expired_token_cannot_change_progress(self):
        token = self.load()["study_token"]
        self.error(409, self.answer, token, 43)
        self.error(409, self.answer, token, None)
        self.error(409, self.answer, "unknown")
        with self.assertRaises(ValidationError):
            self.answer(token, True)
        self.assertFalse(self.progress.exists())
        row = self.answer(token, None, assisted=True)["row"]
        self.assertEqual((row["verdict"], row["assisted"], row["attempts"]), ("assisted", 1, 0))

    def test_changed_recommendation_or_removed_mistake_rejects_old_token(self):
        token = self.load()["study_token"]
        self.bad["q_loss"] += 1e-7
        self.assertEqual(study_progress.key_for(self.entry, 1, self.bad), self.key)
        self.bad["best"] = "新首选"
        self.save()
        self.error(409, self.load)
        self.error(409, self.answer, token)
        self.seat["bads"].clear()
        self.save()
        self.error(409, self.answer, token)
        self.assertFalse(self.progress.exists())

    def test_new_scoring_version_or_revised_cut_invalidates_old_token(self):
        token = self.load()["study_token"]
        self.entry["score_version"] = "different"
        self.save()
        self.error(409, self.answer, token)
        self.entry["score_version"] = server.SCORE_VERSION
        earlier = dict(self.bad, kind="dahai", actual="切 北", actual_idx=30, actual_tsumogiri=False)
        later = dict(earlier, actual_tsumogiri=True)
        self.assertNotEqual(study_progress.key_for(self.entry, 1, earlier),
                            study_progress.key_for(self.entry, 1, later))
        self.assertFalse(self.progress.exists())

    def test_skipping_a_recommended_call_is_scored_using_server_candidates(self):
        token = self.load()["study_token"]
        answer = self.answer(token, 45)
        self.assertEqual(answer["row"]["verdict"], "bad")
        self.assertEqual((answer["row"]["attempts"], answer["row"]["misses"]), (1, 1))

    def test_token_rejects_a_replaced_source_with_identical_index(self):
        token = self.load()["study_token"]
        original = self.raw.read_bytes()
        self.raw.write_bytes(original + b" ")
        self.error(409, self.answer, token)
        self.assertFalse(self.progress.exists())
        self.assertTrue(self.answer(self.load()["study_token"])["changed"])

    def test_midnight_between_resolution_and_commit_cannot_advance_or_reset_streak(self):
        today = date.today()
        with patch.object(study_progress, "_today", return_value=today - timedelta(days=1)):
            study_progress.record(self.key, "ok")
        first, late = (self.load()["study_token"] for _ in range(2))
        result = self.answer(first)
        self.assertEqual(result["row"]["streak"], 2)
        before = self.progress.read_bytes()
        with patch.object(study_progress, "_today", side_effect=[today, today+timedelta(days=1)]):
            self.error(409, self.answer, late, 45)
        self.assertEqual(before, self.progress.read_bytes())

    def test_load_checks_current_best_and_mistake_grade(self):
        self.bad["best"] = "跳过"
        self.save()
        self.error(409, self.load, study_progress.key_for(self.entry, 1, self.bad))
        self.bad["best"] = "碰 北 (NN)"
        self.save()

        def too_close(*args, **kw):
            result = choices(*args, **kw)
            result["candidates"][1]["q"] = -0.99
            return result

        with patch.object(self.bank.return_value.model, "evaluate_state", side_effect=too_close):
            self.error(409, self.load)
        self.assertFalse(self.progress.exists())

    def test_disappearing_file_blocks_new_questions_and_existing_tokens(self):
        token = self.load()["study_token"]
        self.raw.unlink()
        self.error(404, self.load)
        self.error(404, self.answer, token)
        self.assertFalse(self.progress.exists())

    def test_broken_file_or_different_engine_cannot_be_used_for_a_question(self):
        self.raw.write_bytes(b"{")
        self.error(409, self.load)
        other = record()
        del other["dojo_majsoul"]
        other["rule"] = dict(disp="四人東風喰赤")
        self.raw.write_bytes(json.dumps(other).encode())
        self.error(409, self.load)
        self.bank.assert_not_called()

    def test_progress_parse_or_write_errors_never_replace_existing_data(self):
        token = self.load()["study_token"]
        self.progress.write_bytes(b"broken")
        self.assertIn("study_error", server.api_paipu_list(study=True))
        self.error(503, self.load)
        self.error(503, self.answer, token)
        self.assertEqual(self.progress.read_bytes(), b"broken")
        self.progress.write_bytes(b"{}")
        with patch.object(study_progress, "record", side_effect=OSError("disk full")):
            self.error(503, self.answer, token)
        self.assertEqual(self.progress.read_bytes(), b"{}")

    def test_actual_label_must_still_match_reconstructed_move(self):
        self.bad["actual"] = "碰 北 (NN)"
        self.save()
        self.error(409, self.load, study_progress.key_for(self.entry, 1, self.bad))
        self.assertFalse(self.progress.exists())


if __name__ == "__main__":
    unittest.main()
