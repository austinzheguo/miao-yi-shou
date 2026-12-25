"""Offline regression tests. No account, local replay collection or login process used."""
from __future__ import annotations

import io
import json
from pathlib import Path
from queue import Queue
import tempfile
import unittest
from unittest.mock import patch, Mock

from fastapi import HTTPException, Request
import account_sync as sync
import paipu_store as ps
import replay_intake
import study_catalog
import sync_catalog
from sync_catalog import Invalid, merge, validate

OWNER = 10001


def sample(n=0):
    return dict(uuid=f"261218-01234567-0000-0000-0000-{n:012d}", start_time=1797560000-n*100,
                seat=2, scores=[15100, 29900, 39000, 16000])


def raw(match):
    h = dict(uuid=match["uuid"], accountId=OWNER, startTime=match["start_time"],
             players=[dict(seat=i, accountId=OWNER if i == 2 else 1100+i) for i in range(4)],
             finalResults=[dict(seat=i, partPoint1=match["scores"][i]) for i in (2, 1, 3, 0)],
             config=dict(meta=dict(modeId=12), mode=dict(mode=2), category=2))
    return json.dumps(dict(uuid=h["uuid"], head=h, rounds=[1], actions=[1], roundCount=1, actionCount=1)).encode()


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.ps = self.dir/"replays"
        for mod, name, val in [(ps,"REPLAYS_DIR",self.ps), (ps,"INDEX_PATH",self.ps/"index.json"),
                               (ps,"SUBDIRS",{k:self.ps/v.name for k,v in ps.SUBDIRS.items()}),
                               (study_catalog,"PATH",self.dir/"frozen.json")]:
            ctx = patch.object(mod, name, val)
            ctx.start()
            self.addCleanup(ctx.stop)
        key = ps.account_key(OWNER)
        self.enterContext(patch.object(sync_catalog, "OWNER", OWNER))
        self.enterContext(patch.object(sync, "OWNER", OWNER))
        self.enterContext(patch.object(sync, "ACCOUNT", key))
        self.enterContext(patch.object(replay_intake, "_OWNER", key))
        self.data = [sample(i) for i in range(1,201)]
        self.frozen = json.dumps([dict(account_id=OWNER, room_id=12, game_mode="4p-red-half",
                                  as_of="2026-12-17", records=self.data)]).encode()
        study_catalog.PATH.write_bytes(self.frozen)
        self.worker = sync.Manager()
        self.worker.job.update(done=0, received=0, issues=[])

    def tearDown(self):
        self.assertEqual(study_catalog.PATH.read_bytes(),self.frozen)

    def test_order_and_window_independent_of_original_course(self):
        rows,_ = sync.catalog(12,[sample(0),sample(1)])
        self.assertEqual(len(rows),201)
        self.assertEqual(len(sync.catalog(16)[0]),0)
        self.assertEqual(sync.catalog(12)[0],rows)
        self.assertEqual(rows[0],sample(0))
        self.assertEqual(len(sync.snapshot(12,50)[0]["rows"]),50)
        self.assertEqual(len(sync.snapshot(12,200)[0]["rows"]),200)
        self.assertEqual(len(sync.snapshot(12,0)[0]["rows"]),201)
        self.assertEqual(study_catalog.load()["study_catalogs"][0]["records"][0]["uuid"],sample(1)["uuid"])
        self.assertEqual(replay_intake._catalog()["records"][0]["uuid"],sample(0)["uuid"])

    def test_conflicting_duplicates_do_not_replace_history(self):
        sync.catalog(12,[sample()])
        before=sync.history_path(12).read_bytes()
        for key,value in (("seat",0),("scores",[0,10000,40000,50000]),("start_time",10)):
            with self.assertRaises(Invalid):
                sync.catalog(12,[dict(sample(),**{key:value})])
            self.assertEqual(before,sync.history_path(12).read_bytes())

    def test_path_traversal_or_broken_scores(self):
        for data in (dict(sample(),uuid="../../study"),dict(sample(),seat=True),
                     dict(sample(),scores=[0,0,0,1]),dict(sample(),scores=[0,0,True,99999])):
            with self.assertRaises(Invalid):
                merge([data])

    def test_corrupt_cache_and_missing_history_are_distinct(self):
        sync.atomic(sync.history_path(12),b'[]')
        with self.assertRaises(Invalid):
            sync.catalog(12,[sample()])
        self.assertEqual(sync.history_path(12).read_bytes(),b'[]')

    def test_verified_originals_only(self):
        m=sample()
        validate(raw(m),m,12)
        data=json.loads(raw(m))
        meta=data["head"]["config"]["meta"]
        meta["mode_id"]=meta.pop("modeId")
        validate(json.dumps(data).encode(),m,12)
        meta["modeId"]=16
        with self.assertRaises(Invalid):
            validate(json.dumps(data).encode(),m,12)
        with self.assertRaises(Invalid):
            validate(raw(m),m,16)
        for x in (dict(m,seat=1),dict(m,start_time=99),dict(m,scores=m["scores"][::-1]),sample(3)):
            with self.assertRaises(Invalid):
                validate(raw(m),x,12)
        for key,val in (("accountId",42),("uuid",sample(5)["uuid"]),("players",[])):
            data=json.loads(raw(m))
            data["head"][key]=val
            with self.assertRaises(Invalid):
                validate(json.dumps(data).encode(),m,12)

    def test_archive_lock_prevents_replacement_after_race(self):
        ps._ensure_dirs()
        prev = dict(id="old",ms_uuid=sample()["uuid"],category="majsoul",rel_path="majsoul/old.json")
        path=self.ps/prev["rel_path"]
        path.write_bytes(b"baseline")
        ps.INDEX_PATH.write_text(json.dumps([prev]))
        with self.assertRaises(ps.UpgradeConflict):
            ps.archive_majsoul(raw(sample()),{},insert_only=True)
        self.assertEqual(json.loads(ps.INDEX_PATH.read_bytes()),[prev])
        self.assertEqual(path.read_bytes(),b"baseline")

    def test_offline_resume_never_connects_and_failed_analysis_keeps_bytes(self):
        path=sync.staged(sample(5))
        sync.atomic(path,raw(sample(5)))
        self.worker.importer=Mock(side_effect=RuntimeError("internal exception detail"))
        with patch.object(sync,"make_child") as proc:
            self.worker.execute(12,50,"local")
            proc.assert_not_called()
        self.assertTrue(path.exists())
        self.assertEqual(self.worker.job["planned"],1)
        self.assertEqual(self.worker.job["done"],0)
        self.assertNotIn("internal",str(self.worker.job["issues"]))

    def test_pending_and_saved_skip_network(self):
        sync.atomic(sync.staged(sample(1)),raw(sample(1)))
        held={"id":"x", "ms_uuid":sample(2)["uuid"]}
        with patch.object(sync,"find_matches",return_value={sample(2)["uuid"]:held}),\
             patch.object(sync.analysis_cache,"get_many",return_value={}):
            tasks=Queue()
            todo=self.worker.prepare(12,50,tasks,"saved")
        self.assertEqual(tasks.qsize(),2)
        self.assertEqual(len(todo),48)
        self.assertEqual(todo[0],sample(3))

    def test_cancel_does_not_consume_queued_files(self):
        path=sync.staged(sample(1))
        sync.atomic(path,raw(sample(1)))
        self.worker.cancel.set()
        self.worker.importer=Mock()
        self.worker.execute(12,50,"local")
        self.worker.importer.assert_not_called()
        self.assertTrue(path.exists())

    def test_restart_keeps_selection_without_reconnecting(self):
        sync.atomic(sync.folder()/"progress.json",b'{"room":16,"limit":500}')
        with patch.object(sync,"make_child") as child:
            state=sync.Manager().status()
            self.assertEqual((state["stage"],state["room"],state["limit"]),("paused",16,500))
            self.assertFalse(state["running"])
            child.assert_not_called()

    def test_confirmed_anchor_fills_window_from_local_records(self):
        proc=Mock()
        proc.stdin=io.BytesIO()
        proc.stdout=io.BytesIO(json.dumps(dict(kind="history",rows=[sample(),sample(1)])).encode()
                               +b'\n{"kind":"error","message":"stopped"}\n')
        with patch.object(sync,"make_child",return_value=proc),self.assertRaises(Invalid):
            self.worker.execute(12,50,"server")
        self.assertEqual(self.worker.job["checked"],50)
        self.assertEqual(self.worker.job["target"],50)

    def test_no_auto_retry_or_unverified_stage(self):
        proc=Mock()
        proc.stdin=io.BytesIO()
        rec=sample()
        stream=[dict(kind="history",rows=[rec]),dict(kind="replay",uuid=rec["uuid"],size=3)]
        proc.stdout=io.BytesIO(b"".join(json.dumps(v).encode()+b"\n" for v in stream)+b"bad")
        with patch.object(sync,"make_child",return_value=proc) as child, self.assertRaises(Invalid):
            self.worker.execute(12,50,"server")
        child.assert_called_once()
        self.assertFalse(sync.staged(rec).exists())
        self.assertIsNone(self.worker.proc)

    def test_old_and_new_workers_exclude_each_other(self):
        with patch.object(replay_intake,"_SYNC_ACTIVE",True):
            with self.assertRaises(HTTPException):
                self.worker.start(12,50,"local")
            self.assertFalse(self.worker.status()["running"])


