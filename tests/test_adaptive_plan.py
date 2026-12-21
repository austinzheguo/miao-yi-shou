"""Synthetic exercises only. No account connection or live training history."""
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import adaptive_plan as a
import jade_course as jade
import server


def make_pool():
    pools = {}
    for k in a.LESSONS:
        rows = []
        for n in range(150):
            digest = a.records.digest(k,n)
            ref = dict(index=a._item(digest,1,2),digest=digest,seat=1,hand=1,event=2,
                       dynamic=True,topic=k,turn=1,start=1)
            rows.append((ref,n%3!=0,n%2==0,n,n%3,"dahai"))
        pools[k] = rows
    return pools


class Adaptive(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        p = patch.object(a.paipu_store,"REPLAYS_DIR",Path(folder.name))
        p.start()
        self.addCleanup(p.stop)
        self.scenes = {k:dict(first=dict(n=100,bad=10),n=300,bad=30,hands=100,bad_games=6)
                       for k in a.LESSONS}
        self.t = a._signals([],[],{},[])
        self.pools = make_pool()

    def allocate(self,locked=None,cards=None,rows=None):
        stats = a.priorities(self.scenes,self.t)
        c = dict(cards or {})
        plan = a._allocate(c,locked or {},rows or [],self.pools,stats,set(c))
        return plan,c,Counter(c[plan[n][0]]["topic"] for n in range(1,25))

    def test_later_errors_and_training_each_change_allocations(self):
        plan,c,before = self.allocate()
        self.scenes["open"]["bad"] = 154
        _,_,after = self.allocate()
        self.assertGreater(after["open"],before["open"])
        self.t["call"].update(practiced=8,mistakes=6,marked=2)
        _,_,fail = self.allocate()
        self.assertGreater(fail["call"],after["call"])
        self.t["call"].update(mistakes=0,marked=0)
        _,_,good = self.allocate()
        self.assertLess(good["call"],fail["call"])

    def test_latest_per_question_including_hesitation_and_originals(self):
        key = "ABC"
        originals = [{"id":"open","cards":[{"board_hash":key}]}]
        old = [("august","",key,"bad","2026-01-01"),("august","",key,"ok","2026-01-02"),
               ("august_fresh","open","fresh","mid","2026-01-02")]
        rows = [dict(item=10,grade="bad",marked=False,day="2026-01-01"),
                dict(item=10,grade="ok",marked=True,day="2026-01-02")]
        t = a._signals(rows,old,{10:dict(topic="open")},originals)["open"]
        self.assertEqual(t,dict(practiced=3,mistakes=0,close=1,marked=1,unresolved=2))

    def test_no_leak_repeats_or_overweight_from_thin_samples(self):
        self.scenes["riichi"].update(hands=10,bad_games=1,bad=300)
        p,c,counts = self.allocate()
        self.assertEqual(sum(map(len,p.values())),108)
        self.assertEqual(len({a._hand(c[i]) for i in sum(p.values(),[])}),108)
        self.assertLessEqual(counts["riichi"],4)
        self.assertEqual(p,self.allocate()[0])
        for day in (13,14):
            self.assertEqual({c[i]["topic"] for i in p[2*day-1]+p[2*day]},set(a.LESSONS))
        self.assertTrue(all(len(p[n])==(4 if n<25 else 3) for n in p))

    def test_first_group_legacy_preserved_and_correction_delayed(self):
        fixed, old, _ = jade.book()
        rows = [dict(item=i,step=1,session="old",day="2026-01-01",marked=i==old[1][2],
                     grade="ok") for i in old[1]]
        lock = a._locked({},rows,dict(fixed))
        plan,c,_ = self.allocate(lock,fixed,rows)
        self.assertEqual(plan[1],old[1])
        repeats = [(n,i) for n,ids in plan.items() if n!=1 for i in ids if i in old[1]]
        self.assertEqual(len(repeats),1)
        self.assertEqual(repeats[0][1],old[1][2])
        self.assertIn(repeats[0][0],range(5,25))

    def test_pinned_refs_survive_reopen_and_simultaneous_change(self):
        plan,c,_ = self.allocate()
        data = a.Schedule(c,plan,[],{}, {},{},200,200,0,set())
        data.freeze(2)
        data.freeze(2)
        pins,rows,old = a._state()
        self.assertEqual(rows,[])
        self.assertEqual(old,[])
        rebuilt = {}
        self.assertEqual(a._locked(pins,rows,rebuilt)[2],plan[2])
        self.assertEqual(rebuilt[plan[2][0]],c[plan[2][0]])
        with self.assertRaises(ValueError):
            data.freeze(3)
        plan[2] = plan[3]
        with self.assertRaises(ValueError):
            data.freeze(2)
        pins[2][0]["event"]+=1
        with self.assertRaises(ValueError):
            a._locked(pins,rows,{})

    def test_no_local_data_keeps_old_assignments_with_explicit_fallback(self):
        with patch.object(a,"_sources",return_value=[]):
            schedule = a.snapshot()
            self.assertEqual(schedule.plan,jade.book()[1])
            menu = jade.catalog(schedule.library,schedule.rows,schedule)
        self.assertEqual(menu["adaptive"]["ready"],0)
        self.assertEqual(menu["adaptive"]["fallback"],28)
        self.assertFalse(menu["days"][0]["steps"][0]["ready"])
        for d in menu["days"][12:]:
            self.assertNotIn("skill",d)
            for g in d["steps"]:
                self.assertNotIn("skill",g)
                self.assertNotIn("label",g)

    def test_kan_is_not_a_discard_in_riichi_comparisons(self):
        import jade_lesson as lesson
        best = dict(mjai_type="dahai",pai="4p",shanten=1)
        kan = dict(mjai_type="ankan",consumed=["3m"]*4)
        pz = dict(all_legal=[best,kan])
        self.assertEqual(lesson._ron(pz,best,best),[])
        self.assertEqual(lesson._branches(pz,best,best),"")

    def test_desktop_priority_with_previous_builds(self):
        for upgraded,expected in ((None,False),(server.APP_VERSION,True)):
            with patch.object(server,"_local_version",side_effect=["5.5.0","5.6.0",upgraded]):
                self.assertEqual(server._desktop_target(),(8767,expected,"#training"))
