"""A focused review must produce the same data without loading every policy."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch, Mock

import miai_api as api
import miai_review as review
import paipu_store
from puzzle_gen import PuzzleBank


class FocusedReview(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(paipu_store, "REPLAYS_DIR", folder))
        self.addCleanup(api._bundle.cache_clear)
        self.records = [dict(uuid=str(i).zfill(12), start_time=1700000000+i, seat=i%4)
                        for i in range(200)]
        self.entries = {r["uuid"]:dict(id=str(i)) for i,r in enumerate(self.records)}
        self.enterContext(patch.object(api, "window", return_value=(self.records,self.entries)))

    def test_focused_game_and_full_endpoint_agree(self):
        ref = self.records[42]["uuid"]
        review.save(ref,dict(hands=[{"label":"东一局"}],
                             turns=[dict(options=[dict(label="切五索",prob=1,gap=0,type="dahai")])]))
        with patch.object(api,"pending",side_effect=lambda r,e:(e[r["uuid"]], b"abc",r["uuid"])) as pending:
            one = json.loads(api.library(ref,single=True).body)
            self.assertEqual(len(one["games"]),1)
            self.assertEqual(len(one["choices"]),200)
            self.assertEqual(pending.call_count,1)
            self.assertFalse(any("data" in row for row in one["choices"]))
            full = json.loads(api.library().body)
            self.assertEqual(full["games"][42],one["games"][0])
            self.assertEqual(len(full["games"]),200)
            self.assertNotIn("choices",full)

    def test_bad_ref_never_defaults_to_other_game(self):
        with patch.object(api,"pending") as pending:
            for ref in ["", "a1234", "abcdef123456"]:
                with self.assertRaises(api.HTTPException):
                    api.library(ref,single=True)
            self.records.append(self.records[0])
            with self.assertRaises(api.HTTPException):
                api.library(self.records[0]["uuid"],single=True)
            pending.assert_not_called()

    def test_immediate_review_reuses_verified_ledger_and_checks_identity(self):
        raw = b"game"
        ledger = dict(primary=review.MODEL, digest=review.sha(raw),pov_seat=0,decisions=[{}])
        entry = dict(pov_seat=0)
        with patch.object(review,"identity",return_value="one"), \
             patch.object(review,"validate") as check, \
             patch.object(review.cache,"_verify") as verify, \
             patch.object(review,"from_ledger",return_value=dict(hands=[{}],turns=[{}])) as build:
            for invalid in [None,dict(ledger,digest="different"),dict(ledger,pov_seat=1),dict(ledger,primary="old")]:
                with self.assertRaises(ValueError):
                    review.publish_scored({},entry,raw,{},invalid)
            self.assertFalse(review.location("one").exists())
            for _ in range(2):
                review.publish_scored({},entry,raw,{},ledger)
            check.assert_called_once_with(raw,{},12)
            verify.assert_called_once_with(entry,ledger["decisions"])
            build.assert_called_once_with({},ledger)
            self.assertTrue(review.read("one"))


class ForegroundPriority(unittest.TestCase):
    def test_running_analysis_yields_and_resumes_without_restarting(self):
        with patch("puzzle_gen.MiaiModel.get",return_value=Mock(hw_profile={"prefetch_depth": 1, "batch_rounds": 1})):
            bank=PuzzleBank()
        initial=threading.Event()
        resume=threading.Event()
        finished=threading.Event()
        calls=[]
        def simulate(job,*,cancel_check,on_partial):
            initial.set()
            resume.wait(3)
            calls.append(cancel_check())
            finished.set()
            return None
        with patch.object(bank,"_run_analysis",side_effect=simulate),patch.object(bank,"_publish_job"):
            worker=threading.Thread(target=bank._run_job,args=(dict(puzzle_id="test"),),daemon=True)
            worker.start()
            self.assertTrue(initial.wait(2))
            with bank.pause_background(review=True):
                resume.set()
                self.assertFalse(finished.wait(.1))
            self.assertTrue(finished.wait(2))
            worker.join(2)
        self.assertEqual(calls,[False])
