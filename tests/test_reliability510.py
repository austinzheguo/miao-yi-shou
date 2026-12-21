"""Session races, import-job cache independence and paired settlement statistics."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import HTTPException

import server as s
from intent_analyzer import _collect_paired_world, _empty_stats, _summarize_rollout_stats


class SessionSafety(TestCase):
    def setUp(self):
        model = Mock(tag="offline")
        model.evaluate_state.return_value = {"candidates": []}
        self.enterContext(patch.object(s.MiaiModel, "get", return_value=model))
        self.session = s.GameSession(seed=23, human_seat=0)
        self.enterContext(patch.object(s, "_session", self.session))

    def test_one_update_per_token_even_concurrently(self):
        session = self.session
        token = session.state_token

        def change():
            try:
                return s.api_set_difficulty(s.DiffReq(difficulties=["saint"] * 3), token)["state_token"]
            except HTTPException as exc:
                return exc.status_code

        with ThreadPoolExecutor(2) as worker:
            values = list(worker.map(lambda _: change(), range(2)))
        self.assertCountEqual(values, [409, session.state_token])
        self.assertNotEqual(token, session.state_token)
        self.assertEqual(s.api_state()["state_token"], session.state_token)
        with self.assertRaises(HTTPException):
            s._replace_game(token, Mock())
        self.assertIs(s.get_session(), session)

    def test_action_and_rewind_do_not_revalidate_a_stale_click(self):
        session = self.session
        before = session.get_ui_state()
        token = before["state_token"]
        session.apply_human_action(0)
        self.assertEqual(before["replay"]["steps"], [])
        with self.assertRaises(HTTPException):
            session.continue_next_round()
        self.assertTrue(session.get_ui_state()["can_undo"])
        restored = s.api_undo(session.state_token)
        self.assertNotEqual(token, restored["state_token"])
        self.assertEqual(restored["replay"]["steps"], [])
        with self.assertRaises(HTTPException) as err:
            s.api_action(s.ActionReq(action_idx=0), token)
        self.assertEqual(err.exception.status_code, 409)

    def slow_review(self, replace):
        session = self.session
        token = session.state_token
        session.env = Mock()
        session.env.done.return_value = True
        session.export_full_game_mjai = Mock(return_value={"rounds": [{}]})
        started, release = Event(), Event()

        def archive(*args, **kwargs):
            started.set()
            if not release.wait(4):
                raise TimeoutError
            return {"review": "old"}, None

        with patch.object(s, "_review_and_archive_paipu", side_effect=archive) as run:
            with ThreadPoolExecutor(2) as worker:
                first = worker.submit(s.api_review_current_play, token)
                try:
                    self.assertTrue(started.wait(4))
                    if replace:
                        new = s.GameSession(seed=23)
                        worker.submit(s._replace_game, token, new).result(2)
                    else:
                        second = worker.submit(s.api_review_current_play, token)
                finally:
                    release.set()
                if replace:
                    with self.assertRaises(HTTPException) as err:
                        first.result(3)
                    self.assertEqual(err.exception.status_code, 409)
                    self.assertIsNone(new._full_review_cache)
                    self.assertIsNone(session._full_review_cache)
                else:
                    self.assertEqual(first.result(3), {"review": "old"})
                    self.assertEqual(second.result(3), first.result())
            run.assert_called_once()
            session.export_full_game_mjai.assert_called_once()

    def test_single_review_per_ending(self):
        self.slow_review(False)

    def test_replacement_does_not_wait_for_or_inherit_a_review(self):
        self.slow_review(True)

    def test_bad_metadata_is_an_input_error_for_new_and_saved_jobs(self):
        with patch.object(s, "load_paipu_bytes", side_effect=ValueError("conflicting honba")), \
                patch.object(s.paipu_store, "load_entry_bytes", return_value=({"category": "majsoul"}, b"{}")):
            with self.assertRaises(HTTPException) as upload:
                s._get_cached_paipu(None, "e30=")
            with self.assertRaises(HTTPException) as saved:
                s.api_paipu_open_majsoul(s.OpenSavedMajsoulReq(entry_id="test"))
            self.assertEqual((upload.exception.status_code, saved.exception.status_code), (400, 400))

    def test_live_job_keeps_replay_even_when_global_cache_rolls_over(self):
        with patch.object(s, "_import_jobs", OrderedDict()), patch.object(s, "_paipu_cache", OrderedDict()):
            game = {"room": "first", "hidden": "private"}
            pid = s._cache_paipu_game(game)
            job = s.api_majsoul_import_job(s.MajsoulImportJobReq(paipu_id=pid, items=[{}]))
            req = s.MajsoulLoadTurnReq(job_id=job["job_id"])
            for i in range(29):
                later = s._cache_paipu_game({"room": str(i)})
                s.api_majsoul_import_job(s.MajsoulImportJobReq(paipu_id=later, items=[{}]))
            self.assertNotIn(pid, s._paipu_cache)
            self.assertNotIn("game", s.api_get_majsoul_import_job(req.job_id))
            with patch.object(s, "_load_turn") as load:
                s.api_majsoul_load_turn(req)
                self.assertIs(load.call_args.args[2], game)
            s.api_majsoul_import_job(s.MajsoulImportJobReq(paipu_id=later, items=[{}]))
            with self.assertRaises(HTTPException) as err:
                s.api_majsoul_load_turn(req)
            self.assertEqual(err.exception.status_code, 404)


class IncomeComparison(TestCase):
    @staticmethod
    def sample(diffs):
        stats = {7: _empty_stats(), 42: _empty_stats()}
        for i, dx in enumerate(diffs):
            common = 16000 if i % 2 else -16000
            games = []
            for k in (7, 42):
                stats[k]["attempted"] += 1
                st = _empty_stats()
                st["round_deltas"].append(common + (dx or 0) * (k == 7))
                games.append({"opt_idx": k, "done": dx is not None or k == 7, "result": st})
            _collect_paired_world(stats, games)
        options = [{"action_idx": 7, "q_diff": 0.01}, {"action_idx": 42, "q_diff": 0}]
        return options, stats

    def test_variance_of_paired_differences_not_independent_marginals(self):
        opts, stats = self.sample([-100, -300] * 10 + [None])
        rows = _summarize_rollout_stats(opts, stats, {}, False)
        self.assertNotIn("paired_income", rows[42])
        self.assertGreater(rows[7]["mean_delta_se"], 3000)
        self.assertEqual(rows[7]["paired_income"],
                         {"reference_idx": 42, "n": 20, "different": 20,
                          "mean": -200, "interval": [-249, -151]})

    def test_zero_and_sparse_samples_do_not_claim_precision(self):
        for samples in ([0] * 40, [-100, 500], [100] * 40):
            opts, stats = self.sample(samples)
            pair = _summarize_rollout_stats(opts, stats, {}, False)[7]["paired_income"]
            self.assertIsNone(pair["interval"])
        opts, stats = self.sample([1, -1] * 40)
        lo, hi = _summarize_rollout_stats(opts, stats, {}, False)[7]["paired_income"]["interval"]
        self.assertLess(lo, 0)
        self.assertGreater(hi, 0)

    def test_do_not_invent_pairs_from_legacy_stats_or_missing_best(self):
        for defect in ("unpaired", "length", "no_best", "singleton"):
            opts, stats = self.sample([1] if defect == "singleton" else [1, 2] * 40)
            if defect == "unpaired":
                stats[7].pop("paired_count")
            elif defect == "length":
                stats[7]["round_deltas"].pop()
            elif defect == "no_best":
                opts[1]["q_diff"] = 0.1
            self.assertNotIn("paired_income", _summarize_rollout_stats(opts, stats, {}, False)[7])
