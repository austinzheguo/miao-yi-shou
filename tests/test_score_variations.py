"""Last-hand contrast sets with the real four-player replay engine and a toy policy."""
from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from board_utils import replay_env_to_steps, reconstruct_kyoku_state, rotate_kyoku_state, seats_by_rank
from mahjong_engine import riichienv_action_to_idx, tile136_to_mjai
from puzzle_gen import PuzzleBank
import score_variations as sv


class ToyPolicy:
    """Choose a different legal action as third and fourth. No model files needed."""
    tag = "test"
    hw_profile = {"prefetch_depth": 0, "batch_rounds": 1}

    def evaluate_batch(self, items):
        result = []
        for view, pov, _, legal in items:
            events = [json.loads(e) for e in view.request()["events"]]
            scores = list(events[0]["scores"])
            for e in events:
                if e["type"] == "reach_accepted":
                    scores[e["actor"]] -= 1000
            indexed = {}
            for a in legal:
                idx = riichienv_action_to_idx(a)
                if idx < 37:
                    move = dict(type="dahai", pai=tile136_to_mjai(a.tile))
                elif idx == 41:
                    move = dict(type="pon", pai=tile136_to_mjai(a.tile),
                                consumed=[tile136_to_mjai(t) for t in a.consume_tiles])
                else:
                    assert idx == 45
                    move = dict(type="none")
                indexed[idx] = dict(idx=idx, label=str(idx), mjai=move)
            actions = sorted(indexed, reverse=seats_by_rank(scores)[-1] == pov)
            candidates = [dict(indexed[k], q=-i, prob=100 if i == 0 else 0) for i, k in enumerate(actions)]
            result.append(dict(candidates=candidates))
        return result


def replay(scores=None, seed=1, pov=3, steps=None):
    init = dict(round_wind=1, oya=3, scores=scores or [41000, 29000, 17000, 13000], honba=0, kyotaku=0)
    return dict(seed=seed, game_mode="4p-red-half", ruleset="mjsoul", pov_seat=pov,
                init_state=init, steps=steps or [], original_cut={"pai": "1m"})


def fixture(bank, spec):
    pov = spec["pov_seat"]
    env, obs, views, k = replay_env_to_steps(
        spec["seed"], spec["game_mode"], spec["steps"], pov, spec["init_state"], "mjsoul")
    board = rotate_kyoku_state(reconstruct_kyoku_state(env.mjai_log[k:]), pov)
    res = bank.model.evaluate_batch([(views[pov], pov, "konten", obs[pov].legal_actions())])[0]
    options = [bank._rollout_option(c, 0) for c in bank._puzzle_candidates(res["candidates"])]
    options[0]["is_actual"] = True
    return dict(replay=spec, all_legal=options, board=board, majsoul_meta={"actual": "test"}, study_token="test")


