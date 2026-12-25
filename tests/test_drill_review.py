"""Synthetic boards and temporary storage only. Never award a practice item to the wrong seat."""
from contextlib import contextmanager
from datetime import date, timedelta
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import adaptive_plan as plan
import jade_course as jade
import growth_report
import paipu_store
import reasoning
import review_queue as queue
import study_progress as progress


class Drills(unittest.TestCase):
    def test_kuikae_physical_red_and_normal_five(self):
        board=dict(human_hand=["2s","3s","4s","5s","5sr","C"])
        m=dict(mjai_type="chi",consumed=["3s","4s"],pai="2s",q=9)
        q=dict(board=board,actions=[m,dict(mjai_type="none")])
        reasoning.prompts(q)
        self.assertEqual(q["post_call"],{"0":["C"]})
        self.assertEqual(len(board["human_hand"]),6)
        self.assertEqual(reasoning._after_call(board,dict(m,pai="3s",consumed=["2s","4s"])),["5s","5sr","C"])
        self.assertEqual(reasoning._after_call(board,dict(m,mjai_type="daiminkan")),[])

    def test_safety_depends_on_each_rival(self):
        b=dict(discards=[[],[],[dict(pai="5sr",called=True)],[]])
        o=dict(pai="5s",genbutsu_vs=[1,3])
        self.assertEqual(reasoning._safe(b,o,{1},{2,3}),{1,2})

    def test_strict_pass_vs_tie_and_open_shape(self):
        b=dict(round_label="南4局",seat_ranks=[4,3,1,2],scores=[15000,22800,32200,30000],
               riichi_declared=[False]*4,melds=[[],[],[],[]])
        p=dict(action_idx=37,q=0,mjai_type="dahai",pai="1m",shanten=4,ukeire=20)
        pz=dict(board=b,all_legal=[p])
        result=reasoning.explain(pz,[37],dict(shape=3,swing="tie"),37)
        self.assertEqual([r["passed"] for r in result["rows"]],[True,True])
        self.assertIsNone(reasoning.explain(pz,[37],{},37))
        self.assertNotIn("grade",result)

    def test_blind_action_index_not_rank_and_dama_break(self):
        a=dict(action_idx=90,q=0,mjai_type="reach",pai="1m",shanten=0,ukeire=5)
        b=dict(a,mjai_type="dahai",q=-2,shanten=1,action_idx=35)
        pz=dict(board=dict(melds=[[]]),all_legal=[a,b])
        out=reasoning.explain(pz,[35,90],dict(reach=1,plain=0,dama="all"),90)
        marks={r["title"]:r["passed"] for r in out["rows"]}
        self.assertTrue(marks["立直切牌"])
        self.assertFalse(marks["默听有役判断"])
        self.assertTrue(marks["最后的取舍"])
        self.assertTrue(jade.outstanding(dict(grade="ok",marked=0,reasoning=out)))

    def test_unequal_declarations_and_within_branch_losses(self):
        chi=dict(mjai_type="chi",label="吃",pai="3s",consumed=["1s","2s"],action_idx=150,q=-1)
        second=dict(chi,action_idx=151,q=-3,consumed=["4s","5s"])
        other=dict(mjai_type="none",label="跳过",action_idx=45,q=0)
        pz=dict(board={},all_legal=[other,chi,second])
        result=reasoning.explain(pz,[151,45,150],dict(aim="win"),151)
        self.assertIn("路线差 1.00 ＋ 路线内差 2.00",result["rows"][0]["text"])


class Practice(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(paipu_store,"REPLAYS_DIR",self.folder))
        self.raw=b"test replay"
        self.bad=dict(round_idx=1,ev_idx=9,actual_idx=21,topic=next(iter(queue.TOPICS)),
                      q_loss=3,actual="test",best="choice",label="东1局",turn=2)
        self.entry=dict(category="majsoul",source="majsoul",ruleset="mjsoul",pov_seat=1,
            id="mygame",score_version=queue.SCORE_VERSION,model_tag=queue.MiaiModel.tag,
            ledger_version=queue.LEDGER_VERSION,seats=[dict(seat=1,bads=[self.bad],by_topic={})])
        digest=hashlib.sha256(self.raw).hexdigest()
        self.ref=dict(hand=1,event=9,seat=1,digest=digest,topic="call",index=9001)
        self.q=dict(_jade=dict(entry_id="mygame",stamp=digest,ref=self.ref))
        self.r=dict(grade="ok",marked=False,primary=queue.MiaiModel.tag,teacher_version=queue.SCORE_VERSION,
                    chosen=7,gap=0,jade=dict(index=9001))
        @contextmanager
        def source(eid):
            yield self.entry,self.raw
        self.enterContext(patch.object(paipu_store,"locked_entry_bytes",source))

    def test_daily_same_hand_cannot_inflate_streak(self):
        queue.credit([self.q],[self.r])
        self.assertTrue(self.r["review_saved"])
        queue.credit([self.q],[self.r])
        self.assertFalse(self.r["review_saved"])
        self.assertEqual(next(iter(progress.read_all().values()))["streak"],1)

    def test_wrong_seat_modified_file_and_wrong_rubric(self):
        self.ref["seat"]=2
        queue.credit([self.q],[self.r])
        self.ref["seat"]=1
        queue.credit([self.q],[dict(self.r,teacher_version="old")])
        self.raw=b"changed"
        queue.credit([self.q],[self.r])
        self.assertFalse(progress.read_all())

    def test_plan_step_miss_does_not_change_grade_or_create_streak(self):
        self.r["reasoning"]=dict(rows=[dict(passed=False,title="直击点差")])
        queue.credit([self.q],[self.r])
        row=next(iter(progress.read_all().values()))
        self.assertEqual((row["verdict"],self.r["grade"]),("assisted","ok"))
        self.assertEqual(row["due"],str(date.today()+timedelta(days=1)))

    def test_current_projections_are_read_only(self):
        jade.save("test",0,[self.r],[False],[""],extra=[self.ref])
        before=(self.folder/"training.sqlite3").read_bytes()
        with patch.object(queue.analysis_cache,"source_bytes",return_value=self.raw):
            match=queue.prior([self.entry],{})
        self.assertEqual(next(iter(match.values()))["streak"],0)
        self.assertFalse(progress.read_all())
        self.assertEqual(growth_report._training()["call"]["first"]["n"],1)
        self.assertEqual(before,(self.folder/"training.sqlite3").read_bytes())

    def test_bounded_schedule_cache_isolates_menus(self):
        self.enterContext(patch.object(plan,"_recent",None))
        demo=plan.Schedule({}, {}, [], {}, {}, {}, 0, 0, 0, set())
        with patch.object(plan,"snapshot",return_value=demo) as spy:
            plan.for_training().cards[7]="private"
            self.assertFalse(plan.for_training().cards)
            self.assertEqual(spy.call_count,1)
            (self.folder/"study_progress.json").write_text("{}")
            plan.for_training()
            self.assertEqual(spy.call_count,2)
