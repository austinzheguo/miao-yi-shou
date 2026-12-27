"""Synthetic native replay with the complete sync protobuf default block."""
import json
import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import analysis_cache
import growth_report as growth
import majsoul_bridge as bridge
import paipu_store as store
import rescore_batch as batch
import review_paipu as rp
import review_queue
import server
import study_progress
import sync_rules
from test_reliability513 import native, decision, raw
from test_growth_report import entry, catalog


def synced(n=1):
    d = native()
    d["uuid"] = f"261222-55555555-0000-0000-0000-{n:012d}"
    h = d["head"]
    h.update(accountId=1, playerCount=4, uuid=d["uuid"], startTime=1797510000 - n*60,
             roomName="玉之间·半庄", config=dict(category=2,meta=dict(modeId=12),
                mode=dict(mode=2,detailRule=dict(sync_rules.DEFAULTS))),
             finalResults=[dict(seat=i,partPoint1=25000) for i in range(4)])
    d.update(exporterVersion="4.7.1",roundCount=1)
    rd=d["rounds"][0]
    for tiles in rd["initialHands"]:
        for i,tile in enumerate(tiles):
            if tile in "ESWNPFC":
                tiles[i]=str("ESWNPFC".index(tile)+1)+"z"
    rd["initialHands"][0].append("4z")
    # Use a legal non-preferred first choice with the real model.
    rd["events"].insert(0,dict(type="RecordDiscardTile",data=dict(seat=0,tile="1m")))
    rd["dorasStart"]=["2s"]
    game=rp._convert_majsoul(dict(d,head=dict(h,config={})))
    wall=bridge._synthesize_wall_from_events(game["rounds"][0])
    inv={v:k for k,v in rp.Z_MAP.items()}
    inv.update({"5"+s+"r":"0"+s for s in "mps"})
    tokens=[bridge.tid_to_mjai(t) for t in wall]
    ps="".join(inv.get(t,t) for t in tokens)
    d["actions"]=[dict(type="RecordNewRound",data=dict(paishan=ps))]+rd["events"]
    d["actionCount"]=len(d["actions"])
    return d

