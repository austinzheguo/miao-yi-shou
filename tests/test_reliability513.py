"""Synthetic round trips. No network, owner records or GPU required."""
import base64
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import analysis_cache
import paipu_store as store
import replay_files
import review_paipu as rp
import review_queue
import server
import study_progress
import training_model
from test_study_api import record


def raw(data):
    return json.dumps(data, ensure_ascii=False).encode()


def native():
    row = record()["log"][0]
    return dict(uuid="sample", head=dict(players=[
        dict(nickname="private" + str(i), seat=i, accountId=i+1) for i in range(4)]),
        rounds=[dict(index=1, scoresStart=[25000]*4, dorasStart=["1p"],
                     initialHands=[[rp.tenhou_int_to_mjai(t) for t in row[4+i*3]] for i in range(4)],
                     events=[dict(type="RecordNoTile", data={})])])


def xml(flags):
    hands = " ".join('hai%d="%s"' % (i, ",".join(str(x) for x in range(i*13, i*13+13))) for i in range(4))
    return (f'<mjloggm><GO type="{flags}"/><UN n0="Alice"/><INIT seed="0,0,0,0,0,64" '
            f'ten="250,250,250,250" oya="0" {hands}/>'
            '<T77/><D77/><RYUUKYOKU sc="250,0,250,0,250,0,250,0"/></mjloggm>').encode()


def decision(i, loss, pending=False):
    return dict(turn=i, ev_idx=i, round_idx=1, actual_idx=i, best_idx=1,
                actual_label=str(i), best_label="1", kind="dahai", topic="discard",
                q_loss=loss, is_match=loss == 0, is_best=loss < .4, is_bad=loss >= 1,
                pending_teacher=pending, avoid_four=False)


