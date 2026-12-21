"""Optional preparation must be invisible to grades and the shown-hand ledger."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException

import coach
import coach_records as records
import paipu_store
import similar_drills
from similar_drills import generate as original_generate
if __package__:
    from .test_coach import card
else:
    from test_coach import card


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(paipu_store, "REPLAYS_DIR", self.folder))
        self.enterContext(patch.multiple(coach, _sessions=OrderedDict(), _recent=OrderedDict(),
                                         _generation=Lock(), _yield_preparation=Event()))
        self.bank = SimpleNamespace(pause_background=nullcontext, foreground_busy=Mock(return_value=False),
                                    lock=Lock(), _job_metas={"id": {"coach_source": card()}})
        self.enterContext(patch.object(coach, "get_puzzle_bank", return_value=self.bank))
        self.cards = [card("3s"), card("5mr")]
        self.generate = self.enterContext(patch("similar_drills.generate", return_value=self.cards))

    def ticket(self, mode="similar", submitted=True, **params):
        token = coach._issue(mode, "scope", [card()], [])["token"]
        if submitted:
            coach.submit(coach.Submit(token=token, picks=[1]))
        return coach.Prepare(token=token, nonce="a" * 32,
                             params=coach.Start(mode=mode, **(params or {"puzzle_id":"id", "action_idx":1})))

    def test_no_visibility_until_claim_which_issues_only_one_blind_set(self):
        req = self.ticket()
        before = records.stats()
        response = coach.prepare(req)
        self.assertEqual(response, {"ready":True, "expires_in":600})
        self.assertEqual(records.seen(), set())
        self.assertEqual(records.stats(), before)
        self.assertEqual(len(coach._sessions), 1)
        with self.assertRaises(HTTPException):
            coach.prepare(req)
        wrong = req.model_copy(update={"nonce":"b" * 32})
        with self.assertRaises(HTTPException):
            coach.claim(wrong)
        coach.discard(wrong)
        issued = coach.claim(req)
        self.assertEqual(len(issued["questions"]), 2)
        self.assertNotIn("secret", str(issued))
        self.assertNotIn("action_idx", str(issued))
        self.assertEqual(records.seen(), {similar_drills.fingerprint(x) for x in self.cards})
        self.assertEqual(records.stats(), before)
        with self.assertRaises(HTTPException):
            coach.claim(req)
        self.generate.assert_called_once()

    def test_unsubmitted_mode_mismatch_or_delayed_check_never_generates(self):
        req = self.ticket(submitted=False)
        other = self.ticket()
        other.params.mode = "variation"
        check = self.ticket(mode="check", submitted=False)
        coach._sessions[check.token]["submitted"] = True
        for r in (req, other, check):
            with self.assertRaises(HTTPException):
                coach.prepare(r)
        self.generate.assert_not_called()

    def test_expired_draft_replaced_source_and_already_shown_cards_are_rejected(self):
        expired = self.ticket()
        coach.prepare(expired)
        coach._sessions[expired.token]["draft"].until = 0
        stale = self.ticket()
        coach.prepare(stale)
        self.bank._job_metas["id"]["coach_source"] = card("1s")
        repeated = self.ticket()
        coach.prepare(repeated)
        first = similar_drills.fingerprint(self.cards[0])
        records.reserve([first])
        for req in (expired, stale, repeated):
            with self.assertRaises(HTTPException) as e:
                coach.claim(req)
            self.assertEqual(e.exception.status_code, 410)
        self.assertEqual(records.seen(), {first})
        self.assertEqual(len(coach._sessions), 3)

    def test_variation_rotation_changes_only_on_claim_and_checks_unchanged_replay(self):
        params = dict(mode="variation", entry_id="game")
        stale, ready = self.ticket(**params), self.ticket(**params)
        late = [dict(round_idx=4, ev_idx=5)]
        entry = dict(pov_seat=2)
        with patch.object(coach, "_read", return_value=(entry,b"one",{},"a")), \
             patch.object(coach, "_profile", return_value=({}, {}, late)), \
             patch.object(coach, "load_paipu_bytes", return_value={}), \
             patch.object(coach, "_position", return_value=card()), \
             patch("score_variations.generate", return_value=self.cards):
            coach.prepare(stale)
            coach.prepare(ready)
            self.assertEqual(coach._recent, {})
            with patch.object(coach, "_read", return_value=(entry,b"two",{},"a")):
                with self.assertRaises(HTTPException):
                    coach.claim(stale)
            self.assertEqual(coach._recent, {})
            coach.claim(ready)
            self.assertEqual(coach._recent, {"a":4})
        self.assertEqual(records.seen(), set())

    def test_close_cancels_inflight_or_out_of_order_preparation_and_leaves_no_records(self):
        cancelled = self.ticket()
        coach.discard(cancelled)
        with self.assertRaises(HTTPException):
            coach.prepare(cancelled)
        req = self.ticket()
        started, release = Event(), Event()

        def generate(*args, cancel_check, **kw):
            started.set()
            release.wait(timeout=2)
            self.assertTrue(cancel_check())
            return self.cards

        self.generate.side_effect = generate
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(coach.prepare, req)
            self.assertTrue(started.wait(timeout=2))
            try:
                coach.discard(req)
            finally:
                release.set()
            with self.assertRaises(HTTPException):
                future.result(timeout=2)
        self.assertNotIn("draft", coach._sessions[req.token])
        self.assertEqual(records.seen(), set())

    def test_foreground_work_takes_priority_and_cancellation_reaches_the_rollout(self):
        req = self.ticket()
        self.bank.foreground_busy.return_value = True
        busy = {"ready": False, "busy": True}
        self.assertEqual(coach.prepare(req), busy)
        self.assertFalse(coach._generation.locked())
        with coach._generation:
            self.assertEqual(coach.prepare(req), busy)
        self.generate.assert_not_called()
        self.assertNotIn("draft", coach._sessions[req.token])
        self.bank.foreground_busy.return_value = False
        self.bank._job_metas["id"]["coach_source"]["board"].update(round_label="东1局")
        self.bank._stopping = False
        self.bank._batch_rounds = 1

        def rollout(*, cancel_check, **kwargs):
            self.assertFalse(cancel_check())
            self.bank.foreground_busy.return_value = True
            self.assertTrue(cancel_check())
            return []

        self.bank._rollout_batch_rounds = Mock(side_effect=rollout)
        self.generate.side_effect = original_generate
        with self.assertRaises(HTTPException) as e:
            coach.prepare(req)
        self.assertEqual(e.exception.status_code, 409)
        self.bank._rollout_batch_rounds.assert_called_once()
        self.assertEqual(records.seen(), set())
