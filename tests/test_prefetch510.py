"""Real worker and controlled inference boundaries. No model process or network."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from puzzle_gen import PuzzleBank


class FacePrefetchTests(unittest.TestCase):
    def setUp(self):
        model = SimpleNamespace(hw_profile={"prefetch_rollout": True,"prefetch_depth": 1, "batch_rounds": 1})
        with patch("puzzle_gen.MiaiModel.get", return_value=model):
            self.bank = PuzzleBank()
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.gates = []
        self.addCleanup(self.cleanup)
        self.builds = []
        self.runs = []
        self.bank._build_one_puzzle = self.build
        self.bank._run_analysis = self.run_preview

    def cleanup(self):
        for gate in self.gates:
            gate.set()
        self.bank.shutdown()
        self.pool.shutdown()
        if self.bank._worker:
            self.assertFalse(self.bank._worker.is_alive())

    def gate(self):
        gate = Event()
        self.gates.append(gate)
        return gate

    def wait_for(self, condition):
        with self.bank._worker_cv:
            self.assertTrue(self.bank._worker_cv.wait_for(condition, timeout=3))

    def build(self, stage, choices, cancel_check=None):
        self.builds.append((stage, choices))
        pid = f"{stage}-{choices}-{len(self.builds)}"
        options = [{"option_key": 1}, {"option_key": 2}]
        return (
            dict(puzzle_id=pid, stage=stage, analysis_status="computing", analysis=None),
            dict(puzzle_id=pid, ranked=options, all_legal=options, env_snap=None,
                 kyoku_events=[], pov_seat=0, board={}),
        )

    def run_preview(self, job, cancel_check, on_partial):
        self.runs.append(job["puzzle_id"])
        return {"pid": job["puzzle_id"]}

    def test_in_flight_promotion_keeps_progress_and_single_rollout(self):
        bank = self.bank
        started, resume = self.gate(), self.gate()

        def analyze(job, cancel_check, on_partial):
            self.runs.append(job["puzzle_id"])
            on_partial({"sample": 5}, 5, 40)
            started.set()
            resume.wait(4)
            return None if cancel_check() else {"sample": 40}

        bank._run_analysis = analyze
        bank.start_worker()
        self.assertTrue(started.wait(3))
        self.assertFalse(bank.foreground_busy())
        with bank.pause_background():
            self.assertTrue(bank.foreground_busy())
            self.assertFalse(bank.foreground_busy(own_pause=True))
            with bank.pause_background():
                self.assertTrue(bank.foreground_busy(own_pause=True))
            self.assertFalse(bank._job_metas)
            self.assertFalse(bank._analyses)
            result = self.pool.submit(bank.get_puzzle).result(timeout=2)
            self.assertTrue(bank.foreground_busy(own_pause=True))
            pid = result["puzzle_id"]
            self.assertEqual(result["analysis_status"], "partial")
            self.assertEqual(result["analysis_progress"], [5, 40])
            self.assertEqual(bank.get_analysis(pid)["progress"], [5, 40])
            resume.set()
            self.wait_for(lambda: bank.get_analysis(pid)["status"] == "ready")
            self.assertFalse(bank.foreground_busy(own_pause=True))
            self.assertEqual(bank.get_analysis(pid)["data"], {"sample": 40})
            self.assertEqual(result["analysis"], {"sample": 5})  # unchanged during JSON encoding
            self.assertIsNone(bank._job_metas[pid]["coach_source"]["analysis"])
            self.assertEqual(self.runs, [pid])
            self.assertEqual(self.builds, [("all", 4)])

    def test_matching_request_waits_only_for_existing_face_even_while_paused(self):
        bank = self.bank
        started, resume = self.gate(), self.gate()

        def build(stage, choices, cancel_check):
            started.set()
            resume.wait(4)
            return None if cancel_check() else self.build(stage, choices)

        bank._build_one_puzzle = build
        bank.start_worker()
        self.assertTrue(started.wait(3))
        with bank.pause_background():
            request = self.pool.submit(bank.get_puzzle)
            self.wait_for(lambda: bank._foreground_request is not None)
            resume.set()
            result = request.result(timeout=2)
            self.assertEqual(result["analysis_status"], "computing")
            self.assertEqual(self.builds, [("all", 4)])
            self.assertFalse(self.runs)
            bank._prefetch_depth = 0
        self.wait_for(lambda: bank.get_analysis(result["puzzle_id"])["status"] == "ready")
        self.assertEqual(self.runs, [result["puzzle_id"]])

    def test_pause_after_cancellation_check_and_before_return_retries_once(self):
        bank = self.bank
        started, check, stopped, stale = [self.gate() for _ in range(4)]

        def analyze(job, cancel_check, on_partial):
            self.runs.append(job["puzzle_id"])
            if len(self.runs) == 1:
                started.set()
                check.wait(4)
                if cancel_check():
                    stopped.set()
                stale.wait(4)
                on_partial({"old": 1}, 10, 40)
                return {"old": 1}
            return {"new": 2}

        bank._run_analysis = analyze
        bank.start_worker()
        self.assertTrue(started.wait(3))
        with bank.pause_background():
            check.set()
            self.assertTrue(stopped.wait(3))
            pid = bank.get_puzzle()["puzzle_id"]
            stale.set()
            self.wait_for(lambda: bank._running_job is None)
            self.assertEqual(bank.get_analysis(pid)["status"], "computing")
            self.assertEqual(len(bank._pending_jobs), 1)
            bank._prefetch_depth = 0
        self.wait_for(lambda: bank.get_analysis(pid)["status"] == "ready")
        self.assertEqual(bank.get_analysis(pid)["data"], {"new": 2})
        self.assertEqual(self.runs, [pid, pid])
        self.assertEqual(len(self.builds), 1)

    def test_interactive_delivery_does_not_start_preview(self):
        bank = self.bank
        bank._prefetch_depth = 0
        face = bank.get_puzzle(on_demand=True)
        self.assertEqual(face["analysis_status"], "idle")
        self.assertIsNone(face["analysis"])
        self.assertFalse(bank._pending_jobs)
        self.assertFalse(self.runs)
        with bank.pause_background():
            bank.start_deep_analysis(face["puzzle_id"])
        self.wait_for(lambda: len(self.runs) == 1)

    def test_ready_cache_and_queued_coach_survive_a_switch(self):
        bank = self.bank
        bank.start_worker()
        self.wait_for(lambda: bank._next_ready.get(("all", 4)) and
                      bank._next_ready[("all", 4)][0].result is not None)
        with bank.pause_background():
            old = bank.get_puzzle("defense", 2)["puzzle_id"]
            deep = bank.start_deep_analysis(old, queued=True)["analysis_id"]
            result = bank.get_puzzle()
            self.assertEqual(result["analysis_status"], "ready")
            self.assertEqual(result["analysis"]["pid"], result["puzzle_id"])
            self.assertEqual(bank.get_analysis(result["puzzle_id"])["data"], result["analysis"])
            self.assertEqual(self.runs, [result["puzzle_id"]])
            self.assertEqual(bank.get_analysis(old)["status"], "cancelled")
            self.assertEqual([j["puzzle_id"] for j in bank._pending_jobs], [deep])
            active = bank.start_deep_analysis(result["puzzle_id"])["analysis_id"]
            self.assertEqual([j["puzzle_id"] for j in bank._pending_jobs], [active, deep])
            bank.cancel_active_analysis(deep)
            self.assertEqual(bank.get_analysis(deep)["status"], "cancelled")
            self.assertEqual(bank.get_analysis(active)["status"], "computing")

    def test_failed_warm_retry_uses_the_same_puzzle(self):
        bank = self.bank

        def analyze(job, cancel_check, on_partial):
            if not self.runs:
                self.runs.append(job["puzzle_id"])
                raise RuntimeError("simulated worker failure")
            return self.run_preview(job, cancel_check, on_partial)

        bank._run_analysis = analyze
        bank.start_worker()
        self.wait_for(lambda: bank._next_ready.get(("all", 4)) and bank._next_ready[("all", 4)][0].failed)
        with bank.pause_background():
            pid = bank.get_puzzle()["puzzle_id"]
            self.assertEqual(bank.get_analysis(pid)["status"], "computing")
            bank._prefetch_depth = 0
        self.wait_for(lambda: bank.get_analysis(pid)["status"] == "ready")
        self.assertEqual(self.runs, [pid, pid])
        self.assertEqual(len(self.builds), 1)

    def test_late_foreground_build_cannot_replace_new_scenario(self):
        bank = self.bank
        bank._prefetch_depth = 0
        started, resume = self.gate(), self.gate()

        def build(stage, choices, cancel_check):
            if stage == "defense":
                started.set()
                resume.wait(4)  # emulate a non-cancellable final inference
            return self.build(stage, choices)

        bank._build_one_puzzle = build
        first = self.pool.submit(bank.get_puzzle, "defense", 2)
        self.assertTrue(started.wait(3))
        second = self.pool.submit(bank.get_puzzle, "riichi", 0)
        self.wait_for(lambda: bank._prefetch_target == ("riichi", 0))
        resume.set()
        with self.assertRaises(RuntimeError):
            first.result(timeout=2)
        pid = second.result(timeout=2)["puzzle_id"]
        self.wait_for(lambda: bank.get_analysis(pid)["status"] == "ready")
        self.assertTrue(pid.startswith("riichi-0-"))
        self.assertEqual(self.runs, [pid])
        self.assertEqual(list(bank._job_metas), [pid])

    def test_shutdown_wakes_waiter_and_ignores_late_result(self):
        bank = self.bank
        started, resume = self.gate(), self.gate()

        def build(stage, choices, cancel_check):
            started.set()
            resume.wait(4)
            return self.build(stage, choices)

        bank._build_one_puzzle = build
        bank.start_worker()
        self.assertTrue(started.wait(3))
        request = self.pool.submit(bank.get_puzzle)
        self.wait_for(lambda: bank._foreground_request is not None)
        done = self.pool.submit(bank.shutdown)
        with self.assertRaises(RuntimeError):
            request.result(timeout=2)
        resume.set()
        done.result(timeout=2)
        self.assertFalse(bank._next_ready)
        self.assertFalse(bank._analyses)
        self.assertFalse(bank._worker.is_alive())
        with self.assertRaises(RuntimeError):
            bank.get_puzzle()

    def test_shutdown_covers_synchronous_generation_without_an_idle_producer(self):
        bank = self.bank
        bank._prefetch_depth = 0
        started, resume, stopped = self.gate(), self.gate(), self.gate()

        def build(stage, choices, cancel_check):
            started.set()
            resume.wait(4)
            if cancel_check():
                stopped.set()
            return self.build(stage, choices)

        bank._build_one_puzzle = build
        request = self.pool.submit(bank.get_puzzle)
        self.assertTrue(started.wait(3))
        done = self.pool.submit(bank.shutdown)
        self.wait_for(lambda: bank._stopping)
        self.assertFalse(done.done())
        resume.set()
        done.result(timeout=2)
        self.assertTrue(stopped.is_set())
        with self.assertRaises(RuntimeError):
            request.result(timeout=2)
        self.assertFalse(bank._next_ready)
        self.assertFalse(bank._pending_jobs)


if __name__ == "__main__":
    unittest.main()
