"""Public-only evidence, trial isolation, adaptive weighting and queue bounds."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import coach_records
import jade_course
import paipu_store
import review_reasons as rr
import study_lab


def option(pai, sh=1, ukeire=11):
    return dict(pai=pai,mjai_type="dahai",shanten=sh,ukeire=ukeire)


class PublicEvidence(TestCase):
    def setUp(self):
        self.board=dict(discards=[[],[],[],[{"pai":"3m"}]],melds=[[],[],[],[{"type":"pon"}]*2],
                        riichi_declared=[False]*4,dora_tiles=["N"])

    def test_prior_discard_only_during_uninterrupted_pass(self):
        events=[dict(type="dahai",actor=0,pai="5sr"),dict(type="tsumo",actor=1)]
        self.assertEqual(rr.passing(events,1),"5sr")
        self.assertIsNone(rr.passing(events,2))
        self.assertIsNone(rr.passing([events[0],dict(type="pon",actor=1)],1))
        self.assertIsNone(rr.passing([events[0],dict(type="ankan",actor=1),events[1]],1))
        self.board["discards"][3].append({"pai":"5sr"})
        self.assertEqual(rr.coverage(self.board,option("5s"),"5sr"),({3},{1,2}))
        self.assertEqual(rr.coverage(self.board,option("5s"),None),({3},set()))

    def test_substitution_and_cost_of_retreat(self):
        a,b=option("7m"),option("3m")
        self.assertEqual(rr.classify(self.board,a,b,"3m"),"substitute")
        self.assertEqual(rr.classify(self.board,option("3m",2),a),"defend")
        self.assertNotEqual(rr.classify(self.board,a,option("3m",2)),"substitute")
        self.board["dora_tiles"]=["3m"]
        self.assertEqual(rr.classify(self.board,a,b),"value")

    def test_window_two_players_and_riichi(self):
        self.board["melds"][2]=[{"type":"chi"}]*2
        self.board["discards"][2]=[{"pai":"4m"}]
        a,b=option("4m",2,27),option("3m",2,15)
        self.assertEqual(rr.classify(self.board,a,b,"3m"),"window")
        self.assertEqual(rr.classify(self.board,a,b),"multiple")
        b["mjai_type"]="reach"
        self.assertEqual(rr.classify(self.board,a,b),"riichi")

    def test_recent_attempt_overrides_old_error_and_cap(self):
        def measure(rows):
            stats={"guard":{"weight":1.0}}
            cards={i:dict(topic="guard") for i in range(10)}
            pool={"guard":[(dict(index=1),True),(dict(index=2),True)]}
            rr.weight(stats,pool,rows,cards,{1:"substitute",2:"quality"})
            return stats["guard"]
        old=dict(item=1,grade="bad",cue="substitute")
        self.assertEqual(measure([old,old])["cue"]["boost"],4)
        self.assertEqual(measure([old,dict(item=1,grade="ok")])["cue"]["boost"],0)
        self.assertAlmostEqual(measure([dict(old,item=i) for i in range(10)])["weight"],1.15)


class StoredEvidence(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ctx=patch.object(paipu_store,"REPLAYS_DIR",Path(tmp.name))
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_grade_retry_and_legacy(self):
        a=dict(jade={"index":1},chosen=3,grade="bad",gap=9,cue="substitute")
        for _ in range(2):
            jade_course.save("test-token",1,[a],[False],[""])
        self.assertEqual([r["cue"] for r in jade_course.history()],["substitute"])
        jade_course.save("test-token-2",1,[dict(a,cue=None)],[False],[""])
        self.assertNotIn("cue",jade_course.history()[-1])

    def test_recheck_is_optional_and_never_chains(self):
        source=dict(limit=50,horizon="hand",digest="d",entry="entry",hand=2,event=9)
        res=dict(evidence=dict(n=50,checks=[dict(mean=-712,se=267.1)]))
        with study_lab.db() as c:
            def run(**kw):
                study_lab.maybe_review(c,dict(source,**kw),res)
                return c.execute("SELECT id FROM job").fetchall()
            self.assertFalse(run())
            c.execute("UPDATE recheck SET enabled=1")
            self.assertFalse(run(trial=True))
            self.assertFalse(run(horizon="match"))
            self.assertFalse(run(limit=100))
            self.assertEqual(len(run()),1)
            self.assertEqual(len(run()),1)
            self.assertEqual(run()[0][0],coach_records.digest(dict(limit=200,horizon="hand",entry="entry",hand=2,event=9)))
            self.assertEqual(len(run(limit=200)),1)
        q=study_lab.status()
        self.assertTrue(q["auto"])
        self.assertEqual(q["jobs"][0]["info"]["limit"],200)
