"""Personal review preparation must not enter the model, ticket or progress paths."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
from threading import Event
import unittest
from unittest.mock import Mock, patch

import server
import study_progress
if __package__:
    from .test_study_api import record
else:
    from test_study_api import record


class StudyPrepareTests(unittest.TestCase):
    def setUp(self):
        self.cache = server._StudySpecCache()
        self.enterContext(patch.object(server, "_study_specs", self.cache))
        self.enterContext(patch.object(study_progress, "_tokens", OrderedDict()))
        self.progress = self.enterContext(patch.object(study_progress, "read_all", return_value={}))
        self.bank = self.enterContext(patch.object(server, "get_puzzle_bank"))
        self.bank.return_value.build_puzzle_from_replay.side_effect = lambda **kwargs: dict(
            mode="free", all_legal=[
                dict(action_idx=41, label="碰 北 (NN)", q=0),
                dict(action_idx=45, label="跳过", q=-2, is_actual=True),
            ])
        bad = dict(round_idx=1, ev_idx=3, actual="跳过", actual_idx=45, best="碰 北 (NN)",
                   topic="call", q_loss=2)
        self.entry = dict(id="study", category="majsoul", source="majsoul", ruleset="mjsoul",
                          pov_seat=1, model_tag=server.MiaiModel.tag, score_version=server.SCORE_VERSION,
                          ledger_version=server.LEDGER_VERSION,
                          seats=[dict(seat=1, by_topic={}, bads=[bad])])
        self.req = server.StudyLoadReq(entry_id="study", key=study_progress.key_for(self.entry, 1, bad))
        self.raw = json.dumps(record()).encode()
        self.source = self.enterContext(patch.object(server.paipu_store, "load_entry_bytes",
                                                     return_value=(self.entry, self.raw)))
        self.spec = self.enterContext(patch.object(server, "build_majsoul_replay_spec",
                                                   wraps=server.build_majsoul_replay_spec))

    def test_preparing_is_cpu_only_idempotent_and_one_use(self):
        for _ in range(2):
            self.assertEqual(server.api_study_prepare(self.req), {"prepared": True})
        self.spec.assert_called_once()
        self.bank.assert_not_called()
        self.assertFalse(study_progress._tokens)
        puzzle = server.api_study_load(self.req)
        self.spec.assert_called_once()
        self.assertEqual(puzzle["majsoul_meta"]["wall_mode"], "original")
        self.assertIn(puzzle["study_token"], study_progress._tokens)
        self.assertEqual(self.bank.return_value.build_puzzle_from_replay.call_args.kwargs["max_choices"], 0)
        again = server.api_study_load(self.req)
        self.assertNotEqual(puzzle["study_token"], again["study_token"])
        self.assertEqual(self.spec.call_count, 2)

    def test_replacement_archive_bypasses_preparation(self):
        server.api_study_prepare(self.req)
        self.source.return_value = (self.entry, b"{")
        with self.assertRaises(server.HTTPException) as error:
            server.api_study_load(self.req)
        self.assertEqual(error.exception.status_code, 409)
        self.bank.assert_not_called()
        self.source.return_value = (self.entry, self.raw + b" ")
        server.api_study_load(self.req)
        self.assertEqual(self.spec.call_count, 2)

    def test_current_eligibility_precedes_cache_hit(self):
        server.api_study_prepare(self.req)
        self.progress.return_value = {self.req.key: {"due": (date.today() + timedelta(days=1)).isoformat()}}
        for endpoint in (server.api_study_load, server.api_study_prepare):
            with self.assertRaises(server.HTTPException) as error:
                endpoint(self.req)
            self.assertEqual(error.exception.status_code, 409)
        self.progress.return_value = {}
        self.entry["score_version"] = "old"
        with self.assertRaises(server.HTTPException) as error:
            server.api_study_load(self.req)
        self.assertEqual(error.exception.status_code, 409)
        self.bank.assert_not_called()
        self.assertFalse(study_progress._tokens)

    def test_expiry_and_failed_preparation_allow_fresh_load(self):
        self.source.return_value = (self.entry, b"{")
        with self.assertRaises(server.HTTPException):
            server.api_study_prepare(self.req)
        self.source.return_value = (self.entry, self.raw)
        with patch("server.time.monotonic", return_value=0):
            self.assertTrue(server.api_study_prepare(self.req)["prepared"])
        with patch("server.time.monotonic", return_value=301):
            server.api_study_load(self.req)
        self.assertEqual(self.spec.call_count, 2)

    def test_single_spec_limit_and_no_backlog(self):
        started, resume = Event(), Event()

        def build():
            started.set()
            resume.wait(3)
            return {"seed": 1}

        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(self.cache.prepare, "a", build)
            try:
                self.assertTrue(started.wait(2))
                second = Mock()
                self.assertFalse(self.cache.prepare("b", second))
                second.assert_not_called()
                self.assertIsNone(self.cache.take("b"))
            finally:
                resume.set()
            self.assertTrue(first.result(timeout=2))
        self.assertTrue(self.cache.prepare("b", lambda: {"seed": 2}))
        self.assertIsNone(self.cache.take("a"))
        self.assertEqual(self.cache.take("b"), {"seed": 2})
        self.assertIsNone(self.cache.take("b"))


if __name__ == "__main__":
    unittest.main()