class NativeCompatibility(unittest.TestCase):
    def test_default_sync_roundtrip(self):
        payload=raw(synced())
        self.assertEqual(len(sync_rules.DEFAULTS),67)
        sanitized=sync_rules.sync_bytes(payload)
        self.assertNotIn("detailRule",json.loads(sanitized)["head"]["config"]["mode"])
        for blob in (payload,sanitized):
            game=rp.load_paipu_bytes(blob)
            rp.validate_for_score(game)
            self.assertTrue(game["seat_detected"])
            spec=bridge.build_majsoul_replay_spec(game,1,2,0)
            self.assertEqual(spec["meta"]["wall_source"],"recorded")
            self.assertEqual(spec["meta"]["ev_idx"],2)

    def test_no_loose_exception_for_zero(self):
        for mode in ({"mode":11},{"detailRule":{"doraCount":0}},
                     {"detailRule":dict(sync_rules.DEFAULTS, timeAdd=15)},
                     {"detail_rule":{"dora_count":0}},{"haveShiduan":False}):
            d=synced()
            d["head"]["config"]["mode"].update(mode)
            with self.subTest(fields=list(mode)), self.assertRaises(rp.ReplayIssue):
                rp.load_paipu_bytes(raw(d))
        for rule in (dict(aka=0),dict(have_shiduan=False),dict(disp="三麻"),dict(disp="四南無赤")):
            with self.assertRaises(rp.ReplayIssue):
                rp.load_paipu_bytes(raw(dict(synced(),rule=rule)))
        for wall in ("","1m"*136,None,"no-red","conflict"):
            d=synced()
            action=d["actions"][0]["data"]
            if wall=="conflict":
                d["rounds"][0]["paishan"]="1m"*136
            else:
                action["paishan"]=wall if wall!="no-red" else action["paishan"].replace("0m","5m")
            with self.assertRaises(rp.ReplayIssue):
                rp.load_paipu_bytes(raw(d))

    def test_sections(self):
        classify=store.library_section
        for extra in (dict(source="dojo"),dict(ms_uuid="dojo_123"),dict(format="dojo_mjai"),
                      dict(category="play"),dict(source=None,room="喵之一手 · 东风")):
            self.assertEqual(classify(entry(1,**extra)),"play")
        self.assertEqual(classify(entry(1,category="puzzle")),"puzzle")
        self.assertEqual(classify(entry(1,source="tenhou")),"tenhou")
        self.assertEqual(classify(entry(1,converted=True)),"majsoul")
        self.assertEqual(classify(dict(category="majsoul")),"other")

    def test_pre_source_formats_are_classified_without_writing(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(store,"REPLAYS_DIR",Path(folder)):
            for name,doc,section in (("a",dict(format="dojo_mjai"),"play"),
                                     ("b",dict(name=[],log=[]),"tenhou"),
                                     ("c",synced(),"majsoul"),
                                     ("d",dict(name=[],log=[],dojo_majsoul={}),"majsoul")):
                path=Path(folder)/name
                path.write_bytes(raw(doc))
                row=dict(category="majsoul",rel_path=name)
                self.assertEqual(store.library_section(row),section)
                self.assertFalse(store.real_match(row))
                self.assertEqual(path.read_bytes(),raw(doc))

    def test_personal_growth_invariant(self):
        owner=store.account_key(10001)
        with (patch.object(growth, "_AUGUST", owner),
              patch.object(analysis_cache, "get_many", return_value={}),
              patch.object(growth, "_training", return_value={})):
            good=entry(1)
            others=[entry(i+2,**kw) for i,kw in enumerate((
                dict(source="dojo"), dict(category="puzzle"), dict(category="play"),
                dict(source="tenhou"), dict(account_key=store.account_key(20002)),
                dict(seat_detected=False), dict(seat_detected=None), dict(ms_uuid="dojo_123")))]
            def report(rows,cat):
                accepted,doc=growth.personal_data(rows,cat)
                return growth._build(growth.Request(window=0),accepted,doc)
            expected=report([good],{})
            self.assertEqual(expected["total"]["n"],1)
            for sample in (others,others[::-1],others[:2],[]):
                self.assertEqual(report([good]+sample,{}),expected)
            self.assertEqual(report(others,{})["scopes"],[])
            copyrow=dict(good,converted=True,account_key="",id="copy")
            accepted,_=growth.personal_data([good,copyrow],catalog(2))
            self.assertEqual(accepted,[good])
            accepted,_=growth.personal_data([copyrow],catalog(2))
            self.assertEqual(accepted,[copyrow])
            self.assertEqual(growth.personal_data([copyrow],{})[0],[])


class Scoring(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(store,REPLAYS_DIR=root,INDEX_PATH=root/"index.json",
                          SUBDIRS={k:root/k for k in store.SUBDIRS}))
        self.enterContext(patch.object(server,"get_puzzle_bank"))
        self.enterContext(patch.object(server,"_store_turns"))
        self.enterContext(patch.object(server.MiaiModel,"get",return_value=SimpleNamespace(tag=server.MiaiModel.tag)))
        self.enterContext(patch.object(rp,"_round_decisions",side_effect=lambda rd,seats,*a:
                                  {s:[decision(2,2)] for s in seats}))
        self.queue=batch.Queue()
        self.enterContext(patch.object(batch,"queue",self.queue))
        self.addCleanup(self.queue.shutdown)

    def save(self,n):
        e=server._import_local_replay(raw(synced(n)))["entry"]
        rows=store._load_index_unlocked()
        for x in rows:
            if x["id"]==e["id"]:
                x["ledger_version"]="ledger-v2"
                e=x
        store._save_index_unlocked(rows)
        return e

    def test_historical_open_then_rescore_preserves_identity(self):
        old=self.save(1)
        before=store.INDEX_PATH.read_bytes()
        view=server.OpenSavedMajsoulReq(entry_id=old["id"],item_index=0,mode="puzzle")
        self.assertFalse(list(review_queue.items(old)))
        job=server.api_paipu_open_majsoul(view)
        self.assertTrue(job["historical"])
        self.assertEqual(job["items"],old["seats"][0]["bads"])
        self.assertEqual(store.INDEX_PATH.read_bytes(),before)
        position=study_progress.key_for(old,0,job["items"][0])
        updated=server.api_rescore(view)["entry"]
        self.assertFalse(batch.eligible(updated))
        self.assertEqual(updated["score_history"][0]["ledger_version"],"ledger-v2")
        self.assertEqual(position,study_progress.key_for(updated,0,updated["seats"][0]["bads"][0]))
        self.assertEqual(store.load_entry_bytes(old["id"])[1],raw(synced(1)))
        self.assertEqual(old["pov_seat"],updated["pov_seat"])

    def test_bounded_cancel_and_retry(self):
        a,b,c=[self.save(i) for i in range(1,4)]
        ids=[e["id"] for e in (a,b,c)]
        def submit(keys):
            return server.batch_start(batch.Selection(ids=keys,confirmed=True))
        with self.assertRaises(server.HTTPException):
            server.batch_start(batch.Selection(ids=ids,confirmed=False))
        started=threading.Event()
        finish=threading.Event()
        old=server._rescore
        def wait(*args,**kw):
            started.set()
            finish.wait(5)
            return old(*args,**kw)
        with patch.object(server,"_rescore",side_effect=wait):
            task=submit(ids)
            self.assertTrue(started.wait(3))
            with self.assertRaises(server.HTTPException):
                submit(ids)
            server.batch_stop(batch.Stop(job=task["job"]))
            finish.set()
            self.queue.thread.join(6)
        self.assertEqual(self.queue.status()["results"],[dict(id=ids[0],error="")])
        self.assertEqual(store.load_entry_bytes(ids[1])[0],b)
        with patch.object(server,"_rescore",side_effect=[ValueError(),None]) as score:
            submit([ids[1],ids[1],ids[2]])
            self.queue.thread.join(6)
            self.assertEqual(score.call_count,2)
        self.assertTrue(self.queue.status()["results"][0]["error"])
        submit([ids[1]])
        self.queue.thread.join(6)
        self.assertFalse(batch.eligible(store.load_entry_bytes(ids[1])[0]))
        store.delete_entry(ids[2])
        with self.assertRaises(server.HTTPException):
            submit([ids[2]])
        self.assertTrue(store.restore_entry(ids[2]))
        self.assertEqual(store.load_entry_bytes(ids[2])[0],c)

    def test_source_change_cancels_commit(self):
        old=self.save(1)
        before=store.INDEX_PATH.read_bytes()
        path=store.REPLAYS_DIR/old["rel_path"]
        original=server.evaluate_all_seats
        def swap(*a,**kw):
            path.write_bytes(b"{}")
            return original(*a,**kw)
        with patch.object(server,"evaluate_all_seats",side_effect=swap),self.assertRaises(server.HTTPException):
            server.api_rescore(server.OpenSavedMajsoulReq(entry_id=old["id"]))
        self.assertEqual(store.INDEX_PATH.read_bytes(),before)