def request(origin="http://127.0.0.1:8766", *, host="127.0.0.1:8766", client="127.0.0.1",
            marker="1", method="POST", data=None):
    payload=json.dumps(data).encode()
    headers={"host":host,"x-dojo-sync":marker,"content-type":"application/json","content-length":str(len(payload))}
    if origin:
        headers["origin"]=origin
    async def receive():
        return dict(type="http.request",body=payload,more_body=False)
    return Request(dict(type="http",method=method,path="/",client=(client,1222),server=("127.0.0.1",8766),
                        headers=[(k.encode(),v.encode()) for k,v in headers.items()]),receive)


class LocalOnly(unittest.IsolatedAsyncioTestCase):
    def test_same_origin_loopback_required(self):
        sync.guard(request())
        sync.guard(request(None,method="GET"))
        for r in (request(None),request("https://game.maj-soul.com"),request("http://127.0.0.1:8765"),
                  request(client="192.168.1.9"),request(host="unsafe.invalid:8766"),request(marker="")):
            with self.assertRaises(HTTPException) as ex:
                sync.guard(r)
            self.assertEqual(ex.exception.status_code,403)

    async def test_no_payload_for_password_or_account(self):
        opts=dict(room=12,limit=50,source="local")
        with patch.object(sync.manager,"start") as runner:
            for extra in ({"account":"x"},{"password":"x"},{"room":11},{"source":"login"},{"limit":False}):
                with self.assertRaises(HTTPException) as ex:
                    await sync.start(request(data={**opts,**extra}))
                self.assertEqual(ex.exception.status_code,400)
            runner.assert_not_called()
            await sync.start(request(data=opts))
            runner.assert_called_once_with(**opts)
