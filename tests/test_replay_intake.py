"""Offline replay-intake integration with synthetic catalogs, logs and Miai rows only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
import csv
import gzip
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException

import analysis_cache
import paipu_store
import replay_intake as intake
import study_catalog


PLAYER = 987654321
MODE = "4p-red-half"
DATE = "2026-09-01"
START = 1788220800  # 2026-09-01 00:00 UTC
SCORES = [23000, 24000, 25000, 28000]


def _uid(n):
    return f"260901-aabbccdd-1111-2222-3333-{n:012x}"


def _slot(n):
    return dict(uuid=_uid(n), start_time=START - n * 3600, seat=1, scores=SCORES[:])


def _entry(n, **kw):
    row = dict(id=f"local-{n}", ms_uuid=_uid(n), source="majsoul", category="majsoul",
               ruleset="mjsoul", pov_seat=1, account_key=paipu_store.account_key(PLAYER),
               game_mode=MODE, room_id=12, seat_detected=True, start_time=_slot(n)["start_time"],
               seats=[dict(seat=i, score=v) for i, v in enumerate(SCORES)])
    return {**row, **kw}


def _native(n=0):
    head = dict(uuid=_uid(n), accountId=PLAYER, roomName="玉之间 · 半庄",
                config=dict(meta=dict(modeId=12)), startTime=_slot(n)["start_time"],
                players=[dict(seat=i, accountId=x) for i, x in enumerate([41, PLAYER, 43, 44])],
                finalResults=[dict(seat=i, partPoint1=x) for i, x in enumerate(SCORES)])
    hand = "1m 2m 3m 4m 5m 7m 9m 1p 2p 3p 4p 1s 2s".split()
    moves = [dict(type="RecordNoTile", data=dict(scores=[dict(deltaScores=[s-25000 for s in SCORES])]))]
    rd = dict(index=1, scoresStart=[25000]*4, initialHands=[hand]*4, events=moves)
    return dict(head=head, rounds=[rd], roundCount=1)


def _converted(n=0):
    hand = [[0, 0, 0], [25000] * 4, [18], []]
    for i in range(4):
        hand += [[11, 12, 13, 14, 15, 17, 19, 21, 22, 23, 24, 31, 32],
                 [41] if not i else [], [60] if not i else []]
    hand += [["流局", [s - 25000 for s in SCORES]]]
    return dict(log=[hand], name=list("ABCD"), rule=dict(disp="四人南"),
                ref=_uid(n) + "_a1234", private_metadata="discarded")


def _bytes(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def _ledger():
    labels = [("切 1m", True, True, False), ("切 2m", False, True, False),
              ('吃 "3m", 4m', False, False, False), ("跳过", False, False, True)]
    decisions = [
        dict(round_idx=2, turn=turn, ev_idx=5*turn, topic="call", actual_label=label,
             best_label="切 1m", is_match=match, is_best=best, is_bad=bad,
             q_loss=[0, 0.1, 0.5, 1.23456789][turn-1], shanten=1,
             melds=[0, 2, 1, 0], riichi=[True, True, False, True], scores=SCORES)
        for turn, (label, match, best, bad) in enumerate(labels, 1)]
    return dict(rounds=[dict(round_idx=2, label="南四局")], decisions=decisions, pov_seat=1, digest="0"*64)


class ReplayIntakeTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(study_catalog, "PATH", folder / "synthetic.json"))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.enterContext(patch.multiple(
            intake, _OWNER=paipu_store.account_key(PLAYER), _LOCK=threading.Lock(),
            _IMPORT=threading.Lock(), _STOP=threading.Event(),
            _THREAD=None, _JOB=dict(running=False, count=0, done=0, errors=[], current=None, paused=False)))
        self.entries = []
        self.ledgers = {}
        self.enterContext(patch.object(paipu_store, "list_entries", return_value=self.entries))
        self.enterContext(patch.object(analysis_cache, "get_many", side_effect=lambda entries: {
            e["id"]: self.ledgers[e["id"]] for e in entries if e["id"] in self.ledgers}))
        self.enterContext(patch.object(analysis_cache, "source_bytes",
                                       side_effect=lambda e: e["id"].encode()))
        self.bank = self.enterContext(patch.object(intake, "get_puzzle_bank"))
        self.bank.return_value.pause_background.side_effect = nullcontext
        self.addCleanup(intake.shutdown)
        self.doc = dict(account_id=PLAYER, room_id=12, game_mode=MODE, as_of=DATE,
                        share_ref="a123", records=[_slot(i) for i in range(3)])
        self.save(self.doc)

    def save(self, *docs):
        study_catalog.PATH.write_bytes(_bytes(docs))

    def assert_status(self, code, func, *args):
        with self.assertRaises(HTTPException) as failure:
            func(*args)
        self.assertEqual(failure.exception.status_code, code)

    def test_window_is_sorted_and_cut_before_matching_or_counting_missing_games(self):
        self.doc["records"] = [_slot(i) for i in reversed(range(202))]
        other = dict(self.doc, account_id=111)
        self.save(other, dict(self.doc, room_id=16), self.doc)
        self.entries.extend([_entry(200), _entry(199), _entry(1, converted=True, account_key=""),
                             _entry(1, id="native"), _entry(0, pov_seat=0)])
        self.ledgers["local-200"] = self.ledgers["native"] = _ledger()
        doc = intake.catalog()
        rows = doc["rows"]
        self.assertEqual([r["uuid"] for r in rows], [_uid(i) for i in range(200)])
        self.assertEqual(rows[0]["at"], "2026-09-01 08:00:00")
        self.assertTrue(rows[0]["link"].endswith(_uid(0) + "_a123"))
        self.assertEqual(rows[0]["status"], "missing")
        self.assertEqual((rows[1]["entry_id"], rows[1]["status"], rows[1]["turns"],
                          rows[1]["hands"], rows[1]["bad"]), ("native", "ready", 4, 1, 1))
        self.assertEqual((rows[-1]["index"], rows[-1]["status"]), (200, "pending"))
        self.assertNotIn(str(PLAYER), json.dumps(doc))
        self.assertNotIn("decisions", json.dumps(doc))
        self.assertEqual(intake.turns("native")["decisions"], _ledger()["decisions"])
        self.assert_status(409, intake.turns, "local-199")
        self.assert_status(404, intake.turns, "local-200")
        self.assert_status(404, intake.turns, "local-0")
        self.bank.assert_not_called()

    def test_priority_fills_missing_time_and_rank_groups_first_without_reordering_the_window(self):
        records = [_slot(i) for i in range(42)]
        for i in (1, 41):
            records[i]["scores"] = [23000, 28000, 25000, 24000]
        self.save(dict(self.doc, records=records))
        self.entries.append(_entry(0))
        rows = intake.catalog()["rows"]
        self.assertEqual([r["index"] for r in rows], list(range(1, 43)))
        self.assertNotIn("priority", rows[0])
        order = sorted(rows[1:], key=lambda r: r["priority"])
        self.assertEqual([r["priority"] for r in order], list(range(1, 42)))
        self.assertEqual([r["index"] for r in order[:3]], [2, 42, 41])

    def test_absent_corrupt_or_unrelated_catalog_never_falls_back_to_local_games(self):
        self.entries.append(_entry(0))
        for data in (b"[]", b"{invalid", _bytes([dict(self.doc, account_id=100)]),
                     _bytes([dict(self.doc, room_id=11, game_mode="4p-red-east")])):
            study_catalog.PATH.write_bytes(data)
            self.assert_status(404, intake.catalog)
            self.assert_status(404, intake.start)
            self.assertFalse(intake.status()["running"])
        self.bank.assert_not_called()

    def test_native_and_anonymous_conversion_normalized_before_import_and_deduplicated(self):
        payloads = []

        def importer(raw):
            record = json.loads(raw)
            i = len(payloads)
            payloads.append(record)
            self.entries.append(_entry(i, converted=bool(i), account_key="" if i else intake._OWNER))
            return {}

        inputs = [gzip.compress(b"\xef\xbb\xbf  " + _bytes(_native())),
                  _bytes(_converted(1)), _bytes(dict(log_id=_uid(2), split_logs=[_converted(2)]))]
        for i, raw in enumerate(inputs):
            self.assertEqual(intake.import_recent(raw, importer), dict(uuid=_uid(i), cached=False))
            self.assertEqual(intake.import_recent(raw, importer), dict(uuid=_uid(i), cached=True))
        self.assertEqual(len(payloads), 3)
        self.assertEqual(payloads[0]["uuid"], _uid(0))
        for i in (1, 2):
            self.assertNotIn("private_metadata", payloads[i])
            self.assertEqual(payloads[i]["_target_actor"], 1)
            self.assertEqual(payloads[i]["_ms_uuid"], _uid(i))
            self.assertTrue(payloads[i]["dojo_majsoul"]["seat_detected"])
        self.assertEqual([r["converted"] for r in intake.catalog()["rows"]], [False, True, True])

    def test_incomplete_untrusted_and_malformed_input_never_reaches_importer(self):
        importer = Mock()
        self.doc["records"] = [_slot(i) for i in range(201)]
        del self.doc["records"][3]["scores"]
        self.save(self.doc)
        for raw in (b"", b"[]", b"{", b"\x1f\x8btruncated", b"https://example.org",
                    b'<html>download</html>', _bytes(dict(_converted(), ref=None)),
                    _bytes(_native(200)), _bytes(_converted(200)), _bytes(_native(3))):
            with self.assertRaises(ValueError):
                intake.import_recent(raw, importer)
        importer.assert_not_called()

    def test_gzip_limit_is_applied_before_stripping_spaces_from_a_truncated_prefix(self):
        importer = Mock()
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=1) as out:
            out.write(b" " + _bytes(_native()))
            for _ in range(24):
                out.write(b" " * 1048576)
            out.write(b"unvalidated tail")
        with self.assertRaisesRegex(ValueError, "24 MiB"):
            intake.import_recent(buf.getvalue(), importer)
        importer.assert_not_called()

    def test_native_mismatches_are_rejected_before_import(self):
        importer = Mock()
        base = _native()
        head = base["head"]
        wrong = deepcopy(base)
        wrong["head"]["finalResults"][0]["partPoint1"] += 1000
        for doc in (wrong, dict(base, uuid=_uid(1)), dict(base, dojo_majsoul={}),
                    dict(base, roundCount=2), dict(base, rounds=[]),
                    dict(base, head=dict(head, accountId=41)),
                    dict(base, head=dict(head, startTime=START-1)),
                    dict(base, head=dict(head, config=dict(meta=dict(modeId=16)))),
                    dict(base, head=dict(head, roomName="金之间 · 半庄")),
                    dict(base, head=dict(head, room_name="玉の間 · 東風"))):
            with self.subTest(head=doc["head"]), self.assertRaises(ValueError):
                intake.import_recent(_bytes(doc), importer)
        importer.assert_not_called()

    def test_converted_mismatches_are_rejected_before_import(self):
        importer = Mock()
        base = _converted()
        wrong = deepcopy(base)
        # Even with identical POV points, the other seats must agree.
        wrong["log"][0][-1][1] = [0, -1000, -2000, 3000]
        for doc in (wrong, dict(base, _ms_uuid=_uid(1)), dict(base, _target_actor=3),
                    dict(base, _target_actor=1, dojo_majsoul=dict(seat=2)),
                    dict(base, dojo_majsoul=dict(room="王座之间 · 半庄")),
                    dict(base, rule=dict(disp="金之间 · 半庄")),
                    dict(base, rule=dict(disp="四人東風")), dict(base, dojo_tenhou=dict(seat=1))):
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                intake.import_recent(_bytes(doc), importer)
        importer.assert_not_called()

    def test_split_report_requires_consistent_ids_and_origins_in_each_hand(self):
        base = _converted()
        importer = Mock()
        for part in (_converted(1), dict(base, log_id=_uid(1)),
                     dict(base, rule=dict(disp="金の間 · 半荘")), dict(base, dojo_tenhou={})):
            doc = dict(log_id=_uid(0), split_logs=[part])
            with self.subTest(part=part), self.assertRaises(ValueError):
                intake.import_recent(_bytes(doc), importer)
        importer.assert_not_called()
        self.entries.append(_entry(0, ms_uuid=_uid(0).upper()))
        doc = dict(log_id=_uid(0).upper(), split_logs=[base])
        self.assertEqual(intake.import_recent(_bytes(doc), importer), dict(cached=True, uuid=_uid(0)))
        importer.assert_not_called()

    def test_two_concurrent_imports_for_one_uuid_grade_exactly_once(self):
        ready = threading.Barrier(2)
        original = _bytes(_native())

        def run():
            ready.wait(timeout=5)
            return intake.import_recent(original, importer)["cached"]

        def ingest(_):
            self.entries.append(_entry(0))
            return {}

        importer = Mock(side_effect=ingest)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(run) for _ in range(2)]
            self.assertEqual(sorted(f.result(timeout=5) for f in jobs), [False, True])
        importer.assert_called_once()

    def test_duplicates_with_conflicting_seat_and_failed_post_import_check(self):
        importer = Mock(return_value={})
        self.entries.append(_entry(0, ms_uuid=_uid(0).upper(), pov_seat=3))
        with self.assertRaisesRegex(ValueError, "冲突"):
            intake.import_recent(_bytes(_native()), importer)
        importer.assert_not_called()
        self.entries.clear()
        with self.assertRaisesRegex(ValueError, "目录复核"):
            intake.import_recent(_bytes(_native()), importer)
        importer.assert_called_once()

    def wait(self):
        intake._THREAD.join(timeout=5)
        self.assertFalse(intake._THREAD.is_alive())
        return intake.status()

    def test_queue_pause_resume_isolation_and_retry_start_only_remaining_games(self):
        self.doc["records"] = [_slot(i) for i in range(6)]
        self.save(self.doc)
        self.entries.extend(_entry(i) for i in range(5))
        self.ledgers["local-0"] = _ledger()
        stopped, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        calls = []

        def calculate(entry, raw, cancel):
            eid = entry["id"]
            self.assertEqual(raw, eid.encode())
            calls.append(eid)
            if eid == "local-2" and calls.count(eid) == 1:
                stopped.set()
                if release.wait(timeout=5) and cancel():
                    raise analysis_cache.Cancelled
                raise AssertionError("expected cancellation")
            if eid == "local-3" and calls.count(eid) == 1:
                raise ValueError("private-raw-details")
            self.ledgers[eid] = _ledger()

        with patch.object(analysis_cache, "analyze", side_effect=calculate):
            intake.start()
            self.assertTrue(stopped.wait(timeout=5))
            self.assertEqual(intake.status()["current"], 3)
            self.assert_status(409, intake.start)
            intake.pause()
            release.set()
            paused = self.wait()
            self.assertTrue(paused["paused"])
            self.assertEqual((paused["done"], paused["count"], paused["errors"]), (1, 4, []))
            with self.assertLogs(intake._LOG, level="WARNING") as messages:
                intake.start()
                done = self.wait()
            self.assertNotIn("private-raw-details", "".join(messages.output))
            self.assertEqual((done["done"], done["count"], done["errors"]), (3, 3, [4]))
            self.assertFalse(done["paused"] or done["running"])
            self.assertIsNone(done["current"])
            done["errors"].clear()
            self.assertEqual(intake.status()["errors"], [4])
            self.assertEqual([r["status"] for r in intake.catalog()["rows"]],
                             ["ready", "ready", "ready", "pending", "ready", "missing"])
            intake.start()
            retry = self.wait()
            self.assertEqual((retry["done"], retry["count"], retry["errors"]), (1, 1, []))
            self.assertEqual(intake.start()["count"], 0)
        self.assertEqual(calls, ["local-1", "local-2", "local-2", "local-3", "local-4", "local-3"])

    def test_csv_uses_verified_coverage_chinese_excel_format_and_pov_features(self):
        self.entries.extend([_entry(0), _entry(1)])
        self.ledgers["local-0"] = _ledger()

        def rows(kind):
            response = intake.download(kind)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertIn(f"august-{kind}-{DATE}.csv", response.headers["Content-Disposition"])
            self.assertTrue(response.body.startswith(b"\xef\xbb\xbf"))
            return list(csv.DictReader(io.StringIO(response.body.decode("utf-8-sig"))))

        all_games = rows("all")
        self.assertEqual([r["状态"] for r in all_games], ["已分析", "待分析", "缺谱"])
        self.assertEqual([r["明显分歧"] for r in all_games], ["1", "", ""])
        self.assertEqual(rows("missing"), [all_games[2]])
        turns = rows("turns")
        self.assertEqual([r["判定"] for r in turns], ["首选", "接近", "小分歧", "明显分歧"])
        self.assertEqual([r["对局编号"] for r in turns], [_uid(0)] * 4)
        self.assertEqual(turns[2]["实战"], '吃 "3m", 4m')
        self.assertEqual(turns[-1]["训练差"], "1.234568")
        for name, expected in (("起家座位", "南"), ("终局顺位", "3"), ("终局点数", "24000"),
                               ("三四位分差", "1000"), ("小局", "南四局"), ("选择类型", "鸣牌"),
                               ("本人副露数", "2"), ("他家立直数", "2"), ("模型", intake.MiaiModel.tag)):
            self.assertEqual(turns[0][name], expected)
        self.assert_status(404, intake.download, "unknown")
        self.bank.assert_not_called()


if __name__ == "__main__":
    unittest.main()
