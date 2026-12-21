"""The replay index must not lose the last good copy during an interrupted save."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import paipu_store as store
import server


class StoreIntegrity(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.index = self.root / "index.json"
        self.enterContext(patch.multiple(
            store, REPLAYS_DIR=self.root, INDEX_PATH=self.index,
            SUBDIRS={k:self.root / v.name for k,v in store.SUBDIRS.items()},
        ))
        self.enterContext(patch.object(store, "datetime")).now.return_value = datetime(2026, 12, 13)

    def test_unreadable_index_protects_old_contents_and_reports_failure(self):
        row = '{"id":"test","rel_path":"puzzles/p.json"}'
        for broken in ('', '[', '{}', '[null]', '[{}]', '[{"id":"a","id":"b","rel_path":"x"}]',
                       '[{"id":"a","rel_path":"x","value":NaN}]', f'[{row},{row}]'):
            self.index.write_text(broken, encoding="utf-8")
            with self.assertRaises(server.HTTPException) as error:
                server.api_paipu_list(study=True)
            self.assertEqual(error.exception.status_code, 503)
            self.assertIn("牌谱索引", error.exception.detail)
            with self.assertRaises(ValueError):
                store.save_dojo_snapshot({}, "puzzle")
            self.assertEqual(self.index.read_text(encoding="utf-8"), broken)
            self.assertFalse(list((self.root / "puzzles").iterdir()))

    def test_listing_and_missing_log_leave_index_untouched(self):
        entry = store.save_dojo_snapshot({"demo":1}, "puzzle")
        old = self.index.read_bytes()
        path = self.root / entry["rel_path"]
        parked = path.with_suffix(".offline")
        path.rename(parked)
        self.assertEqual(store.list_entries(), [])
        self.assertEqual(old, self.index.read_bytes())
        parked.rename(path)
        self.assertEqual(store.list_entries(), [entry])

    def test_same_second_snapshots_have_independent_payloads(self):
        def save(i):
            return store.save_dojo_snapshot({"unique":i, "round":{"turn":1}}, "puzzle")
        with ThreadPoolExecutor(max_workers=4) as pool:
            refs = list(pool.map(save, range(8)))
        self.assertEqual(len({e["rel_path"] for e in refs}), 8)
        for i, e in enumerate(refs):
            self.assertEqual(json.loads(store.load_entry_bytes(e["id"])[1])["unique"], i)
        legacy = dict(refs[0], id="another-old-id")
        store._save_index_unlocked([legacy, *refs])
        store.delete_entry(legacy["id"])
        self.assertEqual(len(store.list_entries()), 8)

    def test_failed_replacement_and_delete_preserve_both_files(self):
        before = store.archive_majsoul(b'{"uuid":"demo","value":1}', {})
        index = self.index.read_bytes()
        raw = store.load_entry_bytes(before["id"])[1]
        second = b'{"uuid":"demo","value":2}'
        for operation in ("fsync", "replace"):
            with patch.object(store.os, operation, side_effect=OSError("test")):
                with self.assertRaises(OSError):
                    store.archive_majsoul(second, {})
                with self.assertRaises(OSError):
                    store.delete_entry(before["id"])
            self.assertEqual(index, self.index.read_bytes())
            self.assertEqual(store.load_entry_bytes(before["id"]), (before,raw))
            self.assertEqual(len(list((self.root / "majsoul").iterdir())), 1)
            self.assertFalse(list(self.root.glob("*.tmp")))
        after = store.archive_majsoul(second, {})
        self.assertEqual(before["id"], after["id"])
        self.assertEqual(store.load_entry_bytes(before["id"])[1], second)
        self.assertFalse((self.root / before["rel_path"]).exists())

    def test_rescore_does_not_claim_detection_for_another_view(self):
        report = dict(seats=[dict(seat=0),dict(seat=1)], model_tag="test", pov_seat=1, seat_detected=True)
        first = store.archive_majsoul(b'{"uuid":"test"}', report)
        self.assertTrue(first["seat_detected"])
        second = store.update_analysis(first, dict(report, pov_seat=0))
        self.assertEqual(second["pov_seat"], 1)
        self.assertFalse(second["seat_detected"])
        del report["seat_detected"]
        self.assertFalse(store.update_analysis(second, report)["seat_detected"])

    def test_rescore_checks_detected_view_before_applying_saved_perspective(self):
        report = dict(seats=[dict(seat=0),dict(seat=1)], model_tag="test", pov_seat=1, seat_detected=True)
        first = store.archive_majsoul(b'{"uuid":"test"}', report)
        with (patch.object(server, "load_paipu_bytes", return_value=dict(pov_seat=0, seat_detected=True)),
              patch.object(server, "get_puzzle_bank"),
              patch.object(server, "evaluate_all_seats", side_effect=lambda game, **kw: dict(report, **game))):
            result = server.api_rescore(server.OpenSavedMajsoulReq(entry_id=first["id"]))
        self.assertFalse(result["entry"]["seat_detected"])
        self.assertEqual(result["entry"]["pov_seat"], 1)


if __name__ == "__main__":
    unittest.main()
