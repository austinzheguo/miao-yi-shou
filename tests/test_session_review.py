"""Live hand controls and session settlement, using RiichiEnv without a model."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from riichienv import ActionType

from board_utils import compute_kyoku_luck, find_last_kyoku_start
from server import GameSession, MiaiModel


def game(seed=23, human=1):
    model = Mock(tag="test")
    model.evaluate_state.return_value = {"candidates": []}
    with patch.object(MiaiModel, "get", return_value=model):
        return GameSession(seed=seed, human_seat=human)


def advance(session):
    actions = {}
    for seat, obs in session.obs_map.items():
        legal = obs.legal_actions()
        actions[seat] = next((a for a in legal if a.action_type == ActionType.PASS), legal[0])
    session._step_env(actions)
    session._sync_all_present()
    session._process_new_log_events()


def finish_round(session):
    for _ in range(250):
        if session.pending_round_summary:
            return session.pending_round_summary
        advance(session)
    raise AssertionError("round did not end")


class SessionReviewTests(unittest.TestCase):
    def test_undo_in_second_round_does_not_include_first_round_draws(self):
        session = game()
        finish_round(session)
        session.continue_next_round()
        for _ in range(4):
            advance(session)
        self.assertEqual(list(session.obs_map), [session.human_seat])
        before = session.get_ui_state()
        session.apply_human_action(0)
        restored = session.undo_last_human_action()
        self.assertEqual(restored["live_eval"], before["live_eval"])
        self.assertEqual(session.kyoku_start_idx, find_last_kyoku_start(session.env.mjai_log))
        self.assertIsNone(session._pending_next_kyoku_idx)

        summary = finish_round(session)
        rd = session.export_full_game_mjai()["rounds"][1]
        expected = [
            compute_kyoku_luck(rd["events"], seat, rd["hora_info"], rd["deltas"], rd["ura_markers"])["score"]
            for seat in session._ui_order()
        ]
        self.assertEqual(summary["ratings"]["luck_scores"], expected)
        self.assertEqual([len(s["luck"]) for s in session._match_eval], [2] * 4)

    def test_two_undos_reach_the_first_dealer_action_after_settlement(self):
        session = game()
        finish_round(session)
        opening = session.continue_next_round()
        session.apply_human_action(0)
        for _ in range(3):
            advance(session)
        session.apply_human_action(0)
        self.assertTrue(session.undo_last_human_action()["can_undo"])
        restored = session.undo_last_human_action()
        self.assertFalse(restored["can_undo"])
        self.assertIsNone(restored["pending_round_summary"])
        self.assertIsNone(session._pending_round_end_idx)
        self.assertIsNone(session._pending_next_kyoku_idx)
        self.assertEqual(session.kyoku_start_idx, find_last_kyoku_start(session.env.mjai_log))
        for field in ("live_eval", "legal_actions", "round_label", "human_hand", "scores"):
            self.assertEqual(restored[field], opening[field])

    def test_import_past_settlement_counts_both_rounds(self):
        session = game()
        finish_round(session)
        session.continue_next_round()
        advance(session)
        other = game()
        result = other.replay_from_steps(session.replay_steps)
        self.assertEqual(other.kyoku_start_idx, session.kyoku_start_idx)
        self.assertEqual(result["live_eval"]["human_stats"], session.human_stats)
        self.assertEqual(result["live_eval"]["human_stats"]["rounds"], 2)

    def test_hand_discard_and_drawn_copy_keep_different_indices(self):
        # 5 draws an identical green dragon. 168 draws a third 9s.
        for seed, tile in [(5, "F"), (168, "9s")]:
            for drawn in (False, True):
                with self.subTest(seed=seed, drawn=drawn):
                    session = game(seed, 0)
                    state = session.get_ui_state()
                    legal = [a for a in state["legal_actions"] if a["kind"] == "discard" and a["tile"] == tile]
                    self.assertCountEqual([a["tsumogiri"] for a in legal], [False, True])
                    action = next(a for a in legal if a["tsumogiri"] == drawn)
                    session.apply_human_action(action["idx"])
                    event = next(e for e in session.env.mjai_log if e["type"] == "dahai")
                    self.assertEqual((event["pai"], event["tsumogiri"]), (tile, drawn))
                    self.assertEqual(session.undo_last_human_action()["legal_actions"], state["legal_actions"])

    def test_double_ron_is_one_deal_in_for_human_or_bot(self):
        for human in (0, 3):
            with self.subTest(human=human):
                session = game(human=human)
                log = session.env.mjai_log
                log.extend([
                    dict(type="dahai", actor=0, pai=log[-1]["pai"], tsumogiri=True),
                    dict(type="hora", actor=1, target=0, deltas=[-8000, 8000, 0, 0]),
                    dict(type="hora", actor=2, target=0, deltas=[-8000, 0, 8000, 0]),
                ])
                session.env = SimpleNamespace(
                    mjai_log=log, done=lambda: True, hands=session.env.hands,
                    scores=lambda: [9000, 33000, 33000, 25000], ranks=lambda: [4, 1, 2, 3])
                session._process_new_log_events()
                result = session.get_ui_state()["game_over"]
                self.assertEqual(result["human_stats"]["deal_ins"], int(human == 0))
                self.assertEqual([s["deal_ins"] for s in result["standings"]], [0, 0, 0, 1])
                self.assertNotEqual(result["standings"][-1]["macro_tag"], "无铳吃四")

    def test_closed_kan_does_not_open_the_hand(self):
        session = game(human=0)
        session.env = SimpleNamespace(mjai_log=session.env.mjai_log + [dict(type="ankan", actor=0)])
        session._process_new_log_events()
        self.assertFalse(session._round_flags["call"])
        session.env.mjai_log.append(dict(type="chi", actor=0))
        session._process_new_log_events()
        self.assertTrue(session._round_flags["call"])


if __name__ == "__main__":
    unittest.main()