class Reliability513(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(store, REPLAYS_DIR=self.root, INDEX_PATH=self.root/"index.json",
                          SUBDIRS={k: self.root/k for k in store.SUBDIRS}))
        self.enterContext(patch.object(server, "get_puzzle_bank"))
        self.enterContext(patch.object(server, "_store_turns"))
        self.enterContext(patch.object(server.MiaiModel, "get", return_value=SimpleNamespace(tag=server.MiaiModel.tag)))
        self.evaluate = self.enterContext(patch.object(rp, "_round_decisions", side_effect=lambda rd, seats, *a:
                                            {s: [decision(1, 0), decision(2, 2), decision(3, 8, True)] for s in seats}))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))

    def save(self):
        return server._import_local_replay(raw(record()))["entry"]

    def test_trash_roundtrip_keeps_original_progress_shared_reference_and_group(self):
        e = self.save()
        before, content = store.load_entry_bytes(e["id"])
        key, bad = next(review_queue.items(e))
        digest = hashlib.sha256(content).hexdigest()
        with closing(sqlite3.connect(self.root/"training.sqlite3")) as db, db:
            db.execute("CREATE TABLE jade_packs(manifest TEXT)")
            db.execute("INSERT INTO jade_packs VALUES (?)", (json.dumps([dict(digest=digest)]),))
        store._save_index_unlocked([before, dict(before, id="shared", ms_uuid="another")])
        with patch.object(study_progress, "read_all", return_value={key: {"attempts": 3}}):
            impact = server.api_paipu_impact(e["id"])
            self.assertEqual([impact[k] for k in ("groups","cards","mistakes","reviewed")], [1,1,1,1])
            self.assertTrue(server.api_paipu_delete(e["id"], digest)["ok"])
            self.assertEqual([r["id"] for r in store.list_entries()], ["shared"])
            self.assertEqual(store.load_entry_bytes("shared")[1], content)
            self.assertEqual(server.api_paipu_trash()["entries"][0]["id"], e["id"])
            with self.assertRaises(FileNotFoundError):
                store.load_entry_bytes(e["id"])
            with self.assertRaises(server.HTTPException):
                self.save()
            self.assertTrue(server.api_paipu_restore(e["id"])["ok"])
            self.assertEqual(store.load_entry_bytes(e["id"]), (before, content))
            self.assertEqual(server.api_paipu_impact(e["id"])["reviewed"], 1)

    def test_trash_and_restore_io_and_stale_preview(self):
        e = self.save()
        with self.assertRaises(server.HTTPException):
            server.api_paipu_delete(e["id"], "changed")
        for action in (server.api_paipu_delete, server.api_paipu_restore):
            for operation in ("replace", "fsync"):
                index = store.INDEX_PATH.read_bytes()
                with patch.object(store.os, operation, side_effect=OSError()), self.assertRaises(server.HTTPException):
                    action(e["id"])
                self.assertEqual(index, store.INDEX_PATH.read_bytes())
                self.assertTrue((self.root/e["rel_path"]).is_file())
            action(e["id"])
        self.assertEqual(store.list_entries()[0]["id"], e["id"])

    def test_choose_b_and_reimport_at_selected_view(self):
        first = self.save()
        data = record()
        data["name"][2] = "second"
        data["log"][0][2] = [32]
        second = server._import_local_replay(raw(data))["entry"]
        self.assertNotEqual(first["id"], second["id"])
        doc = server.api_paipu_export(second["id"], "full", 2)
        self.assertEqual(replay_files.unpack(doc), (store.load_entry_bytes(second["id"])[1], 2))
        result = server._import_local_replay(raw(doc))
        self.assertEqual((result["entry"]["id"], result["view_seat"]), (second["id"], 2))
        self.assertEqual(result["entry"]["pov_seat"], 1)
        store.INDEX_PATH = self.root/"other.json"
        loaded = server._import_local_replay(raw(doc))
        self.assertEqual(loaded["entry"]["pov_name"], "second")
        self.assertFalse(loaded["entry"]["seat_detected"])
        with self.assertRaises(ValueError):
            server._import_local_replay(raw(dict(doc, sha256="wrong")))

    def test_share_rebuilds_public_actions_only(self):
        data = native()
        data.update(link="https://invalid", hidden_hands=["private"], dojo_replay={"wall":"private"})
        e = store.archive_majsoul(raw(data), {})
        share = server.api_paipu_export(e["id"], "share", 3)
        self.assertEqual(share, dict(format="miao-public-actions-1", rounds=[
            dict(number=1, actions=[dict(type="dora", tile="1p")])]))
        with self.assertRaises(ValueError):
            server._import_local_replay(raw(share))

    def test_xml_tw_rules_and_reimport(self):
        for flags in (35, 43, 45, 49):
            with self.assertRaises(ValueError):
                server._import_local_replay(xml(flags), selected=1)
        req = server.ImportPaipuUrlReq(url="https://tenhou.net/0/?log=demo")
        with patch.object(server.urllib.request, "urlopen") as fetch:
            for tw in ("4", "-1", "x", "", "1&tw=2"):
                with self.assertRaises(server.HTTPException):
                    server.api_paipu_import_url(req.model_copy(update={"url":req.url + "&tw=" + tw}))
            fetch.assert_not_called()
            fetch.side_effect = lambda *a, **kw: io.BytesIO(xml(41))
            with self.assertRaises(server.HTTPException) as err:
                server.api_paipu_import_url(req)
            self.assertEqual(err.exception.status_code, 409)
            self.evaluate.assert_not_called()
            e = server.api_paipu_import_url(req.model_copy(update={"url":req.url+"&tw=3"}))["entry"]
            self.assertEqual(e["pov_seat"], 3)
            doc = server.api_paipu_export(e["id"], "full", 1)
            new = server._import_local_replay(raw(doc))["entry"]
            self.assertEqual(new["id"], e["id"])
            self.assertEqual(new["pov_seat"], 3)
            store.INDEX_PATH = self.root/"fresh.json"
            new = server._import_local_replay(raw(doc))["entry"]
            self.assertEqual(new["pov_name"], "席1")
            self.assertEqual(new["game_mode"], "4p-red-half")

    def test_rules_dora_and_wall_fail_before_scoring(self):
        for rule in (dict(aka=0), dict(aka51=0), dict(disp="四南無赤"), "四人南无赤", dict(disp="三人南")):
            data = dict(record(), rule=rule)
            with self.assertRaises((ValueError, server.HTTPException)):
                server._import_local_replay(raw(data))
        for fields in (dict(dorasStart=[]), dict(dorasStart=["9z"]), dict(paishan="1m"*136),
                       dict(events=[]), dict(initialHands=[["1m"]]*4)):
            data = native()
            data["rounds"][0].update(fields)
            with self.assertRaises(ValueError):
                server._import_local_replay(raw(data), selected=1)
        self.evaluate.assert_not_called()
        self.assertEqual(store.list_entries(), [])

    def test_native_unverified_manual_and_verified(self):
        data = native()
        with self.assertRaises(server.HTTPException) as err:
            server.api_review_all_seats(server.ReviewPaipuReq(content_b64=base64.b64encode(raw(data)).decode()))
        self.assertEqual(err.exception.detail["code"], "choose_seat")
        self.evaluate.assert_not_called()
        first = server._import_local_replay(raw(data), selected=2)["entry"]
        self.assertEqual(first["pov_seat"], 2)
        self.assertFalse(first.get("account_key"))
        self.assertFalse(first["seat_detected"])
        self.assertTrue(first["wall_incomplete"])
        data["head"]["accountId"] = 4
        data["uuid"] = "verified"
        second = server._import_local_replay(raw(data))["entry"]
        self.assertTrue(second["seat_detected"])
        self.assertEqual(second["pov_seat"], 3)
        self.assertTrue(second["account_key"])

    def test_two_verified_one_pending_and_empty_denominator(self):
        game = rp.load_paipu_bytes(raw(record()))
        turns = {}
        report = rp.evaluate_all_seats(game, decision_rows=turns)
        seat = report["seats"][0]
        for stats in (seat, seat["by_kind"]["dahai"], seat["by_topic"]["discard"], seat["rounds"][0]):
            self.assertEqual((stats["decisions"], stats["match_rate"], stats["mistake_rate"]), (2, 50, 50))
        self.assertEqual((seat["pending_count"], seat["bad_moves"], seat["overall_play"]), (1, 1, 50))
        self.assertEqual(len(turns[0]), 3)
        e = self.save()
        analysis_cache._verify(e, turns[e["pov_seat"]])
        self.assertEqual(len(list(review_queue.items(e))), 1)
        self.evaluate.side_effect = lambda rd, seats, *a: {s: [decision(1, 3, True)] for s in seats}
        empty = rp.evaluate_game(game)
        self.assertEqual((empty["decisions"], empty["overall_play"], empty["match_rate"], empty["bad_moves"]),
                         (0, None, None, 0))

    def test_old_grades_are_preserved_but_not_pooled(self):
        e = self.save()
        old = dict(e, ledger_version="ledger-v2", overall_play=81)
        store._save_index_unlocked([old])
        self.assertFalse(list(review_queue.items(old)))
        fresh = server.api_rescore(server.OpenSavedMajsoulReq(entry_id=e["id"]))["entry"]
        self.assertEqual(fresh["ledger_version"], "ledger-v3")
        self.assertEqual(fresh["score_history"][0]["overall_play"], 81)
        self.assertEqual(fresh["id"], e["id"])
        self.assertEqual(len(list(review_queue.items(fresh))), 1)

    def test_existing_backup_does_not_rescore_or_replace_the_source(self):
        e = self.save()
        saved = store.load_entry_bytes(e["id"])
        archive = server.api_paipu_export(e["id"], "full", 3)
        self.evaluate.reset_mock()
        restored = server._import_local_replay(raw(archive))
        self.assertEqual(restored["view_seat"], 3)
        self.assertEqual(store.load_entry_bytes(e["id"]), saved)
        store.delete_entry(e["id"])
        with self.assertRaises(store.UpgradeConflict):
            server._import_local_replay(raw(archive))
        self.evaluate.assert_not_called()

    def test_red_tiles_and_bad_inventory(self):
        data = record()
        data["rule"].update(aka51=1, aka52=1, aka53=1)
        data["log"][0][4][4] = 51
        self.assertEqual(self.save_red(data)["pov_seat"], 1)
        data["log"][0][7][0] = 51
        with self.assertRaises(server.HTTPException):
            self.save_red(data)
        self.assertEqual(len(store.list_entries()), 1)

    def save_red(self, data):
        return server._import_local_replay(raw(data))["entry"]

    def test_weight_boundary_uses_unrounded_value(self):
        for probability, expected in ((.00996, "low"), (.01, "mid")):
            row = dict(best=0, actual=1, options=[dict(prob=.8), dict(prob=probability)])
            self.assertEqual(training_model.turn_grade(row), expected)
            self.assertEqual(training_model.turn_grade(dict(row, delayed=True)), "pending")
