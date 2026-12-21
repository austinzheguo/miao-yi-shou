"""Synthetic games only. No model, network or archive access."""
from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import riichienv

from board_utils import _ukeire_for_hand, compute_kyoku_luck, replay_env_to_steps
from majsoul_bridge import build_majsoul_replay_spec
from review_paipu import _convert_dojo_mjai, evaluate_all_seats, evaluate_game, load_paipu_bytes, mjai_to_idx37


def legacy_round(index=1, reach=False):
    hands = [hand.split() for hand in (
        "7m 8m 9m 1p 2p 3p 5p 6p 7p 9p C F F",
        "7m 8m 9m 1p 2p 3p 5p 6p 7p 9p C C F",
        "1m 1m 1m 2m 3m 4m 1s 2s 3s 4p 6p N N",
        "1m 2m 3m 4m 5m 6m 1s 2s 3s 4p 6p E E",
    )]
    events = [dict(type="start_kyoku", tehais=hands, paishan="private")]
    for actor, pai in ((3, "9s"), (0, "W"), (1, "N"), (2, "W"), (3, "9s")):
        events.append(dict(type="tsumo", actor=actor, pai=pai))
        if reach and actor == 2:
            events.append(dict(type="reach", actor=actor))
        events.append(dict(type="dahai", actor=actor, pai=pai, tsumogiri=True))
        if reach and actor == 2:
            events.append(dict(type="reach_accepted", actor=actor))
    events.extend([dict(type="ryukyoku", deltas=[0] * 4), dict(type="end_kyoku")])
    return dict(idx=index, round_wind="1", honba=index, kyotaku=2, oya=3,
                dora_markers=["7p"], scores_start=[35000, 30000, 21000, 12000], events=events)


def save(*rounds):
    return json.dumps(dict(format="dojo_mjai", ruleset="mjsoul", pov_seat=3, rounds=rounds)).encode()


class RecordingModel:
    tag = "test"

    def __init__(self):
        self.calls = []

    def evaluate_batch(self, rows):
        requests, results = [], []
        for view, seat, _ in rows:
            request = view.request()
            assert request["seat"] == seat
            events = list(map(json.loads, request["events"]))
            requests.append((seat, events))
            last = events[-1]
            if last["type"] == "tsumo":
                tile = mjai_to_idx37(last["pai"])
                legal = [dict(idx=0, label=f"seat {seat}", value=0),
                         dict(idx=tile, label="discard", value=-0.006 - 0.001 * seat),
                         dict(idx=100 + tile, label="reach", value=-0.01)]
            else:
                legal = [dict(idx=45)]  # Some rows will not be graded.
            results.append(dict(candidates=legal))
        self.calls.append(requests)
        return results


class LegacyHeaderTests(unittest.TestCase):
    def test_round_only_metadata_reaches_ledger_replay_and_miai(self):
        old = legacy_round()
        before = deepcopy(old)
        _convert_dojo_mjai(dict(rounds=[old]))
        self.assertEqual(old, before)
        payload = save(old)
        game = load_paipu_bytes(payload)
        rd, = game["rounds"]
        self.assertEqual((rd["chang"], rd["ju"], rd["ben"], rd["liqibang"]), (1, 3, 1, 2))
        self.assertEqual(rd["label"], "南4局·1本")
        self.assertEqual(game["final_scores"], [37000, 30000, 21000, 12000])
        spec = build_majsoul_replay_spec(payload, 1, 2, 3)
        env, *_ = replay_env_to_steps(spec["seed"], spec["game_mode"], spec["steps"],
                                      3, spec["init_state"], spec["ruleset"])
        self.assertEqual((env.round_wind, env.oya, env.honba, env.riichi_sticks), (1, 3, 1, 2))
        model = RecordingModel()
        evaluate_game(game, model=model)
        start = model.calls[0][0][1][0]
        self.assertEqual((start["bakaze"], start["kyoku"], start["honba"], start["kyotaku"]),
                         ("S", 4, 1, 2))
        self.assertEqual(start["scores"], env.scores())
        self.assertEqual(start["dora_marker"], "7p")

    def test_unsettled_round_can_be_loaded_but_not_scored_or_sent_to_miai(self):
        old = legacy_round()
        del old["events"][-2:]
        partial = load_paipu_bytes(save(old))
        with patch("review_paipu.MiaiModel.get") as start_model:
            for evaluate in (evaluate_game, evaluate_all_seats):
                with self.assertRaisesRegex(ValueError, "末局结算"):
                    evaluate(partial)
            start_model.assert_not_called()

    def test_zero_aliases_and_invalid_values(self):
        old = legacy_round()
        old.update(round_wind=0, chang="0", honba=0, ben=None, kyotaku=0)
        old["events"][0].update(bakaze="E", honba=None, kyotaku="0")
        rd, = load_paipu_bytes(save(old))["rounds"]
        self.assertEqual((rd["chang"], rd["ben"], rd["liqibang"]), (0, 0, 0))
        for fields in (dict(chang=1), dict(ben=1), dict(liqibang=1), dict(kyotaku=False),
                       dict(honba=-1), dict(round_wind=4), dict(kyotaku=1.5), dict(events=[])):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                load_paipu_bytes(save(old | fields))
        for fields in (dict(bakaze="W"), dict(bakaze="X"), dict(kyoku=0), dict(honba=2),
                       dict(kyotaku=1), dict(scores=[25000] * 4)):
            broken = deepcopy(old)
            broken["events"][0].update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                load_paipu_bytes(save(broken))