class ScoreVariationTests(unittest.TestCase):
    def setUp(self):
        with patch("puzzle_gen.MiaiModel.get", return_value=ToyPolicy()):
            self.bank = PuzzleBank()

    def check_group(self, spec, count=3):
        source = fixture(self.bank, spec)
        before = deepcopy(source)
        group = sv.generate(self.bank, source, count)
        self.assertEqual(before, source)
        self.assertFalse(self.bank._job_metas)
        self.assertEqual(sum(q["variation"]["original"] for q in group), 1)
        self.assertEqual(len({q["variation"]["signed_gap"] for q in group}), count)
        self.assertEqual({q["variation"]["rank"] for q in group}, {3, 4})
        self.assertEqual(len({q["ranked"][0]["label"] for q in group}), 2)
        for q in group:
            self.assertEqual(q["mode"], "free")
            self.assertEqual(q["analysis_status"], "deferred")
            self.assertNotIn("study_token", q)
            self.assertNotIn("majsoul_meta", q)
            self.assertNotIn("original_cut", q["replay"])
            self.assertFalse(any(o["is_actual"] for o in q["all_legal"]))
            self.assertEqual(q["replay"]["steps"], spec["steps"])
            self.assertEqual(q["hidden_hands"], group[0]["hidden_hands"])
            board, meta = q["board"], q["variation"]
            replayed = fixture(self.bank, q["replay"])
            self.assertEqual(replayed["board"], board)
            self.assertEqual(q["ranked"][0]["label"], replayed["all_legal"][0]["label"])
            self.assertEqual(sum(board["scores"]) + 1000 * board["kyotaku"], 100000)
            self.assertEqual(board["seat_ranks"][0], meta["rank"])
            self.assertEqual(board["seat_ranks"][meta["other_seat"]], 7 - meta["rank"])
            self.assertEqual(board["scores"][0] - board["scores"][meta["other_seat"]], meta["signed_gap"])
            self.assertEqual(meta["original"], source["board"]["scores"] == board["scores"])
            for k, v in source["board"].items():
                if k not in ("scores", "seat_ranks"):
                    self.assertEqual(board[k], v)
            for seat, rank in enumerate(source["board"]["seat_ranks"]):
                if rank < 3:
                    self.assertEqual(board["scores"][seat], source["board"]["scores"][seat])
        return group

    def test_seeded_hand_rebuilt_without_answer_leaks_or_cache_writes(self):
        for n in (2, 3, 4):
            self.check_group(replay(), n)

    def test_accepted_riichi_applies_the_deposit_only_once(self):
        # Seed 2387 gives the dealer an immediate declaration. Next is seat 0.
        spec = replay([13000, 41000, 29000, 16000], 2387, 0, [{"3": 14}, {"3": 0}])
        spec["init_state"].update(honba=1, kyotaku=1)
        for q in self.check_group(spec):
            self.assertEqual(q["board"]["kyotaku"], 2)
            self.assertEqual(q["replay"]["init_state"]["scores"][3], q["board"]["scores"][3] + 1000)
            self.assertIsNone(q["board"]["pending_riichi"])

    def test_response_to_riichi_discard_keeps_pre_deposit_scores(self):
        # The same seat can pon or pass on this declaration tile.
        spec = replay([41000, 29000, 17000, 13000], 5645, 2, [{"3": 14}, {"3": 1}])
        for q in self.check_group(spec):
            self.assertEqual(q["board"]["kyotaku"], 0)
            self.assertEqual(q["board"]["pending_riichi"], 1)
            self.assertEqual(q["replay"]["init_state"]["scores"][3], q["board"]["scores"][1])
            self.assertEqual({o["mjai_type"] for o in q["all_legal"]}, {"pon", "none"})

    def test_original_seat_tiebreak_odd_hundreds_and_pending_stick(self):
        scores = [18100, 33000, 33700, 15200]
        grid = list(sv._score_grid(scores, 3, 0))
        self.assertTrue(grid)
        for row in grid:
            self.assertGreaterEqual(row[0], 1000)
            self.assertEqual(sum(row), 100000)
            self.assertEqual((row[3] - row[0]) % 200, 100)
            self.assertEqual(seats_by_rank(row)[:2], [2, 1])
        self.assertFalse(list(sv._score_grid([40000, 20000, 20000, 20000], 3, None)))
        tied = self.check_group(replay([41000, 29000, 15000, 15000]))
        base = next(q for q in tied if q["variation"]["original"])
        self.assertEqual((base["variation"]["rank"], base["variation"]["signed_gap"]), (4, 0))

    def test_only_appropriate_formats_and_rounds_are_accepted(self):
        for mode, wind, dealer, ok in [
            ("4p-red-east", 0, 3, True), ("4p-red-east", 1, 0, True),
            ("4p-red-half", 2, 1, True), ("4p-red-east", 0, 2, False),
            ("4p-red-half", 0, 3, False), ("4p-red-half", 1, 2, False),
        ]:
            spec = replay()
            spec["init_state"].update(round_wind=wind, oya=dealer)
            spec["game_mode"] = mode
            if ok:
                self.assertEqual(sv._source_replay({"replay":spec})["game_mode"], mode)
            else:
                with self.assertRaises(ValueError):
                    sv._source_replay({"replay":spec})
        source = fixture(self.bank, replay())
        for n in (True, 0, 1, 5):
            with self.assertRaises(ValueError):
                sv.generate(self.bank, source, n)
        for invalid in (None, {}, {"replay": []}, {"replay": {"init_state": []}}):
            with self.assertRaises(ValueError):
                sv.generate(self.bank, invalid)
        source["replay"]["ruleset"] = "tenhou"
        with self.assertRaises(ValueError):
            sv.generate(self.bank, source)
        with self.assertRaises(ValueError):
            sv.generate(self.bank, fixture(self.bank, replay([13000, 41000, 17000, 29000])))

    def test_stale_position_incomplete_candidates_and_impossible_spread_rejected(self):
        source = fixture(self.bank, replay())
        source["board"]["live_left"] -= 1
        with self.assertRaises(ValueError):
            sv.generate(self.bank, source)
        source = fixture(self.bank, replay())
        source["all_legal"].append(source["all_legal"][0])
        with self.assertRaises(ValueError):
            sv.generate(self.bank, source)
        del source["all_legal"][-2:]
        with self.assertRaises(ValueError):
            sv.generate(self.bank, source)
        with self.assertRaisesRegex(ValueError, "点差不足"):
            sv.generate(self.bank, fixture(self.bank, replay([40000, 20000, 20000, 20000])))

    def test_near_tied_top_moves_do_not_displace_a_real_change_and_control(self):
        def position(gap, *good):
            return SimpleNamespace(gap=gap, good=frozenset(good), candidates=[{"label": good[0]}],
                                   board={"seat_ranks": [4 if gap < 0 else 3]})
        anchor = position(-1000, "a")
        close = position(-8000, "b", "a")
        different = position(-4000, "b")
        stable = position(8000, "a")
        selected = sv._select([anchor, close, different, stable], 3)
        self.assertIn(anchor, selected)
        self.assertIn(different, selected)
        self.assertIn(stable, selected)


if __name__ == "__main__":
    unittest.main()
