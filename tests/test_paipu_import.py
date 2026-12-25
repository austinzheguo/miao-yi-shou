"""Offline route, fetch and archive checks. No real replays, network or model."""
import io
import json
import threading
import unittest
import urllib.error
from collections import OrderedDict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import majsoul_fetch
import paipu_store as store
import server


GAME = "240101-00000000-1111-2222-3333-444444444444"
LINK = "https://game.maj-soul.com/1/?paipu=" + GAME + "_a123"
REPORT = "https://mjai.ekyu.moe/report/local-test.json"
TOKEN = "rq_" + "x" * 20


def record():
    row = [[0, 0, 0], [25000] * 4, [18], []]
    for seat in range(4):
        row.extend([[11, 12, 13, 14, 15 if seat else 51, 17, 19, 21, 22, 23, 24, 31, 32],
                    [41] if not seat else [], [60] if not seat else []])
    row.append(["流局", [0] * 4])
    return {"name": list("ABCD"), "log": [row], "rule": {"disp": "四人南"},
            "_target_actor": 2, "private_metadata": "discard_this"}


def response(obj):
    return io.BytesIO(json.dumps(obj).encode())


def score(game, model, *, decision_rows=None):
    return {"seats": [{"seat": i, "name": n, "rank": i + 1, "overall_play": 80}
                      for i, n in enumerate(game["players"])],
            "room": game["room"], "pov_seat": game["pov_seat"], "model_tag": "offline"}


class PaipuImportTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(
            store, REPLAYS_DIR=folder, INDEX_PATH=folder / "index.json",
            SUBDIRS={key: folder / key for key in store.SUBDIRS}))
        self.enterContext(patch.multiple(server, _paipu_cache=OrderedDict(),
                                          _remote_import_lock=threading.Lock()))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.builder = self.enterContext(patch("urllib.request.build_opener"))
        self.open = self.builder.return_value.open
        self.open.side_effect = AssertionError("unexpected fetch")
        self.enterContext(patch.object(server, "get_puzzle_bank"))
        self.enterContext(patch.object(server.MiaiModel, "get"))
        self.score = self.enterContext(patch.object(server, "evaluate_all_seats", side_effect=score))

    def test_upgrade_wrong_file_cannot_import_or_overwrite(self):
        entry = server._archive_import(record(), GAME)["entry"]
        saved = store.load_entry_bytes(entry["id"])
        self.score.reset_mock()
        for raw in (b'{"uuid":"wrong","rounds":[]}', json.dumps(record()).encode()):
            with self.assertRaises(ValueError):
                server._import_local_replay(raw, entry["id"])
            self.assertEqual(store.load_entry_bytes(entry["id"]), saved)
        self.score.assert_not_called()
        self.open.assert_not_called()

    def test_default_provider_only_normalizes_and_checks_local(self):
        req = server.ImportPaipuUrlReq(url="“雀魂牌谱：" + LINK.replace(":", r"\:") + "&unused=ignore”")
        self.assertEqual(req.provider, "local")
        result = server.api_paipu_import_url(req)
        self.assertTrue(result["needs_provider"])
        self.assertEqual(result["web_url"], LINK)
        with self.assertRaises(server.HTTPException) as err:
            server._import_remote_replay(REPORT, "local")
        self.assertEqual(err.exception.status_code, 400)
        self.open.assert_not_called()
        self.score.assert_not_called()

    def test_old_provider_cannot_forward_and_local_cache_still_wins(self):
        self.assertTrue(server._import_remote_replay(LINK,"studio")["needs_provider"])
        entry = server._archive_import(record(), GAME)["entry"]
        before = store.load_entry_bytes(entry["id"])
        for mode in ("local","studio"):
            self.assertEqual(server._import_remote_replay(LINK, mode)["entry"], entry)
        self.assertEqual(store.load_entry_bytes(entry["id"]),before)
        self.open.assert_not_called()

    def test_report_uses_log_digest_and_local_scoring(self):
        self.open.side_effect = [response({"player_id": 1, "split_logs": [record()],
                                           "review": {"rating": 99}})]
        imported = server._import_remote_replay(REPORT, "report")
        entry = imported["entry"]
        self.assertEqual(entry["pov_seat"], 1)
        self.assertEqual(entry["overall_play"], 80)
        self.assertTrue(entry["ms_uuid"].startswith("review-"))
        _, raw = store.load_entry_bytes(entry["id"])
        self.assertNotIn(b"local-test", raw + store.INDEX_PATH.read_bytes())
        self.assertNotIn(b"rating", raw)
        cached = server._archive_import(record())
        self.assertTrue(cached["cached"])
        self.assertEqual(cached["entry"], entry)
        self.score.assert_called_once()
        self.open.assert_called_once()

    def test_explicit_report_association_is_local_and_preserves_both_keys(self):
        entry = server._archive_import(record())["entry"]
        raw = store.load_entry_bytes(entry["id"])[1]
        req = server.AssociateReportReq(entry_id=entry["id"], url=LINK)
        updated = server.api_associate_report(req)["entry"]
        self.assertEqual(updated["report_key"], entry["ms_uuid"])
        self.assertEqual(updated["ms_uuid"], GAME)
        self.assertEqual(store.load_entry_bytes(entry["id"])[1], raw)
        self.assertEqual(server._import_remote_replay(LINK, "studio")["entry"], updated)
        self.assertEqual(server._archive_import(record())["entry"], updated)
        other = record()
        other["log"][0][0][1] = 1
        another = server._archive_import(other)["entry"]
        with self.assertRaises(server.HTTPException):
            server.api_associate_report(server.AssociateReportReq(entry_id=another["id"], url=LINK))
        self.open.assert_not_called()

    def test_linked_report_survives_native_replacement_and_remains_deduplicated(self):
        report = server._archive_import(record())["entry"]
        linked = store.associate_report(report["id"], GAME)
        payload = json.dumps(dict(uuid=GAME, native=True)).encode()
        fresh = store.archive_majsoul(payload, dict(pov_seat=2, seats=[dict(seat=2, rank=2)]))
        self.assertEqual(fresh["id"], report["id"])
        self.assertEqual(fresh["report_key"], linked["report_key"])
        self.assertNotIn("converted", fresh)
        self.assertEqual(server._archive_import(record())["entry"], fresh)
        self.assertEqual(server._import_remote_replay(LINK, "local")["entry"], fresh)
        # A conversion that began before replacement must also deduplicate
        # inside the write lock, after the lookup in the API has happened.
        self.assertEqual(store.archive_majsoul(b'{"dojo_majsoul":{"seat":2}}', {},
                                                source_uuid=linked["report_key"]), fresh)
        self.assertEqual(store.list_entries(), [fresh])
        self.assertEqual(store.load_entry_bytes(fresh["id"])[1], payload)
        self.open.assert_not_called()

    def test_local_report_export_with_unknown_seat_does_not_promote_default_east(self):
        data = record()
        data.pop("_target_actor")
        data["dojo_majsoul"] = dict(seat=0, seat_detected=False)
        with self.assertRaises(server.HTTPException) as err:
            server._import_local_replay(json.dumps(data).encode())
        self.assertEqual(err.exception.detail["code"], "choose_seat")
        self.score.assert_not_called()
        first = server._import_local_replay(json.dumps(data).encode(), selected=3)["entry"]
        self.assertEqual(first["pov_seat"], 3)
        self.assertFalse(first["seat_detected"])
        stored = json.loads(store.load_entry_bytes(first["id"])[1])
        self.assertNotIn("_target_actor", stored)
        self.assertFalse(stored["dojo_majsoul"]["seat_detected"])

    def test_reject_foreign_hosts_and_redirects(self):
        for url in (LINK.replace(".com/", ".com.invalid/"),
                    LINK.replace(".com/", ".com@invalid.example/"),
                    "https://mjai.ekyu.moe/killerducky/?data=https://example.invalid/a.json"):
            with self.assertRaises(server.HTTPException) as err:
                server._import_remote_replay(url, "studio")
            self.assertEqual(err.exception.status_code, 400)
        self.open.assert_not_called()
        for link, provider in ((REPORT, "report"),):
            self.open.reset_mock()
            self.open.side_effect = urllib.error.HTTPError(
                link, 302, "redirect", {"Location": "https://example.invalid/"}, io.BytesIO())
            with self.assertRaises(server.HTTPException):
                server._import_remote_replay(link, provider)
            self.open.assert_called_once()
            handler = self.builder.call_args.args[0]()
            self.assertIsNone(handler.redirect_request(
                self.open.call_args.args[0], None, 302, "", {}, "https://example.invalid/"))
            self.assertFalse(server._remote_import_lock.locked())
        self.score.assert_not_called()

    def test_unrecognized_provider_cannot_send_a_replay(self):
        for provider in ("studio","web","other"):
            self.assertTrue(server._import_remote_replay(LINK,provider)["needs_provider"])
        self.assertEqual(store.list_entries(), [])
        self.open.assert_not_called()

    def test_mapping_invalid_log_and_write_failure(self):
        broken = record()
        broken["log"][0][5] = []
        with self.assertRaises(server.HTTPException) as err:
            server._archive_import(broken)
        self.assertEqual(err.exception.status_code, 400)
        self.score.assert_not_called()
        with patch.object(store, "archive_majsoul", side_effect=OSError("test")), patch("builtins.print"):
            with self.assertRaises(server.HTTPException) as err:
                server._archive_import(record())
        self.assertEqual(err.exception.status_code, 500)
        self.assertEqual(store.list_entries(), [])

    def test_uploaded_tenhou_json_is_not_relabelled_as_a_converted_report(self):
        data = record()
        data.update(title=["2026-12-13"], rule={"disp": "四人東風喰赤"})
        raw = json.dumps(data).encode()
        entry = server._import_local_replay(raw)["entry"]
        self.assertEqual((entry["source"], entry["pov_seat"]), ("tenhou", 2))
        self.assertFalse(entry.get("converted"))
        game = self.score.call_args.args[0]
        self.assertEqual((game["ruleset"], game["game_mode"]), ("tenhou", "4p-red-east"))
        self.assertTrue(server._import_local_replay(raw)["cached"])
        self.score.assert_called_once()
        data["rule"]["disp"] = "玉の間東喰赤"
        entry = server._import_local_replay(json.dumps(data).encode())["entry"]
        self.assertEqual(entry["source"], "majsoul")
        self.assertEqual(self.score.call_args.args[0]["ruleset"], "mjsoul")

    def test_compressed_xml_and_plain_xml_share_a_local_entry(self):
        raw = b"""<mjloggm><GO type="33"/>
          <INIT seed="3,0,0,0,0,64" ten="250,250,250,250" oya="3"
                hai0="5,6,7,8,9,10,11,12,13,14,15,16,17" hai1="18,19,20,21,22,23,24,25,26,27,28,29,30" hai2="31,32,33,34,35,36,37,38,39,40,41,42,43" hai3="44,45,46,47,48,49,50,51,52,53,54,55,56"/>
          <W4/><G4/><RYUUKYOKU sc="250,0,250,0,250,0,250,0"/>
        </mjloggm>"""
        import gzip
        entry = server._import_local_replay(gzip.compress(raw), selected=3)["entry"]
        self.assertEqual(entry["source"], "tenhou")
        self.assertTrue(server._import_local_replay(raw)["cached"])
        with self.assertRaises(ValueError):
            server._import_local_replay(gzip.compress(gzip.compress(raw)))

    def test_concurrent_fetch_rejected(self):
        with server._remote_import_lock, self.assertRaises(server.HTTPException) as err:
            server._import_remote_replay(REPORT, "report")
        self.assertEqual(err.exception.status_code, 409)
        self.open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
