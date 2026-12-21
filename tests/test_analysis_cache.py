"""Read-only warm paths and POV-safe, atomic Miai ledgers."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import analysis_cache as cache
import coach
import paipu_store
import review_paipu


def _fixture():
    # The table is viewed by seat 1. We never need other players' tiles.
    hand = "1m 1m 2m 3m 4m 5m 6m 7m 8m 9m 2p 3p 4p".split()
    scores = [32000, 19000, 31000, 18000]
    start = dict(type="start_kyoku", kyoku=4, bakaze="S", scores=scores, kyotaku=1,
                 tehais=[["private"], hand, [], []])
    events = [
        start, dict(type="tsumo", actor=1, pai="9p"),
        dict(type="dahai", actor=1, pai="9p"), dict(type="reach", actor=2),
        dict(type="dahai", actor=2, pai="1p"), dict(type="reach_accepted", actor=2),
        dict(type="pon", actor=3), dict(type="kakan", actor=3),
        dict(type="ankan", actor=0), dict(type="chi", actor=3),
        dict(type="tsumo", actor=1, pai="9p"), dict(type="dahai", actor=1, pai="1m"),
        dict(type="hora", actor=2, target=1), dict(type="hora", actor=3, target=1),
    ]
    rd = dict(idx=0, label="南4局", oya=3, chang=1, ju=3, ben=0, scores_start=scores,
              deltas=[0, -8000, 5000, 4000], events=events, paishan=["private"])
    game = dict(ruleset="mjsoul", game_mode="4p-red-half", rounds=[rd])
    good = dict(round_idx=0, ev_idx=2, turn=1, topic="discard", kind="dahai", avoid_four=True,
                actual_idx=17, actual_label="9p", best_idx=17, best_label="9p", q_loss=0.0,
                is_bad=False, is_match=True, is_best=True, metadata="private")
    react = dict(good, ev_idx=5, topic="call", kind="pass", actual_idx=45, actual_label="pass",
                 best_idx=45, best_label="pass")
    bad = dict(good, ev_idx=11, turn=2, actual_idx=0, actual_label="1m", actual_tsumogiri=False,
               is_bad=True, is_match=False, is_best=False, topic="pressure", q_loss=cache.Q_BAD_MIN)
    indexed = dict(round_idx=0, ev_idx=11, actual_idx=0, actual="1m", best="9p",
                   actual_tsumogiri=False)
    seat = dict(seat=1, name="private", decisions=3, bads=[indexed])
    entry = dict(id="first", category="majsoul", source="majsoul", ruleset="mjsoul",
                 model_tag=cache.MiaiModel.tag, score_version=cache.SCORE_VERSION,
                 ledger_version=cache.LEDGER_VERSION, pov_seat=1, game_mode=game["game_mode"],
                 seats=[seat], rel_path="first.json")
    return entry, game, [good, react, bad]


class AnalysisCache(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(paipu_store, "REPLAYS_DIR", self.root))
        self.enterContext(patch.object(coach, "_profiles", OrderedDict()))
        self.entry, self.game, self.rows = _fixture()
        self.raw = b"first"
        self.path = self.root / self.entry["rel_path"]
        self.path.write_bytes(self.raw)
        self.file = self.root / cache._FILE

    def supplied(self):
        with patch.object(cache.MiaiModel, "get", side_effect=AssertionError("second inference")):
            return cache.analyze(self.entry, self.raw, game=self.game, decisions=self.rows)

    def test_context_precedes_each_action_and_settlement_is_separate(self):
        data = self.supplied()
        self.assertEqual(data, cache.get(self.entry, self.raw))
        self.assertNotIn("private", json.dumps(data))
        self.assertNotIn("paishan", json.dumps(data))
        before, react, last = data["decisions"]
        self.assertEqual(react["shanten"], 0)
        self.assertEqual(before["melds"], [0, 0, 0, 0])
        self.assertEqual(react["riichi"], [False] * 4)
        self.assertEqual(react["scores"][2], 31000)
        self.assertEqual(last["riichi"], [False, False, True, False])
        self.assertEqual(last["scores"][2], 30000)
        self.assertEqual(last["melds"], [0, 0, 0, 2])
        self.assertFalse(last["actual_tsumogiri"])
        self.assertNotIn("deltas", last)
        frame, = data["rounds"]
        self.assertEqual((frame["chang"], frame["ju"], frame["ben"], frame["kyotaku"]), (1, 3, 0, 1))
        self.assertTrue(frame["dealt_in"] and frame["to_open"] and frame["to_riichi"])
        self.assertFalse(frame["won"] or frame["opened"] or frame["reached"])

    def test_file_changed_same_size_and_date_or_changed_archive_invalidates(self):
        data = self.supplied()
        for altered in (dict(self.entry, score_version="old"), dict(self.entry, ledger_version="old"),
                        dict(self.entry, model_tag="old"), dict(self.entry, id="other"),
                        dict(self.entry, pov_seat=2, seats=[dict(self.entry["seats"][0], seat=2)]),
                        dict(self.entry, seats=[dict(self.entry["seats"][0], decisions=100)])):
            self.assertIsNone(cache.get(altered, self.raw))
        with patch.object(cache, "VERSION", "next"):
            self.assertIsNone(cache.get(self.entry, self.raw))
        self.assertEqual(data, cache.get(dict(self.entry, start_time=123), self.raw))
        missing = dict(self.entry, id="missing", rel_path="absent")
        unsafe = dict(self.entry, id="unsafe", rel_path="../first.json")
        self.assertEqual(cache.get_many([missing, unsafe, self.entry]), {"first": data})
        stamp = self.path.stat().st_mtime_ns
        self.path.write_bytes(b"other")
        os.utime(self.path, ns=(stamp, stamp))
        self.assertEqual(cache.get_many([self.entry]), {})
        updated = cache.analyze(self.entry, b"other", game=self.game, decisions=self.rows)
        self.assertNotEqual(data["digest"], updated["digest"])
        self.assertIsNone(cache.get(self.entry, self.raw))
        self.assertEqual(cache.get_many([self.entry]), {"first": updated})

    def test_corrupt_blob_is_a_miss_and_repaired_on_reanalysis(self):
        self.assertIsNone(cache.get(self.entry, self.raw))
        self.assertFalse(self.file.exists())
        data = self.supplied()
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE analysis SET content=x'010203'")
        self.assertIsNone(cache.get(self.entry, self.raw))
        self.assertEqual(data, self.supplied())
        self.assertEqual(data, cache.get(self.entry, self.raw))
        self.assertTrue(cache.forget(self.entry["id"]))
        self.assertFalse(cache.forget(self.entry["id"]))
        self.assertIsNone(cache.get(self.entry, self.raw))

    def test_incomplete_or_stale_decisions_never_publish(self):
        for bad in (dict(ev_idx=20), dict(round_idx=2), dict(ev_idx=5), dict(q_loss=float("nan")),
                    dict(is_match=True), dict(actual_tsumogiri=True), dict(actual_idx=22)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cache.analyze(self.entry, self.raw, game=self.game,
                              decisions=[*self.rows[:2], dict(self.rows[-1], **bad)])
        with self.assertRaises(ValueError):
            cache.analyze(self.entry, self.raw, game=self.game, decisions=self.rows[:-1])
        self.assertFalse(self.file.exists())

    def test_cancel_between_hands_then_resume_no_duplicate_concurrent_inference(self):
        game = deepcopy(self.game)
        game["rounds"].append(dict(game["rounds"][0], idx=1))
        with patch.object(review_paipu, "_round_decisions", return_value={1: self.rows}) as calculate:
            with self.assertRaises(cache.Cancelled):
                cache.analyze(self.entry, self.raw, object(), game=game,
                              cancel=lambda: calculate.call_count > 0)
            self.assertEqual(calculate.call_count, 1)
            self.assertIsNone(cache.get(self.entry, self.raw))
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: cache.analyze(self.entry, self.raw,
                                                                 object(), game=self.game), range(4)))
            self.assertEqual(calculate.call_count, 2)
            self.assertTrue(all(result == results[0] for result in results))

    def test_200_diagnoses_survive_eviction_and_restart_live_progress_is_fresh(self):
        bank = SimpleNamespace(model=object())
        why = dict(code="pressure_multi", label="多家威胁", topic="pressure",
                   gap=cache.Q_BAD_MIN, grade="bad")
        entries = [dict(self.entry, id=str(i), rel_path=f"{i}.json") for i in range(200)]
        seat = self.entry["seats"][0]
        result = {}
        with patch.object(coach, "load_paipu_bytes", return_value=self.game), \
             patch.object(coach, "_actual", return_value=0), \
             patch.object(coach, "_position", return_value={}) as position, \
             patch.object(coach.move_diagnosis, "diagnose", return_value=why), \
             patch.object(review_paipu, "load_paipu_bytes", return_value=self.game), \
             patch.object(review_paipu, "_round_decisions", return_value={1: self.rows}) as model:
            for e in entries:
                raw = e["id"].encode()
                (self.root / e["rel_path"]).write_bytes(raw)
                result[e["id"]] = coach._profile(bank, e, raw, seat)
            self.assertEqual(model.call_count, 200)
            self.assertEqual(position.call_count, 200)
            self.assertLess(len(coach._profiles), 200)
            coach._profiles.clear()
            for e in entries:
                self.assertEqual(result[e["id"]], coach._profile(bank, e, e["id"].encode(), seat))
            self.assertEqual(model.call_count, 200)
            self.assertEqual(position.call_count, 200)
        req = coach.Profiles(entry_ids=[*result, "missing", "5"])
        with patch.object(paipu_store, "list_entries", return_value=entries) as index, \
             patch.object(coach.records, "stats", return_value=[{"n": 42}]), \
             patch.object(coach.records, "due", return_value=[{"key": "today"}]), \
             patch.object(coach, "_building", side_effect=AssertionError("model lock acquired")):
            ready = coach.profiles(req)["profiles"]
            index.assert_called_once_with("majsoul")
            self.assertEqual(len(ready), 200)
            for row in ready:
                self.assertEqual(row["stats"], [{"n": 42}])
                self.assertEqual(row["due"], [{"key": "today"}])
                self.assertEqual(row["late"], 3)
                self.assertEqual(row["late_hands"], 1)
                self.assertEqual(row["items"], result[row["entry_id"]][0]["items"])
            self.assertTrue(cache.forget("0"))
            self.assertEqual(len(coach.profiles(req)["profiles"]), 199)
            with patch.object(cache, "DIAGNOSIS", "new"):
                self.assertEqual(coach.profiles(req)["profiles"], [])
                self.assertIsNotNone(cache.get(entries[1], b"1"))


if __name__ == "__main__":
    unittest.main()
