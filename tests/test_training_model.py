"""Contract for the shared grading view. No model, network, or user data needed."""
import copy
import json
import sqlite3
import unittest
from unittest.mock import patch

import coach
import jade_course
import training_model as tm


def card():
    legal=[dict(label=f"cut{i}",mjai_type="dahai",pai=str(i+1)+"m",q=-i,
                action_idx=i,option_key=i,is_actual=i==3) for i in range(6)]
    return dict(board=dict(human_hand=["1m","2m","3m","4m","5m","6m"]),
                turn=3,shanten=2,waits=[],at_furiten=False,replay={"game_mode":"4p-red-half"},
                mode="single",all_legal=legal,ranked=legal[:4],options=legal[:4])


class SharedTeacher(unittest.TestCase):
    def test_same_policy_for_archive_and_answers(self):
        turn=dict(hand=1,event=4,actual=1,best=0,options=[dict(label="A",idx=2,prob=.999),
            dict(label="B",idx=3,prob=.001)])
        d=tm.decision(dict(round_idx=1,ev_idx=4,actual_label="B"),turn)
        self.assertTrue(d["is_bad"])
        self.assertEqual(d["q_loss"],2)
        self.assertEqual(d["best_label"],"A")
        with self.assertRaises(ValueError):
            tm.decision(dict(round_idx=1,ev_idx=3,actual_label="B"),turn)

    def test_thresholds_and_missing_alternatives(self):
        self.assertEqual(tm.loss(.3,.5),.4)
        self.assertGreater(tm.loss(.009,.8),1)
        self.assertLess(tm.loss(.01,.8),1)
        with self.assertRaises(ValueError):tm.make_policy([dict(label="a",prob=.3)],0)
        with self.assertRaises(ValueError):tm.make_policy([dict(label="a",prob=.5)]*2,0)

    def test_pending_excluded_from_training(self):
        ledger=dict(primary=tm.TAG,decisions=[dict(primary=tm.TAG,pending_teacher=True)])
        self.assertNotIn("primary",tm.ledger({},ledger)["decisions"][0])
        self.assertIn("primary",ledger["decisions"][0])

    def test_original_records_remain_readable_and_new_grades_are_idempotent(self):
        c=sqlite3.connect(":memory:",isolation_level=None)
        self.addCleanup(c.close)
        jade_course._table(c)
        c.execute("INSERT INTO jade_answers VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (jade_course.SCOPE,"old",0,"2026-10-01",1,22,1,"bad",2,1,"原笔记"))
        prior=jade_course.history_from(c)
        with patch.object(jade_course.records,"db",return_value=c):
            r=dict(jade=dict(index=33),chosen=1,grade="ok",gap=0,primary=tm.TAG,teacher_version=tm.VERSION)
            for _ in range(2):
                jade_course.save("new",0,[r],[False],["新笔记"],extra=[dict(index=33)])
        history=jade_course.history_from(c)
        self.assertEqual(len(history),2)
        self.assertEqual(history[:1],prior)
        self.assertEqual(history[1]["primary"],tm.TAG)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM jade_extra").fetchone()[0],1)
