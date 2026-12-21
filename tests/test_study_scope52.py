"""Identity is a verified account at the archived POV. No migration on list."""
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import paipu_store as store


class StudyScopeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(
            store, REPLAYS_DIR=root, INDEX_PATH=root / "index.json",
            SUBDIRS={k: root / v.name for k, v in store.SUBDIRS.items()}))
        self.head = {
            "accountId": 51394782,
            "players": [{"seat": 3, "accountId": 94}, {"seat": 1, "accountId": 51394782},
                        {"accountId": 55}, {"seat": "2", "accountId": 14}],
            "startTime": 1797346205,
            "config": {"meta": {"mode_id": 12}},
        }
        self.review = dict(source="雀魂", ruleset="mjsoul", model_tag="test", room="玉之间·半庄",
                           game_mode="4p-red-half", seat_detected=True, pov_seat=1,
                           seats=[dict(seat=1, name="one", rank=1)])

    def archive(self, head, review=None, **extra):
        raw = gzip.compress(b"\xef\xbb\xbf" + json.dumps(dict(head=head, **extra)).encode())
        return store.archive_majsoul(raw, review or self.review)

    def legacy(self, head):
        e = self.archive(head)
        for name in ("start_time", "account_key", "room_id", "seat_detected"):
            del e[name]
        store._save_index_unlocked([e])
        return e, store.REPLAYS_DIR / e["rel_path"]

    def test_convert_to_original_only_after_full_identity_and_opening_check(self):
        old = store.archive_majsoul(b'{"dojo_majsoul":{"seat":1}}', self.review, source_uuid="game")
        before = store.load_entry_bytes(old["id"])
        new = json.dumps(dict(uuid="game", head=self.head, rounds=[])).encode()
        hand = dict(chang=0, ju=0, ben=0, scores_start=[25000]*4, paishan="full")
        base = dict(pov_seat=1, rounds=[hand])
        def send():
            return store.archive_majsoul(new, self.review, upgrade_id=old["id"])
        for changed in [dict(hand, ben=1), dict(hand, scores_start=[20000,30000,25000,25000]),
                        dict(hand, paishan="")]:
            with patch("review_paipu.load_paipu_bytes", side_effect=[base,dict(base,rounds=[changed])]):
                with self.assertRaises(store.UpgradeConflict):
                    send()
                self.assertEqual(store.load_entry_bytes(old["id"]), before)
        with patch("review_paipu.load_paipu_bytes", return_value=base), patch(
                "majsoul_bridge.paishan_to_wall_ids", return_value=list(range(136))):
            replaced = send()
            self.assertEqual(replaced["id"], old["id"])
            self.assertFalse(replaced.get("converted"))
            self.assertEqual(store.load_entry_bytes(old["id"])[1], new)
            with self.assertRaises(store.UpgradeConflict):
                send()

    def test_archive_uses_start_and_saved_seat_without_storing_clear_ids(self):
        row = self.archive(self.head)
        k = store.account_key("51394782")
        self.assertRegex(k, "^[a-f0-9]{24}$")
        self.assertNotIn(b"51394782", store.INDEX_PATH.read_bytes())
        self.assertNotIn("players", row)
        self.assertEqual((row["account_key"], row["start_time"], row["room_id"]), (k, 1797346205, 12))
        self.assertEqual(store.list_entries(), [row])
        head = dict(account_id="51394782", players=[{}, {"account_id": 51394782}, {}, {}],
                    start_time="1797346205000", config={"meta": {"modeId": "9"}})
        old = self.archive(head)
        self.assertEqual((old["account_key"], old["start_time"], old["room_id"]), (k, 1797346205, 9))
        self.assertNotEqual(k, store.account_key(51394781))

    def test_uncertain_pov_and_metadata_never_guess_an_account(self):
        for value in [None, "", 0, -1, "0", True, 3.14, "12.0", [], {}, 2**32]:
            self.assertEqual(store.account_key(value), "")
        for patch_data in [
            dict(accountId=55), dict(players=[{}, {}, {}, {}]),
            dict(players=[{"accountId": 51394782}, {"accountId": 51394782}]),
            dict(players=[{"seat": 1, "accountId": 51394782}, {"seat": 1}]),
        ]:
            self.assertEqual(self.archive({**self.head, **patch_data})["account_key"], "")
        for value in [None, True, 123, "2026-12-13", 9999999999999, 1999999999.5]:
            self.assertIsNone(self.archive({**self.head, "startTime":value})["start_time"])
        converted = self.archive(self.head, dojo_majsoul={"seat": 1, "seat_detected": True})
        self.assertTrue(converted["converted"])
        self.assertEqual(converted["account_key"], "")
        self.assertIsNone(converted["start_time"])
        self.assertEqual(self.archive(self.head, dict(self.review, seat_detected=False))["account_key"], "")

    def test_pre52_read_is_non_destructive_cached_and_handles_damaged_files(self):
        row, path = self.legacy(self.head)
        raw = path.read_bytes()
        index = store.INDEX_PATH.read_bytes()
        listed, = store.list_entries("majsoul")
        self.assertEqual(listed["account_key"], store.account_key(self.head["accountId"]))
        self.assertEqual(listed["start_time"], 1797346205)
        hits = store._read_scope.cache_info().hits
        self.assertEqual(store.list_entries(), [listed])
        self.assertGreater(store._read_scope.cache_info().hits, hits)
        self.assertEqual(store.load_entry_bytes(row["id"]), (row, raw))
        self.assertEqual(store.INDEX_PATH.read_bytes(), index)
        for broken in (raw[:50], b"{", b"\x1f\x8b\x08" + b"\x00"*7 + b"\xff"*30):
            path.write_bytes(broken)
            damaged, = store.list_entries()
            self.assertEqual(damaged["account_key"], "")
            self.assertIsNone(damaged["start_time"])
        self.assertEqual(store.INDEX_PATH.read_bytes(), index)

    def test_one_uuid_two_verified_native_seats_preserve_each_others_history(self):
        first = self.archive(self.head, uuid="shared")
        raw = store.load_entry_bytes(first["id"])
        other_head = dict(self.head, accountId=94)
        other_review = dict(self.review, pov_seat=3, seats=[dict(seat=3)])
        second = self.archive(other_head, other_review, uuid="shared")
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual([e["pov_seat"] for e in store.list_entries()], [3, 1])
        self.assertEqual(second["id"], self.archive(other_head, other_review, uuid="shared")["id"])
        self.archive({}, dict(self.review, seat_detected=False), uuid="shared")
        self.archive({}, uuid="shared", dojo_majsoul=dict(seat=3, seat_detected=True))
        self.assertEqual(len(store.list_entries()), 2)
        self.assertEqual(store.load_entry_bytes(first["id"]), raw)
        with self.assertRaises(ValueError):
            self.archive(dict(self.head, accountId=15, players=[{}, {"accountId": 15}, {}, {}]), uuid="shared")
        self.assertEqual(store.load_entry_bytes(first["id"]), raw)

    def test_rescore_can_commit_legacy_listing_without_overwriting_concurrent_changes(self):
        original, path = self.legacy(self.head)
        listed, = store.list_entries()
        before = path.read_bytes()
        changed = store.update_analysis(listed, dict(self.review, model_tag="second"))
        self.assertEqual(changed["account_key"], listed["account_key"])
        self.assertEqual(changed["id"], original["id"])
        with self.assertRaises(ValueError):
            store.update_analysis(listed, self.review)
        missing = store.update_analysis(changed, dict(self.review, pov_seat=0))
        self.assertFalse(missing["seat_detected"])
        self.assertEqual(missing["account_key"], "")
        recovered = store.update_analysis(missing, self.review)
        self.assertEqual(recovered["account_key"], listed["account_key"])
        self.assertEqual(before, path.read_bytes())


if __name__ == "__main__":
    unittest.main()
