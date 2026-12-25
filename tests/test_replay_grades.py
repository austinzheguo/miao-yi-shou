"""Library counts, selected queues and thresholds must stay in agreement."""
import unittest
from unittest.mock import patch
import miai_live
import training_model as tm
import paipu_store


def turn(p, gap, **changes):
    row=dict(hand=1, event=1, turn=1, actual=1, best=0,
             options=[dict(label="A",prob=1-p,gap=0),dict(label="B",prob=p,gap=gap)])
    row.update(changes)
    return row


class GradeTests(unittest.TestCase):
    def test_boundary(self):
        self.assertEqual(tm.turn_grade(turn(.00999999,1.01)),"low")
        self.assertEqual(tm.turn_grade(turn(.01,.98)),"mid")
        self.assertEqual(tm.turn_grade(turn(.25,.39999)),"near")
        self.assertEqual(tm.turn_grade(turn(.25,.40)),"mid")
        self.assertEqual(tm.turn_grade(turn(.005,1.4,actual=0)),"hit")
        self.assertEqual(tm.turn_grade(turn(.002,1.9,delayed=True)),"pending")

    def test_same_grade_selection_and_count(self):
        turns=[turn(.001,2),turn(.1,.888),turn(.43,.245),turn(.07,.90,actual=0),
               turn(.0001,3,delayed=True),turn(.01,.98)]
        index={(1,i):row for i,row in enumerate(turns,1)}
        with patch.object(tm.engine,"read",return_value=dict(turns=turns)),patch.object(tm,"archive",return_value=index):
            summary=tm._summary("tests-grades",1,2)
            self.assertEqual([summary[k] for k in ("bad","mid","near","hit","waiting","count")],[1,2,1,1,1,5])
            def load(g):
                return miai_live.personal_job(dict(pov_seat=1,source="majsoul"),
                      dict(rounds=[dict(idx=1,label="east")]),b"x",1,g)[0]
            self.assertEqual([x["ev_idx"] for x in load("low")],[1])
            self.assertEqual([x["ev_idx"] for x in load("mid")],[2,6])
            with self.assertRaises(ValueError):
                load("all")

    def test_separate_archive_columns_and_no_fake_zero_for_old_rows(self):
        data=dict(ev_idx=7,q_loss=1.9,step=12)
        rd=dict(idx=1,bad_moves=[data])
        old=paipu_store._compact_seats([dict(rounds=[rd])])[0]
        self.assertNotIn("improvements",old)
        new=paipu_store._compact_seats([dict(rounds=[dict(rd,mid_moves=[dict(data,step=9,q_loss=.43)])])])[0]
        self.assertEqual(new["bad_count"],1)
        self.assertEqual(new["bads"],old["bads"])
        self.assertEqual(new["improvements"][0]["step"],9)