class BatchTests(unittest.TestCase):
    def test_batch_reuses_no_private_information_and_matches_individual_reports(self):
        game = load_paipu_bytes(save(legacy_round(), legacy_round(2, reach=True)))
        model = RecordingModel()
        result = evaluate_all_seats(game, model)
        self.assertEqual(len(model.calls), 2)
        for rd, call in zip(game["rounds"], model.calls, strict=True):
            self.assertEqual({pov for pov, _ in call}, set(range(4)))
            for pov, events in call:
                start = events[0]
                self.assertNotIn("paishan", start)
                self.assertEqual(start["honba"], rd["ben"])
                for s, hand in enumerate(start["tehais"]):
                    expected = rd["events"][0]["tehais"][s] if s == pov else ["?"] * 13
                    self.assertEqual(hand, expected)
                for event in events:
                    if event["type"] == "tsumo" and event["actor"] != pov:
                        self.assertEqual(event["pai"], "?")
                self.assertIn(events[-1]["type"], ("tsumo", "dahai"))
        for row in result["seats"]:
            seat = row["seat"]
            single, decisions = RecordingModel(), []
            report = evaluate_game(game, seat, single, decision_rows=decisions)
            for name in ("rounds", "by_kind", "by_topic", "overall_play", "overall_luck", "decisions"):
                self.assertEqual(row[name], report[name])
            self.assertEqual(len(decisions), 4 if seat == 3 else 2)
            self.assertEqual(single.calls, [[r for r in batch if r[0] == seat] for batch in model.calls])
            self.assertTrue(all(d["best_label"] == f"seat {seat}" for d in decisions))
            if seat == 3:
                self.assertEqual([d["avoid_four"] for d in decisions], [False, False, False, True])
                self.assertEqual([d["ev_idx"] for d in decisions], [2, 10, 2, 12])
            if seat == 2:
                self.assertEqual([d["kind"] for d in decisions], ["dahai", "reach"])
            decisions[0]["turn"] = -1
            self.assertEqual(report["rounds"][0]["bad_moves"][0]["turn"], 1)

    def test_empty_seats_and_result_length_mismatch(self):
        rd = legacy_round()
        del rd["events"][3:-2]
        model = RecordingModel()
        report = evaluate_all_seats(save(rd), model)
        self.assertEqual([s["decisions"] for s in report["seats"]], [0, 0, 0, 1])
        with self.assertRaises(ValueError):
            evaluate_all_seats(save(rd), SimpleNamespace(tag="short", evaluate_batch=lambda rows: []))
        del rd["events"][1:-2]
        model = RecordingModel()
        evaluate_all_seats(save(rd), model)
        self.assertFalse(model.calls)


class LuckShapeTests(unittest.TestCase):
    def test_structure_cached_but_remaining_tiles_are_live(self):
        hand = "1m 2m 3m 4m 5mr 6m 1s 2s 3s 4p 6p E E".split()
        visible, cache = [0] * 34, {}
        visible[13] = 4
        with patch("board_utils.riichienv.calculate_shanten", wraps=riichienv.calculate_shanten) as native:
            self.assertEqual(_ukeire_for_hand(hand, visible, cache=cache), (0, set(), 0))
            native.reset_mock()
            hand[4] = "5m"
            visible[13] = 1
            self.assertEqual(_ukeire_for_hand(hand[::-1], visible, cache=cache), (0, {13}, 3))
            native.assert_not_called()
        # Four visible copies kill a wait's yield, but the hand is still tenpai.
        events = [dict(type="start_kyoku", tehais=[hand, [], [], []], dora_marker="5p")]
        events.extend(dict(type="dahai", actor=1, pai="5p") for _ in range(3))
        events.extend([dict(type="tsumo", actor=0, pai="C"), dict(type="dahai", actor=0, pai="C")])
        self.assertEqual(compute_kyoku_luck(events, 0, [], [0] * 4)["tenpai_turn"], 0)

    def test_non_ready_wait_check_defers_expansion_until_needed(self):
        hand = "1m 2m 3m 4m 5m 6m 1s 2s 3s 4p 6p E C".split()
        visible, cache = [0] * 34, {}
        expected = _ukeire_for_hand(hand, visible)
        with patch("board_utils.riichienv.calculate_shanten", wraps=riichienv.calculate_shanten) as native:
            result = _ukeire_for_hand(hand, visible, cache=cache, waits_only=True)
            self.assertEqual(result, (1, set(), 0))
            self.assertEqual(native.call_count, 1)
            self.assertEqual(_ukeire_for_hand(hand, visible, cache=cache), expected)
            self.assertTrue(expected[1])


if __name__ == "__main__":
    unittest.main()
