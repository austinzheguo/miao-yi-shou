"""The contrast drills must not reveal choice direction or reuse the same hand."""
import unittest
from unittest.mock import Mock
import coach
import sequence_review
from unittest.mock import patch

import replay_intake as intake
import study_catalog


def decision(hand, actual, best, topic="riichi", opens=0):
    return dict(round_idx=hand, actual_idx=actual, best_idx=best, topic=topic,
                is_match=actual == best, is_bad=actual != best, melds=[0, opens, 0, 0])


def ledger(*ds):
    return dict(decisions=list(ds), pov_seat=1)


class ContrastTests(unittest.TestCase):
    def test_rebuilt_position_preserves_replay_turn_after_pon(self):
        bank = Mock()
        bank.build_puzzle_from_replay.return_value = {"turn": 3}
        row = dict(round_idx=1, ev_idx=28, turn=4, actual_idx=2, actual_label="3m")
        spec = dict(seed=3, game_mode="4p-red-half", pov_seat=0, steps=[], init_state={}, ruleset="mjsoul")
        with patch.object(coach, "build_majsoul_replay_spec", return_value=spec):
            self.assertEqual(coach._position(bank, spec, 0, row)["turn"], 4)

    def test_unknown_event_never_falls_back_to_other_same_turn_decisions(self):
        rows = [dict(ev_idx=i, turn=3, is_bad=False, kind="pass") for i in (4, 6)]
        with patch.object(sequence_review, "_round_decisions", return_value={0: rows}), self.assertRaises(ValueError):
            sequence_review._build(Mock(), {"game_mode": "4p-red-half"}, {"events": []}, 0, event=5)

    def test_riichi_different_games_plus_control(self):
        matches = {"A": ledger(decision(1, 2, 103), decision(1, 103, 4), decision(3, 3, 3)),
                   "B": ledger(decision(2, 37, 2), decision(2, 2, 2))}
        for _ in range(15):
            picks = intake._group("riichi", matches)
            self.assertEqual({(k, d["round_idx"]) for k, d in picks}, {("A", 1), ("A", 3), ("B", 2)})
            self.assertEqual({d["actual_idx"] for _, d in picks}, {2, 37, 3})

    def test_first_call_skips_open_hands_and_repeated_turns(self):
        matches = {"A": ledger(decision(4, 45, 38, "call"), decision(4, 38, 45, "call"),
                               decision(7, 38, 45, "call", 1))}
        with self.assertRaises(ValueError):
            intake._group("call", matches)
        matches["A"]["decisions"].append(decision(6, 38, 45, "call"))
        self.assertEqual({d["round_idx"] for _, d in intake._group("call", matches)}, {4, 6})

    def test_unsupported_topic_cannot_issue_a_ticket(self):
        with patch.object(intake, "_snapshot") as snap, self.assertRaises(intake.HTTPException):
            intake.practice("other")
        snap.assert_not_called()

    def test_time_and_rank_balance_precedes_multiple_similar_games(self):
        rows = [dict(index=i+1, rank=i%4+1, status="ready" if i<4 else "missing") for i in range(200)]
        intake._priorities(rows)
        order = sorted(rows[4:], key=lambda r: r["priority"])
        self.assertEqual(len(set(((r["index"]-1)//40, r["rank"]) for r in order[:16])), 16)
        self.assertTrue(all(r["index"] > 40 for r in order[:16]))
        self.assertEqual([r["priority"] for r in order], list(range(1, 197)))

    def test_aggregate_requires_same_exact_window_and_scores_tie_by_starting_seat(self):
        records = [dict(uuid=f"match-{1000-i}", start_time=1790000000-i, seat=3,
                        scores=[30000, 30000, 20000, 20000]) for i in range(201)]
        cat = dict(account_id=1, room_id=12, game_mode="4p-red-half", as_of="2026-12-18",
                   records=records, summary_200=dict(ids=[r["uuid"] for r in records[:200]], hands=2000,
                   won=410, lost=330, opens=560, loss_open=93))
        output = study_catalog._catalog(cat)
        self.assertEqual(output["summary_200"]["lost"], 330)
        self.assertEqual(output["records"][0]["rank"], 4)
        self.assertEqual(output["records"][0]["gap"], 0)
        records.pop(0)
        self.assertNotIn("summary_200", study_catalog._catalog(cat))
        records[0]["rank"] = 3
        with self.assertRaises(ValueError):
            study_catalog._catalog(cat)
