"""Strict, separate fresh/check paths for the personal lessons, without a JVM or user files."""
from collections import OrderedDict
from contextlib import nullcontext
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException

import august_course as course
import coach
import coach_records as records
import paipu_store
import similar_drills as sim

if __package__:
    from .test_similar_drills import action, question, snap
else:
    from test_similar_drills import action, question, snap


def sample(seed, *, ours=0, lower=2, across=0, reach=False, cuts=None):
    row = snap(seed, cuts or [action(2, "dahai"), action(4, "dahai", 1, "5m")], pressure=reach)
    row["replay"]["game_mode"] = "4p-red-half"
    b = row["board"]
    b["scores"] = [19500, 15000, 35500, 30000]
    b["kyotaku"] = 0
    for seat, n in enumerate((ours, lower, across)):
        b["melds"][seat] = [dict(type="chi", tiles=["1s", "2s", "3s"]) for _ in range(n)]
    return row


def new_puzzle(row):
    pz = question(row)
    for move in pz["all_legal"]:
        move["label"] = move["pai"]
    return pz


class TransferCriteria(unittest.TestCase):
    def test_own_open_and_visible_threat_are_separate_conditions(self):
        self.assertFalse(sim._course_match("open", sample(1)))
        self.assertFalse(sim._course_match("open", sample(1, ours=1, lower=1)))
        self.assertTrue(sim._course_match("open", sample(1, ours=1)))
        self.assertTrue(sim._course_match("open", sample(1, ours=1, lower=0, reach=True)))
        self.assertTrue(sim._course_match("threat", sample(1)))
        self.assertFalse(sim._course_match("threat", sample(1, lower=1, across=1)))
        self.assertFalse(sim._course_match("threat", sample(1, reach=True)))
        self.assertFalse(sim._course_match("guard", sample(1)))
        self.assertTrue(sim._course_match("guard", sample(1, reach=True)))
        self.assertFalse(sim._course_match("guard", sample(1, reach=True, ours=1)))
        concealed = sample(1, ours=1)
        concealed["board"]["melds"][0][0]["type"] = "ankan"
        concealed["board"]["melds"][1][0]["type"] = "ankan"
        for unit in ("open", "threat"):
            self.assertFalse(sim._course_match(unit, concealed))

    def test_concrete_first_call_riichi_and_endgame_conditions(self):
        for unit, moves in [("call", [action(41, "pon"), action(45, "none", .7)]),
                            ("riichi", [action(102, "reach"), action(2, "dahai", .41)])]:
            self.assertTrue(sim._course_match(unit, sample(1, cuts=moves)))
            self.assertFalse(sim._course_match(unit, sample(1, cuts=moves, ours=1)))
            moves[1]["q"] = -.39
            self.assertFalse(sim._course_match(unit, sample(1, cuts=moves)))
        row = sample(1)
        self.assertTrue(sim._course_match("place", row))
        row["board"]["round_label"] = "南3局"
        self.assertTrue(sim._course_match("place", row))
        row["board"]["seat_ranks"] = [2, 4, 1, 3]
        self.assertFalse(sim._course_match("place", row))
        row["board"]["seat_ranks"] = [3, 4, 1, 2]
        row["board"]["round_label"] = "南2局"
        self.assertFalse(sim._course_match("place", row))
        row["replay"]["ruleset"] = "tenhou"
        self.assertFalse(sim._course_match("threat", row))

    def test_no_fallback_no_adjacent_turn_and_no_unseen_label_for_original_tiles(self):
        bank = SimpleNamespace(_stopping=False, _batch_rounds=8)
        pool = [sample(1, reach=True), sample(2), sample(3), sample(4), sample(5)]
        pool[-1]["replay"]["seed"] = 4
        bank._rollout_batch_rounds = Mock(side_effect=lambda **kw: [([], row) for row in pool])
        blocked = {sim.fingerprint(sample(2)), sim.deal_key(sample(3))}
        with patch.object(sim, "_preview", side_effect=lambda _, row: new_puzzle(row)):
            self.assertEqual(sim.course_set(bank, "threat", blocked), [])
            pool.append(sample(6))
            pair = sim.course_set(bank, "threat", blocked)
            self.assertEqual({x["replay"]["seed"] for x in pair}, {4, 6})
            self.assertEqual(sim.course_set(bank, "guard", set()), [])
            cuts = [action(2, "dahai", genbutsu_vs=[1]), action(4, "dahai", 1, "5m")]
            pool += [sample(i, reach=True, lower=0, cuts=cuts) for i in (7, 8)]
            self.assertEqual(len(sim.course_set(bank, "guard", set())), 2)

    def test_general_near_match_cannot_confuse_closed_with_open(self):
        a, b = map(new_puzzle, (sample(1), sample(2, ours=1)))
        expl = sim._explain(a, b, "pressure", "pressure_open", True)
        self.assertEqual(expl["level"], "topic")
        self.assertIn("门清 → 已副露", expl["differences"])

    def test_feedback_only_mentions_visible_melds_and_counts_red_and_repeated_indicators(self):
        item = new_puzzle(sample(1))
        b = item["board"]
        b["oya"] = 0
        b["seat_winds"] = ["东", "南", "西", "北"]
        b["melds"][1] = [dict(type="pon", tiles=["S"] * 3),
                         dict(type="chi", tiles=["4m", "5mr", "6m"])]
        b["melds"][2] = [dict(type="pon", tiles=["F"] * 3)]
        b["dora_tiles"] = ["5m", "5m", "F"]
        b["ura_markers"] = ["S"]
        item["_course"] = dict(unit="threat", title="threat", guide="guide")
        facts = course.transfer_lesson(item)["facts"]
        self.assertIn("连风南刻，可见宝牌加 3 番", facts)
        self.assertIn("发刻，可见宝牌加 3 番", facts)
        self.assertIn("听牌仍未知", facts)
        item["_course"]["unit"] = "place"
        self.assertIn("领先下家 4,500 点", course.transfer_lesson(item)["facts"])
        b["scores"][0] = 15000
        self.assertIn("与下家同点", course.transfer_lesson(item)["facts"])


