"""Daily practice uses a local ledger, independent of the web session."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import paipu_store
from mahjong_engine import Q_BAD_MIN, Q_BEST_MAX
import study_progress as study


ENTRY = dict(id="ms_example", model_tag="2612", score_version="v2",
             ledger_version="ledger-v2", pov_name="private player", created_at=1)
BAD = dict(round_idx=2, ev_idx=19, actual_idx=41, actual="碰赤五", best="跳过",
           kind="pon", q_loss=1.4)


def fixture():
    # The ranked subset omits a legal action, including a second pon variant.
    return {"mode": "free", "ranked": [{"action_idx": 45}], "all_legal": [
        {"action_idx": 41, "action_slot": 41, "q": -Q_BAD_MIN, "q_diff": 0},
        {"action_idx": 45, "q": 0},
        {"action_idx": 200, "action_slot": 41, "q": -Q_BEST_MAX},
        {"action_idx": 0, "q": -Q_BEST_MAX + 1e-7},
        {"action_idx": 132, "q": -Q_BAD_MIN + 1e-7},
    ]}


class StudyTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.path = Path(tmp) / "replays" / "study_progress.json"
        self.enterContext(patch.object(paipu_store, "REPLAYS_DIR", self.path.parent))
        self.enterContext(patch.object(study, "_tokens", OrderedDict()))
        self.day = date(2026, 12, 31)
        self.enterContext(patch.object(study, "_today", lambda: self.day))
        self.key = study.key_for(ENTRY, 2, BAD)

    def test_identity_does_not_follow_owner_display_order_or_latest_loss(self):
        self.assertRegex(self.key, r"^[0-9a-f]{64}$")
        self.assertEqual(self.key, study.key_for(dict(ENTRY, pov_name="another", created_at=23), 2,
                                                 dict(BAD, q_loss=1.9, index=5, turn=3)))
        self.assertNotEqual(self.key, study.key_for(ENTRY, 0, BAD))
        for field in ("id", "model_tag", "score_version", "ledger_version"):
            self.assertNotEqual(self.key, study.key_for(dict(ENTRY, **{field: "changed"}), 2, BAD))
        for field in ("round_idx", "ev_idx", "actual_idx", "actual", "best"):
            self.assertNotEqual(self.key, study.key_for(ENTRY, 2, dict(BAD, **{field: 0})))
        variants = {study.key_for(ENTRY, 2, dict(BAD, actual_tsumogiri=t)) for t in (None, True, False)}
        self.assertEqual(len(variants), 3)
        for field in ("round_idx", "ev_idx", "actual_idx"):
            for invalid in (True, None, -1, "0"):
                with self.assertRaises(ValueError):
                    study.key_for(ENTRY, 2, dict(BAD, **{field: invalid}))
        for seat in (True, -1, 4, None):
            with self.assertRaises(ValueError):
                study.key_for(ENTRY, seat, BAD)

    def test_interval_cap_then_mid_and_bad_reset(self):
        for i, interval in enumerate((1, 3, 7, 14, 30, 30), 1):
            row, changed = study.record(self.key, "ok")
            self.assertTrue(changed)
            self.assertEqual(row["last"], self.day.isoformat())
            self.day += timedelta(days=interval)
            self.assertEqual(row["due"], self.day.isoformat())
            self.assertEqual((row["streak"], row["attempts"], row["good"]), (i, i, i))
        for verdict, streak in (("mid", 0), ("ok", 1), ("bad", 0)):
            row, changed = study.record(self.key, verdict)
            self.assertTrue(changed)
            self.assertEqual(row["streak"], streak)
            self.day += timedelta(days=1)
            self.assertEqual(row["due"], self.day.isoformat())
        self.assertEqual((row["good"], row["misses"], row["attempts"]), (7, 2, 9))
        self.assertEqual(study.read_all(), {self.key: row})

    def test_assistance_counts_once_and_never_leaks_identity_or_token(self):
        self.assertEqual(study.read_all(), {})
        study.record(self.key, "ok")
        self.day += timedelta(days=1)
        token = study.mint(self.key, fixture())
        row, changed = study.record(*study.resolve(token, None, True))
        self.assertTrue(changed)
        self.assertEqual(row, dict(last="2027-01-01", due="2027-01-02", verdict="assisted",
                                   streak=1, good=1, attempts=1, misses=0, assisted=1))
        # Issuing a new token or changing the submitted choice can't bypass the daily limit.
        with patch.object(study, "_save", side_effect=AssertionError("unexpected write")):
            for choice, assisted in ((0, False), (41, False), (45, True)):
                resolved = study.resolve(study.mint(self.key, fixture()), choice, assisted)
                self.assertEqual(study.record(*resolved), (row, False))
        raw = self.path.read_text(encoding="utf-8")
        for sensitive in (ENTRY["id"], ENTRY["pov_name"], BAD["actual"], token):
            self.assertNotIn(sensitive, raw)
        row["good"] = 999
        self.assertEqual(study.read_all()[self.key]["good"], 1)
        self.day += timedelta(days=1)
        row, _ = study.record(self.key, "ok")
        self.assertEqual((row["streak"], row["due"]), (2, "2027-01-05"))

    def test_concurrent_duplicate_and_different_questions(self):
        keys = [study.key_for(ENTRY, 2, dict(BAD, ev_idx=i)) for i in range(8)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda k: study.record(k, "ok"), keys * 4))
        self.assertEqual(sum(changed for _, changed in results), len(keys))
        rows = study.read_all()
        self.assertEqual(set(rows), set(keys))
        self.assertTrue(all(r["attempts"] == 1 for r in rows.values()))

    def test_invalid_input_or_clock_rollback_does_not_change_file(self):
        for key, verdict in (("not a digest", "ok"), (self.key, "perfect"), (None, "bad")):
            with self.assertRaises(ValueError):
                study.record(key, verdict)
        self.assertFalse(self.path.exists())
        row, _ = study.record(self.key, "assisted")
        self.day -= timedelta(days=1)
        with self.assertRaises(ValueError):
            study.record(self.key, "bad")
        self.assertEqual(study.read_all(), {self.key: row})

    def test_early_attempt_cannot_reset_a_streak_before_the_due_date(self):
        study.record(self.key, "ok")
        self.day += timedelta(days=1)
        row, _ = study.record(self.key, "ok")
        self.day += timedelta(days=1)
        with self.assertRaises(study.StaleQuestion):
            study.record(self.key, "assisted")
        self.assertEqual(study.read_all(), {self.key: row})

    def test_bad_ledger_cannot_be_overwritten_by_an_unrelated_answer(self):
        row, _ = study.record(self.key, "ok")
        other = study.key_for(ENTRY, 1, BAD)
        bad = ["", "[]", "{", "["*3000, '{"x":{}}', json.dumps({self.key: None}),
               '{"%s":null,"%s":%s}' % (self.key, self.key, json.dumps(row))]
        for delta in (dict(good=True), dict(attempts=2), dict(streak=-1), dict(due="2026-02-30"),
                      dict(due="2027-01-03"), dict(last="20261231"), dict(verdict="unknown")):
            bad.append(json.dumps({self.key: dict(row, **delta)}))
        for text in bad:
            self.path.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                study.read_all()
            with self.assertRaises(ValueError):
                study.record(other, "ok")
            self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_failed_durable_write_keeps_old_file_for_retry(self):
        previous, _ = study.record(self.key, "ok")
        self.day += timedelta(days=1)
        for operation in ("fsync", "replace"):
            with patch.object(study.os, operation, side_effect=OSError("write failed")):
                with self.assertRaises(OSError):
                    study.record(self.key, "bad")
            self.assertEqual(study.read_all(), {self.key: previous})
            self.assertFalse(list(self.path.parent.glob("*.tmp")))
        self.assertTrue(study.record(self.key, "bad")[1])

    def test_token_uses_all_concrete_actions_and_original_unrounded_gaps(self):
        puzzle = fixture()
        token = study.mint(self.key, puzzle)
        puzzle["all_legal"][0]["q"] = 100
        for idx, verdict in ((45, "ok"), (0, "ok"), (200, "mid"), (132, "mid"), (41, "bad")):
            self.assertEqual(study.resolve(token, idx, False), (self.key, verdict))
        for choice in (False, "0", 41.0, 999, [], None):
            with self.assertRaises(ValueError):
                study.resolve(token, choice, False)
        with self.assertRaises(ValueError):
            study.resolve(token, 999, True)
        with self.assertRaises(ValueError):
            study.resolve(token, 0, "false")
        self.assertFalse(self.path.exists())

    def test_tokens_are_random_bounded_and_expire(self):
        with patch.object(study, "_TOKEN_LIMIT", 2), patch.object(study.time, "monotonic") as clock:
            clock.return_value = 100
            a, b, c = (study.mint(self.key, fixture()) for _ in range(3))
            self.assertEqual(len({a, b, c}), 3)
            for token in (a, b + "x", None, []):
                with self.assertRaises(ValueError):
                    study.resolve(token, 0, False)
            self.assertEqual(study.resolve(b, 0, False), (self.key, "ok"))
            clock.return_value += study._TOKEN_TTL
            with self.assertRaises(ValueError):
                study.resolve(b, None, True)
            d = study.mint(self.key, fixture())
            self.day += timedelta(days=1)
            with self.assertRaises(ValueError):
                study.resolve(d, 0, False)

    def test_bad_candidates_never_receive_a_token(self):
        for patch_option in (dict(action_idx=0), dict(action_idx=True), dict(q=float("nan")),
                             dict(q="1"), dict(q=float("-inf"))):
            puzzle = fixture()
            puzzle["all_legal"][0].update(patch_option)
            with self.assertRaises(ValueError):
                study.mint(self.key, puzzle)
        for puzzle in ({}, {"all_legal": []}, dict(fixture(), mode="single")):
            with self.assertRaises(ValueError):
                study.mint(self.key, puzzle)


if __name__ == "__main__":
    unittest.main()
