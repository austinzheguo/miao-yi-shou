"""Offline regression tests for training follow-up, paired sampling and the idle queue."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pydantic import ValidationError
import coach_records
import intent_analyzer
from match_rollout import MatchStats
import paipu_store
import rollout_control as rc
import study_lab as lab
import transfer_report as tr


def stats(deltas):
    return {i:dict(intent_analyzer._empty_stats(), round_deltas=d, paired_count=len(d))
            for i,d in enumerate(deltas)}


class Sampling(unittest.TestCase):
    def test_fixed_valid_pairs_never_early_stop_and_resume_after_rejections(self):
        saved=[]
        pilot=rc.Pilot(fixed=True,seconds=30,smart=True,save=lambda *args:saved.append(args))
        self.assertFalse(pilot.seconds or pilot.smart)
        pilot.begin(stats([[],[]]),None,None,1,200)
        rows=stats([[100,200]*98,[0]*196])
        report={i:dict(n_rollouts=196) for i in rows}
        self.assertFalse(pilot.commit(201,rows,None,None,report))
        self.assertTrue(report[0]["smart"]["checks"][0]["clear"])
        restored=rc.Pilot(fixed=True,resume=json.loads(json.dumps(saved[0][0])))
        other=stats([[],[]])
        self.assertEqual(restored.begin(other,None,None,1,200),201)
        self.assertEqual(restored.valid,196)
        self.assertEqual(rows,other)
        rows=stats([[100,200]*100,[0]*200])
        report={i:dict(n_rollouts=200) for i in rows}
        self.assertTrue(restored.commit(205,rows,None,None,report))
        self.assertEqual(report[0]["smart"]["reason"],"complete")
        self.assertEqual(report[0]["smart"]["attempted"],205)

    def test_no_infinite_retry_or_fake_result_on_impossible_samples(self):
        pilot=rc.Pilot(fixed=True)
        rows=stats([[],[]])
        pilot.begin(rows,None,None,1,200)
        with self.assertRaisesRegex(ValueError,"0/200"):
            pilot.commit(32,rows,None,None,{i:dict(n_rollouts=0) for i in rows})
        self.assertIsNone(pilot.last)

    def test_minimum_pairs_and_all_alternatives(self):
        diff=[100,200]*16
        zero=[0]*32
        self.assertTrue(rc.evidence(stats([diff,zero]),None)[-1])
        for values in ([diff[:30],zero[:30]], [diff,diff], [[100]*32,zero],
                       [diff,zero,diff], [zero,[0]*30+[1000,-1000]]):
            self.assertFalse(rc.evidence(stats(values),None)[-1])

    def test_missing_pairs_cannot_force_an_early_stop(self):
        pilot=rc.Pilot()
        sample=stats([[0]*32,[100,200]*16])
        pilot.begin(sample,None,None,1,100)
        self.assertFalse(pilot.commit(40,sample,None,None,{0:{},1:{}}))
        self.assertTrue(pilot.commit(32,sample,None,None,{0:{},1:{}}))
        self.assertEqual(pilot.last[0]["smart"]["reason"],"clear")

    def test_match_difference_is_not_difference_in_points(self):
        sample=stats([[],[]])
        match=SimpleNamespace(finished=40,joint=Counter({(3,0):1,(1,3):18,(3,3):21}))
        n,choices,clear=rc.evidence(sample,match)
        self.assertEqual((n,choices[0]["changed"],choices[0]["mean"]),(40,19,42.5))
        self.assertTrue(clear)

    def test_serialized_checkpoint_preserves_integer_keys_and_pairing(self):
        state=stats([[1200,-800],[100,50]])
        state[0]["yaku_cnt"][13]=3
        state[1]["only_fourth"][0]=1
        data=json.loads(json.dumps(rc._pack(state,None,None)))
        restored=stats([[],[]])
        rc._restore(data,restored,None,None)
        self.assertEqual(restored,state)
        self.assertIsInstance(restored[0]["yaku_cnt"],Counter)

    def test_terminal_rng_and_joint_moments_resume(self):
        def model():
            return MatchStats([dict(action_idx=i) for i in (0,1)],1,"public","mjsoul")
        before,after=model(),model()
        rng=random.Random(121)
        before.attempted=before.finished=3
        before.joint[0,3]=3
        before.adjustment[0,3]=4
        before.squared[0,3]=8
        data=json.loads(json.dumps(rc._pack({},before,rng)))
        new=random.Random()
        rc._restore(data,{},after,new)
        self.assertEqual(before.report(),after.report())
        self.assertEqual(new.random(),rng.random())

    def test_budget_uses_last_complete_chunk_only(self):
        pilot=rc.Pilot(seconds=10)
        def run(control,cancel_check):
            control.last={0:{"smart":{"n":4}}}
            cancel_check()
        with patch.object(rc,"monotonic",side_effect=[0,11]):
            outcome=pilot.run(run)
        self.assertEqual(outcome,{0:{"smart":{"n":4,"reason":"time"}}})

    def test_cancel_before_timeout_does_not_publish_partial_result(self):
        self.assertIsNone(rc.Pilot(seconds=10).run(
            lambda cancel_check,control: None if cancel_check() else True,cancel_check=lambda:True))

    def test_mismatched_checkpoint_rejected(self):
        data=dict(seed=1,ids=[0,1],limit=10,match=False,offset=2)
        with self.assertRaises(ValueError):
            rc.Pilot(resume=data).begin(stats([[],[]]),None,None,1,50)


class Transfer(unittest.TestCase):
    def setUp(self):
        self.anchor=dict(day="2026-12-17",when=60,n=4,good=3,topic="guard")
        self.catalog=[dict(uuid=i,start_time=i) for i in reversed(range(121))]
        self.summaries={i:dict(counts={"guard":dict(n=10,bad=2)}) for i in range(121)}

    def test_windows_ignore_absent_and_equal_timestamp(self):
        before,after=tr.windows(self.catalog,self.anchor,20)
        self.assertEqual([x["uuid"] for x in before],list(range(59,39,-1)))
        self.assertEqual([x["uuid"] for x in after],list(range(61,81)))
        del self.summaries[65]
        w=tr.compare(self.anchor,self.catalog,self.summaries,20)
        self.assertEqual(w["after"]["ready"],19)
        self.assertFalse(w["ready"])
        self.assertFalse(w["review"])

    def test_legacy_date_skips_all_same_day(self):
        games=[{"start_time":datetime(2026,12,d,22).timestamp()} for d in [18,17,16]]
        x,y=tr.windows(games,dict(self.anchor,when=None),50)
        self.assertEqual((x,y),([games[2]],[games[0]]))

    def test_only_eligible_groups_affect_unopened_work(self):
        self.assertTrue(tr.compare(self.anchor,self.catalog,self.summaries,20)["review"])
        self.assertFalse(tr.compare(dict(self.anchor,good=1),self.catalog,self.summaries,20)["review"])
        self.summaries[70]["counts"]["guard"]["bad"]=0
        w=tr.compare(self.anchor,self.catalog,self.summaries,20)
        self.assertLess(w["delta"],0)
        self.assertFalse(w["review"])

    def test_zero_opportunities_are_unknown_not_zero_percent(self):
        for r in self.summaries.values():r["counts"]={}
        w=tr.compare(self.anchor,self.catalog,self.summaries,50)
        self.assertIsNone(w["delta"])
        self.assertFalse(w["ready"])


class Queue(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(paipu_store,"REPLAYS_DIR",root))
        self.enterContext(patch.object(lab,"worker",lab.Worker()))
        self.enterContext(patch.object(lab.worker,"start"))
        self.req=lab.Batch(items=[dict(entry="e",digest="a"*64,hand=1,event=1)])

    def test_no_db_before_first_job(self):
        self.assertFalse(lab.status()["jobs"])
        self.assertFalse(lab.path().exists())

    def test_duplicate_does_not_replace_completed_result(self):
        with patch.object(lab,"resolve",return_value=[("id",{})]):
            self.assertEqual(lab.add(self.req)["added"],1)
            with lab.db() as c:c.execute("UPDATE job SET state='ready',result='{}'")
            self.assertEqual(lab.add(self.req)["existing"],1)
            self.assertEqual(lab.status()["jobs"][0]["state"],"ready")
        lab.control(lab.Command(action="remove",key="id"))
        self.assertEqual(lab.status()["jobs"],[])

    def test_early_stopped_legacy_200_has_a_distinct_reusable_replacement(self):
        with patch.object(lab,"resolve",return_value=[("old",dict(limit=200))]):
            self.assertEqual(lab.add(self.req)["added"],1)
            with lab.db() as c:
                c.execute("UPDATE job SET state='ready',result=?", (json.dumps(dict(evidence=dict(n=60))),))
            self.assertEqual(lab.add(self.req)["added"],1)
            self.assertEqual(lab.add(self.req)["existing"],1)
            old=lab.status()["jobs"][1]
            self.assertEqual(old["id"],"old")
            self.assertEqual(old["result"]["evidence"]["n"],60)
            lab.control(lab.Command(action="remove",key="old"))
            self.assertEqual(lab.add(self.req)["existing"],1)

    def test_pause_is_persistent_and_distinct_from_activity(self):
        lab.control(lab.Command(action="pause"))
        self.assertTrue(lab.status()["paused"])
        lab.worker.touch()
        self.assertTrue(lab.status()["paused"])
        lab.control(lab.Command(action="resume"))
        self.assertFalse(lab.status()["paused"])
        self.assertTrue(lab.worker.busy(None))

    def test_invalid_batches_are_atomic(self):
        def fail(batch):
            yield "ok",{}
            raise ValueError
        with patch.object(lab,"resolve",fail),self.assertRaises(lab.HTTPException):
            lab.add(self.req)
        self.assertEqual(lab.status()["jobs"],[])
        with self.assertRaises(ValidationError):lab.Batch(items=self.req.items*31)

    def test_submission_clock_keeps_original_timestamp(self):
        with coach_records.db() as c:
            coach_records.mark_teacher(c,"s",[{}])
            original=c.execute("SELECT submitted FROM practice_clock").fetchone()
            self.assertTrue(original[0]>0)
            c.rollback()
            self.assertEqual(c.execute("SELECT count(*) FROM practice_clock").fetchone()[0],0)