class TransferSession(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(paipu_store, "REPLAYS_DIR", root))
        self.enterContext(patch.object(coach, "_sessions", OrderedDict()))
        bank = SimpleNamespace(pause_background=nullcontext)
        self.enterContext(patch.object(coach, "get_puzzle_bank", return_value=bank))
        self.unit = dict(id="threat", title="course title", guide="course guide", available=1)
        self.r = dict(focus="threat", level="orig", grade="bad", gap=2, topic="pressure")
        self.library = {"threat": (self.unit, [(0, None, "archive", {
            "source": "short-id", "pov": 0, "round_idx": 4, "ev_idx": 1,
            "board_hash": records.digest(sample(1)["board"])[:20]})])}
        self.enterContext(patch.object(course, "_library", return_value=self.library))
        self.enterContext(patch.object(coach, "_read", return_value=({}, b"", {}, "")))
        self.enterContext(patch.object(course, "_reference", return_value=("short-id", 0)))
        game = dict(rounds=[dict(idx=4, events=["public", "future"])])
        self.enterContext(patch.object(course, "load_paipu_bytes", return_value=game))
        self.rebuild = self.enterContext(patch.object(course, "reconstruct_kyoku_state"))
        self.enterContext(patch.object(course, "rotate_kyoku_state", return_value=sample(1)["board"]))
        self.generator = self.enterContext(patch.object(sim, "course_set"))
        self.candidates(2, 3)

    def candidates(self, *seeds):
        self.generator.return_value = [new_puzzle(sample(s)) for s in seeds]

    def start(self, **opts):
        return coach.august_transfer(coach.AugustTransfer(**opts))

    def submit(self, ticket, **opts):
        return coach.submit(coach.Submit(token=ticket["token"], picks=[0, 1], **opts))

    def age(self):
        with records.db() as c:
            c.execute("UPDATE attempts SET day=?", ((date.today()-timedelta(days=1)).isoformat(),))

    def saved(self, token="practice"):
        records.commit(token, "august", course.SCOPE, [self.r], [0])

    def progress(self):
        return records.course_progress(course.SCOPE, {"orig": "threat"})["threat"]

    def test_first_grade_persists_through_repeated_answers_including_old_rows(self):
        records.commit("old", "august", course.SCOPE, [dict(self.r, focus="")], [1])
        self.age()
        self.assertEqual(records.course_due(course.SCOPE), {})
        for _ in range(2):
            records.commit("new", "august", course.SCOPE, [dict(self.r, grade="ok")], [0])
        data = self.progress()
        self.assertEqual(data["first"], dict(good=0, bad=1, n=1))
        self.assertEqual(data["repeat"], dict(good=1, bad=0, n=1))
        self.assertEqual(data["status"], "scheduled")
        self.assertEqual(records.stats(), [])

    def test_original_exclusion_duplicate_deals_and_skips(self):
        self.candidates(1, 4)
        with self.assertRaises(HTTPException):
            self.start(unit="threat")
        self.rebuild.assert_called_with(["public"])
        self.assertEqual(records.seen(), set())
        self.candidates(2, 3)
        self.start(unit="threat")
        self.assertEqual(len(records.seen(include_deals=True)), 4)
        self.assertEqual(records.course_due(course.SCOPE), {})
        self.candidates(5, 6)
        self.generator.return_value[0]["replay"]["seed"] = 2
        with self.assertRaises(HTTPException):
            self.start(unit="threat")
        self.assertEqual(len(records.seen()), 2)
        self.assertEqual(self.progress()["fresh"]["n"], 0)

    def test_no_hints_until_submit_missing_pair_preserves_due_and_stale_check_rejected(self):
        ticket = self.start(unit="threat")
        self.assertEqual(set(ticket), {"token", "mode", "questions"})
        self.submit(ticket)
        self.assertEqual(self.progress()["fresh"]["n"], 2)
        with self.assertRaises(HTTPException):
            self.start(check=True)
        self.age()
        self.assertEqual(self.progress()["status"], "due")
        with self.assertRaises(HTTPException):
            self.start(unit="threat", check=True)
        self.candidates(4)
        with self.assertRaises(HTTPException):
            self.start(check=True)
        self.assertEqual(self.progress()["status"], "due")
        self.assertEqual(len(records.seen()), 2)
        self.candidates(4, 5)
        first = self.start(check=True)
        self.candidates(6, 7)
        second = self.start(check=True)
        for leak in ("course title", "course guide", "label_rank", "seed", "q_diff",
                     "replay", "diagnoses", "transfer", "_course", "threat", "action_idx"):
            self.assertNotIn(leak, str(first))
        reply = self.submit(first)
        self.assertEqual(reply, self.submit(first))
        self.assertEqual(reply["results"][0]["transfer"]["title"], "course title")
        self.assertEqual(self.progress()["check"], dict(n=2, good=1, bad=1))
        self.assertEqual(self.progress()["status"], "checked")
        self.assertEqual(records.stats(), [])
        self.assertEqual(records.due(course.SCOPE), [])
        self.saved()
        self.age()
        with self.assertRaises(HTTPException) as caught:
            self.submit(second)
        self.assertEqual(caught.exception.status_code, 410)
        self.assertEqual(self.progress()["status"], "due")

    def test_due_before_launch_and_before_commit_both_require_explicit_confirmation(self):
        self.saved()
        ticket = self.start(unit="threat")
        self.age()
        for func in (lambda: self.start(unit="threat"),
                     lambda: coach.august_start(coach.AugustStart(unit="threat", review=True)),
                     lambda: self.submit(ticket)):
            with self.assertRaises(HTTPException) as caught:
                func()
            self.assertEqual(caught.exception.status_code, 428)
            self.assertEqual(self.progress()["status"], "due")
        self.assertEqual(self.generator.call_count, 1)
        self.submit(ticket, postpone=True)
        self.assertEqual(self.progress()["status"], "scheduled")
        self.assertFalse(records.course_due(course.SCOPE))
        self.assertEqual(self.progress()["fresh"]["n"], 2)
