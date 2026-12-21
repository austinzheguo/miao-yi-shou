"""Regression tests for blind replay, timing, public information and snapshot integrity."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
import sequence_review as seq
import study_catalog


def card(n):
    return dict(public={"turn": n, "actions": [{"label": "左"}, {"label": "右"}]},
                keys=[2, 1], actual=2, reasons=["最后自由选择"], context=(), note="答后讲解",
                unit="call", facts="明牌", diagnoses={"2": dict(grade="ok", gap=0),
                                                    "1": dict(grade="bad", gap=2)},
                all_legal=[{"action_idx": 2}, {"action_idx": 1}])


class SequentialReplay(unittest.TestCase):
    def setUp(self):
        self.token = "t" * 30
        self.ticket = seq.Ticket([card(3), card(7)], {"label": "实战结算"})
        table = patch.object(seq, "_sessions", {self.token: self.ticket})
        table.start()
        self.addCleanup(table.stop)

    def pick(self, step, pick):
        return seq.answer(seq.Answer(token=self.token, step=step, pick=pick))

    def test_reveal_only_on_last_confirmation(self):
        first = seq._step(self.token, self.ticket, 0)
        self.assertEqual(set(first), {"token", "step", "total", "question"})
        self.assertEqual(first["question"]["turn"], 3)
        advance = self.pick(0, 1)
        self.assertEqual(advance["question"]["turn"], 7)
        self.assertEqual(set(advance["question"]), {"turn", "actions"})
        self.assertEqual(advance, self.pick(0, 1))
        self.assertNotIn("answers", advance)
        result = self.pick(1, 0)
        self.assertEqual(result, self.pick(1, 0))
        self.assertEqual([r["chosen"] for r in result["results"]], [1, 2])
        self.assertEqual(result["outcome"], self.ticket.outcome)
        self.assertEqual(self.ticket.picks, [1, 0])
        self.assertEqual(self.pick(0, 1), advance)

    def test_no_skipping_no_edit_after_next_river(self):
        for pair in [(1, 1), (0, 2)]:
            with self.assertRaises(HTTPException) as err:
                self.pick(*pair)
            self.assertEqual(err.exception.status_code, 409)
        self.assertEqual(self.ticket.picks, [])
        self.pick(0, 0)
        with self.assertRaises(HTTPException):
            self.pick(0, 1)
        self.assertEqual(self.ticket.picks, [0])
        self.ticket.until = 0
        with self.assertRaises(HTTPException) as err:
            self.pick(1, 0)
        self.assertEqual(err.exception.status_code, 410)

    def test_hand_list_has_no_score_or_evaluation(self):
        rd = dict(idx=2, label="东2局", events=[dict(type="hora")], paishan="hidden", deltas=[1000]*4)
        with patch.object(seq, "_read", return_value=({"rounds": [rd]}, {"name": "甲"}, "x"*64)):
            info = seq.hands(seq.Source(entry_id="a", seat=0))
            self.assertEqual(info["hands"], [{"hand": 2, "label": "东2局"}])
            with self.assertRaises(HTTPException):
                seq.start(seq.Start(entry_id="a", seat=0, hand=2, stamp="y"*64))

    def test_pressure_seen_only_after_the_event_and_from_the_correct_seat(self):
        events = [dict(type="start_kyoku"), dict(type="pon", actor=0), dict(type="chi", actor=2),
                  dict(type="kakan", actor=0), dict(type="reach_accepted", actor=3),
                  dict(type="dahai", actor=1)]
        contexts = seq._contexts(dict(events=events), 1, [dict(ev_idx=x) for x in [1, 2, 4, 5]])
        self.assertEqual(contexts[0], ((0, False),)*4)
        self.assertEqual(contexts[1][3], (1, False))
        self.assertEqual(contexts[2], ((0, False), (1, False), (0, False), (1, False)))
        self.assertEqual(contexts[3][2], (0, True))

    def test_teach_first_gap_response_previous_discard_and_last_choice(self):
        rows = [dict(kind=k, topic="pressure", is_bad=i==1)
                for i,k in enumerate(["dahai", "dahai", "dahai", "pass", "dahai"])]
        status = ((0, False), (0, True), (0, False), (0, False))
        picked = seq._select(rows, [status]*len(rows))
        self.assertEqual(list(picked), [0, 1, 2, 4])
        self.assertIn("首次明显分歧", picked[1])
        self.assertEqual(seq._select([], []), {})
        self.assertEqual(seq._select(rows[:1], [status])[0], ["威胁变化", "最后自由选择"])

    def test_new_threat_reaction_also_reviews_subsequent_discard(self):
        rows = [dict(kind="pass" if i==0 else "dahai", topic="call" if i==0 else "pressure", is_bad=False)
                for i in range(5)]
        status = ((0, False), (2, False), (0, False), (0, False))
        self.assertEqual(list(seq._select(rows, [status]*5)), [0, 1, 3, 4])

    def test_result_labels_both_winners_and_uses_net_change(self):
        rd = dict(events=[dict(type="start_kyoku"),dict(type="reach", actor=2),
                          dict(type="dahai", actor=2), dict(type="dahai", actor=2),
                          dict(type="hora", actor=0, target=2), dict(type="hora", actor=1, target=2)],
                  deltas=[1000,2000,-3000,0])
        o = seq._outcome(rd, 2, [dict(kind="reach", ev_idx=1, is_bad=False, is_match=True)])
        self.assertEqual(o["label"], "放铳给对家、上家")
        self.assertEqual(o["net"], -3000)
        self.assertTrue(o["later_discards"])
        self.assertEqual(o["bad"], 0)
        self.assertEqual(o["wall"], "reconstructed")

    def test_incomplete_lessons_do_not_disable_replay_library(self):
        with patch.object(seq, "_LESSONS") as source:
            for invalid in ('[{}]', 'null', 'bad', '[{"notes":[["bad"]]}]'):
                source.read_text.return_value = invalid
                self.assertEqual(seq._lessons(), [])
                self.assertEqual(seq.featured([]), [])

    def test_playlist_has_no_hidden_answers_and_requires_same_view(self):
        import hashlib
        sample = {"source": hashlib.sha256(b"demo").hexdigest()[:16], "pov": 2,
                  "hand": 3, "name":"东三", "notes":["secret"]}
        row = dict(category="majsoul", id="entry", ms_uuid="demo", pov_seat=2, source="majsoul",
                   ruleset="mjsoul", score_version=seq.SCORE_VERSION,
                   model_tag=seq.MiaiModel.tag, ledger_version=seq.LEDGER_VERSION)
        with patch.object(seq, "_lessons", return_value=[sample]):
            self.assertEqual(seq.featured([row]), [dict(entry_id="entry", seat=2, hand=3, name="东三")])
            self.assertEqual(seq.featured([dict(row, pov_seat=1)]), [])
            self.assertEqual(seq.featured([dict(row, converted=True)]), [])


class Catalog(unittest.TestCase):
    def setUp(self):
        self.row = dict(seat=3, uuid="12345678-aaaa", start_time=1770000000)
        self.data = dict(account_id=98765432, room_id=12, game_mode="4p-red-half",
                         as_of="2026-12-17", records=[self.row])

    def test_catalog_dedup_and_privacy(self):
        other = dict(self.row, uuid="abcde-12345", start_time=1780000000)
        value = study_catalog._catalog(dict(self.data, records=[self.row,other,self.row]))
        self.assertNotIn("account_id", value)
        self.assertNotIn("98765432", json.dumps(value))
        self.assertEqual(value["records"], [other, self.row])

    def test_conflicting_or_corrupt_snapshot_does_not_break_local_library(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "study-catalogs.json"
            with patch.object(study_catalog, "PATH", path):
                self.assertEqual(study_catalog.load(), {"study_catalogs": []})
                for bad in ("{", json.dumps([self.data,self.data]),
                            json.dumps([dict(self.data, records=[self.row,dict(self.row,seat=0)])])):
                    path.write_text(bad, encoding="utf8")
                    self.assertIn("study_catalog_error", study_catalog.load())
                    self.assertEqual(study_catalog.load()["study_catalogs"], [])


if __name__ == "__main__":
    unittest.main()
