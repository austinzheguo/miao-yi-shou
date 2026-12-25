"""Jade South curriculum invariants. No original replays or GPU required."""
from pathlib import Path
import unittest
import tempfile
from unittest.mock import patch
from datetime import date, timedelta
from collections import Counter
from fastapi import HTTPException
from pydantic import ValidationError

import coach
import coach_records
import jade_course as j
import jade_lesson as lesson
import paipu_store


class Plan(unittest.TestCase):
    def setUp(self):
        self.cards, self.plan, self.more = j.book()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.object(paipu_store,"REPLAYS_DIR",Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_per_match_and_holdout(self):
        self.assertEqual(set(self.cards),set(range(1,201)))
        self.assertEqual(len(set(v["digest"] for v in self.cards.values())),200)
        plan = sum(self.plan.values(),[])
        self.assertEqual(len(plan),108)
        self.assertEqual(len(set(plan)),80)
        self.assertEqual(Counter(Counter(plan).values()), {3:14,1:66})
        seen = set()
        for day in range(1,15):
            pack = self.plan[2*day-1]+self.plan[2*day]
            self.assertEqual(len(set(pack)),8 if day<=12 else 6)
            if day<=9:
                code="ABC"[(day-1)//3]
                self.assertTrue(all(self.cards[i]["topic"]==j.TOPICS[code][0] for i in pack))
                self.assertEqual(sum("case" in self.cards[i] for i in pack),4 if code=="A" else 5)
            else:
                self.assertFalse(seen.intersection(pack))
            seen.update(pack)
        self.assertEqual(set(sum(self.more.values(),[])),set(self.cards)-seen)
        for i in seen:
            card = self.cards[i]
            if "case" in card:
                self.assertEqual(len(card["case"]["body"]),3)
            else:
                self.assertGreater(len(card["note"]),40)
                self.assertGreater(len(card["tip"]),10)

    def record(self,step,token,grade="ok",flag=False,ids=None):
        items=ids or self.plan[step]
        n=len(items)
        j.save(token,step,[dict(jade=dict(index=i),chosen=3,grade=grade,gap=0.1)for i in items],
               [flag]*n,["理由"]*n)

    def test_submit_is_atomic_and_isolated(self):
        self.record(1,"first")
        self.record(1,"first")
        with self.assertRaises(ValueError):
            self.record(1,"first",flag=True)
        self.assertEqual(len(j.history()),4)
        self.assertEqual(coach_records.stats(),[])
        self.assertEqual(j.catalog(self.cards,j.history())["completed"],4)
        self.record(1,"again","bad")
        d=j.catalog(self.cards,j.history())
        self.assertEqual((d["completed"],d["first"]["good"],d["repeat"]["bad"]),(4,4,4))
        ids,saved,*_=j.select(coach.JadeStart(kind="read",step=1),self.cards,j.history())
        self.assertEqual([r["item"]for r in saved],ids)
        self.assertTrue(all(r["grade"]=="bad" for r in saved))

    def test_mark_correct_then_clean(self):
        self.record(1,"doubt",flag=True)
        rows=j.history()
        rows[0]["day"]=(date.today()-timedelta(days=1)).isoformat()
        d=j.catalog(self.cards,rows)
        self.assertEqual((d["review"],d["due"]),(4,1))
        ids,*_=j.select(coach.JadeStart(kind="review"),self.cards,rows)
        self.assertEqual(ids[0],rows[0]["item"])
        self.record(0,"again",ids=ids)
        d=j.catalog(self.cards,j.history())
        self.assertEqual((d["review"],d["completed"],d["next"]),(0,4,2))

    def test_no_early_read_or_missing_replacement(self):
        with self.assertRaises(ValueError):
            j.select(coach.JadeStart(kind="read",step=25),self.cards,[])
        with self.assertRaises(ValueError):
            j.select(coach.JadeStart(kind="plan",step=1),{},[])
        for code in j.TOPICS:
            req=coach.JadeStart(kind="extra",topic=code)
            ids,*_=j.select(req,self.cards,[])
            self.assertFalse(set(ids)&set(sum(self.plan.values(),[])))
            self.record(0,code,ids=ids)
            again,*_=j.select(req,self.cards,j.history())
            self.assertFalse(set(ids)&set(again))
        with self.assertRaises(ValidationError):
            coach.JadeStart(kind="plan",step=True)

    def test_twenty_eight_packs(self):
        for n in self.plan:
            self.record(n,f"group{n}")
        d=j.catalog(self.cards,j.history())
        self.assertIsNone(d["next"])
        self.assertEqual((d["days_done"],d["first"]["n"],d["repeat"]["n"],d["exam"]["n"]),(14,80,28,12))

    def test_cannot_grade_archived_ticket(self):
        token="Z"*36
        with patch.object(coach,"_sessions",{token:dict(until=float("inf"),archive=True)}):
            with self.assertRaises(HTTPException):
                coach.submit(coach.Submit(token=token,picks=[0]))
        self.assertEqual(j.history(),[])


def board(hand,wind="南"):
    return dict(human_hand=hand.split(),melds=[[],[],[],[]],discards=[[],[],[],[]],
                round_label="东一局",seat_winds=[wind],dora_markers=["S"])


class Explanations(unittest.TestCase):
    def test_shortcut_distinguishes_upgraded_files_from_running_service(self):
        import server
        for versions, expected in (
            ([None,None,None],(8765,False,"")),
            ([None,"5.4.1",None],(8765,False,"")),
            ([None,None,server.APP_VERSION],(8767,True,"#training")),
            ([None,server.APP_VERSION],(8766,True,"#training")),
            ([server.APP_VERSION],(8765,True,"")),
            (["5.4.1",None,None],(8766,False,"#training")),
            (["5.4.1",server.APP_VERSION],(8766,True,"#training"))):
            with patch.object(server,"_local_version",side_effect=versions):
                self.assertEqual(server._desktop_target(),expected)
        with patch.object(server,"_local_version",side_effect=["5.4.1","5.4.0","5.6.0"]):
            with self.assertRaises(SystemExit):
                server._desktop_target()

    def test_shortcut_opens_browser_only_after_installed_version_responds(self):
        import server
        with patch.object(server,"_local_version",side_effect=[None,"5.4.1",server.APP_VERSION]) as probe, \
             patch.object(server.time,"sleep"), patch.object(server.webbrowser,"open") as browser:
            server._open_browser_when_ready(8766,"#jade14")
        self.assertEqual(probe.call_count,3)
        browser.assert_called_once_with("http://127.0.0.1:8766/#jade14")

    def test_ron_rank_counts_bets_once_and_respects_furiten(self):
        scores=[19600,18400,19600,42400]
        waits=[dict(tile="4s",dama=2000,reach=3900)]
        def explain(furiten=False, sticks=0):
            return lesson._ron_rank(scores,1,dict(honba=0,kyotaku=sticks),waits,furiten)
        self.assertIn("任一家",explain())
        self.assertIn("都排第 2 位",explain())
        self.assertIn("振听",explain(True))
        scores[1]=17000
        self.assertIn("默听第 4 位，立直第 2 位",explain())
        self.assertIn("都排第 2 位",explain(sticks=1))
        self.assertEqual(scores[1],17000)

    def test_plain_and_red_wait_without_yaku(self):
        b=board("1m 1m 4m 6m 5pr 5p 5p 8p 8p 8p 2s 3s 4s 4s","东")
        m=dict(shanten=0,pai="4s",effective_tiles=[dict(pai="5m",rem=4)])
        r=lesson.ron_table(b,m)
        self.assertEqual([(x["left"],x["dama"],x["reach"])for x in r],[(3,0,3900),(1,0,7700)])
        b["discards"][1].append(dict(pai="5mr",called=False))
        m["effective_tiles"][0]["rem"]=3
        self.assertEqual(len(lesson.ron_table(b,m)),1)

    def test_wait_specific_yaku(self):
        b=board("1m 2m 3m 5pr 6p 7p 1s 2s 2s 3s 3s 5sr 9s 9s","西")
        m=dict(shanten=0,pai="5sr",effective_tiles=[dict(pai="1s",rem=2),dict(pai="4s",rem=4)])
        one,four=lesson.ron_table(b,m)
        self.assertEqual((one["dama"],four["dama"]),(3900,2000))
        self.assertIn("一杯口",one["yaku"])
        self.assertNotIn("一杯口",four["yaku"])

    def test_two_riichi_require_two_covers(self):
        a,b,c=[dict(action_idx=i,pai=t,mjai_type="dahai",genbutsu_vs=cov,
                    shanten=1,ukeire=n,q_diff=i*.4) for i,(t,cov,n) in
               enumerate([("5mr",[2],16),("3s",[1,2],12),("4s",[],10)])]
        pz=dict(board=dict(riichi_declared=[False,True,True,False]),all_legal=[a,b,c])
        routes=lesson._compare_routes(pz,"guard",a,c,c)
        self.assertIn("少 4 枚",routes["guide"])
        self.assertEqual(routes["rows"][0]["covers"],["对家"])
        self.assertEqual(lesson._safe({"discards":[[],[{"pai":"5m"}],[],[]]},"threat",[1,2],a),[1])


if __name__=="__main__":
    unittest.main()
