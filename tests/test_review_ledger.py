"""Regression fixtures for shared replay settlement and process luck."""
import gzip
import json
import unittest
from types import SimpleNamespace

from board_utils import compute_kyoku_luck, reconstruct_kyoku_state, replay_env_to_steps
from majsoul_bridge import build_majsoul_replay_spec
from replay_placement import summary
from review_paipu import evaluate_all_seats, evaluate_game, load_paipu_bytes, normalize_scores


def raw(data):
    return json.dumps(data).encode()


def hand(events, **fields):
    return dict(index=1, scoresStart=[25000] * 4, initialHands=[[]] * 4,
                events=[dict(type=t, data=d) for t, d in events]) | fields


def noop_model():
    return SimpleNamespace(tag="test", evaluate_batch=lambda rows: [{"candidates": []} for row in rows])


def opening():
    hands = [h.split() for h in (
        "1m 2m 3m 4m 5m 6m 1s 2s 3s 4p 6p E E",
        "1m 1m 1m 2m 3m 4m 6m 1s 2s 3s 4p N N",
        "7m 8m 9m 1p 2p 3p 5p 6p 7p 9p C F F",
        "7m 8m 9m 1p 2p 3p 5p 6p 7p 9p C C F",
    )]
    return dict(type="start_kyoku", tehais=hands, bakaze="E", kyoku=1, oya=0,
                honba=0, kyotaku=0, scores=[25000] * 4, dora_marker="7p")


class LedgerTests(unittest.TestCase):
    def test_native_default_view_requires_a_unique_account_match(self):
        rd = hand([("RecordNoTile", dict(scores=[dict(deltaScores=[0] * 4)]))])
        rd["initialHands"] = opening()["tehais"]
        rd["doras"] = ["7p"]
        for account, ids, expected in [
            (None, [1, 2, 3, 4], None), ("0", ["0", 2, 3, 4], None),
            (9, [1, 2, 3, 4], None), (2, [1, 2, 2, 4], None),
            ("1", [1, 2, 3, 4], 0), (3, [1, 2, "3", 4], 2),
        ]:
            with self.subTest(account=account, ids=ids):
                players = [dict(seat=i, nickname=f"player{i}", account_id=n) for i, n in enumerate(ids)]
                payload = raw(dict(head=dict(accountId=account, players=players), rounds=[rd]))
                result = evaluate_all_seats(payload, noop_model())
                self.assertEqual(result["pov_seat"], expected or 0)
                self.assertIs(result["seat_detected"], expected is not None)

    def test_native_net_changes_settlements_and_players_share_one_scoreboard(self):
        players = [{"seat": str(s), "nickname": chr(65+s), "accountId": s+1, "level": 10401}
                   for s in [3, 1, 0, 2]]
        del players[2]["seat"]  # Some exporters omit protobuf zeroes.
        first = hand([
            ("RecordDiscardTile", dict(seat=0, tile="1m", isLiqi=True)),
            ("RecordDealTile", dict(seat=1, tile="1p")),
            ("RecordHule", dict(hules=[dict(seat=1, zimo=True)], deltaScores=[-2000, 5000, -1000, -1000])),
        ])
        second = hand([
            ("RecordDiscardTile", dict(seat=1, tile="9m", isLiqi=True)),
            ("RecordDiscardTile", dict(seat=2, tile="1s")),
            ("RecordHule", dict(hules=[dict(seat=0), dict(seat=3)], deltaScores=[5000, 0, -6000, 2000])),
        ], index=2, ju=1, scoresStart=[22000, 30000, 24000, 24000])
        payload = raw(dict(head=dict(accountId=2, players=players), rounds=[first, second]))
        game = load_paipu_bytes(payload)
        self.assertEqual(game["players"], list("ABCD"))
        self.assertEqual(game["pov_seat"], 1)
        self.assertEqual(game["final_scores"], [27000, 29000, 18000, 26000])
        self.assertEqual(summary(payload)["final_scores"], game["final_scores"])
        self.assertEqual(game["rounds"][0]["deltas"], [-3000, 5000, -1000, -1000])
        self.assertEqual(game["rounds"][0]["settlement_deltas"], [-2000, 5000, -1000, -1000])
        self.assertEqual(game["rounds"][1]["deltas"], [5000, -1000, -6000, 2000])
        before = raw(game)
        self.assertEqual(raw(normalize_scores(game)), before)
        for seat in range(4):
            self.assertEqual(25000 + sum(r["deltas"][seat] for r in game["rounds"]), game["final_scores"][seat])

    def test_missing_and_complete_end_scores_and_final_draw(self):
        for deltas in ([0, 0, 0, 0], [0, 0, 0, -1000]):
            rd = hand([
                ("RecordDiscardTile", dict(seat=3, tile="1m", isLiqi=True)),
                ("RecordNoTile", dict(scores=[dict(deltaScores=deltas)])),
            ], scoresStart=[31000, 31000, 18000, 19000], liqibang=1)
            end = [33000, 31000, 18000, 18000]
            full = [dict(seat=s, partPoint1=end[s]) for s in (2, 1, 3, 0)]
            for results in ([], full[:2], full):
                payload = gzip.compress(raw(dict(head=dict(finalResults=results), rounds=[rd])))
                game = load_paipu_bytes(payload)
                self.assertEqual(game["rounds"][0]["deltas"], [2000, 0, 0, -1000])
                self.assertEqual(game["final_scores"], end)
                self.assertEqual(summary(payload)["final_scores"], end)

    def test_ron_on_declaration_does_not_pay_a_stick(self):
        rd = hand([
            ("RecordDiscardTile", dict(seat=0, tile="1m", isLiqi=True)),
            ("RecordHule", dict(hules=[dict(seat=3)], deltaScores=[-1000, 0, 0, 1000])),
        ])
        row = load_paipu_bytes(raw(dict(head={}, rounds=[rd])))["rounds"][0]
        self.assertEqual(row["deltas"], row["settlement_deltas"])
        self.assertEqual(row["deltas"][0], -1000)

    def test_kokushi_robs_the_closed_kan_not_the_previous_discard(self):
        rd = hand([
            ("RecordDiscardTile", dict(seat=3, tile="5m")),
            ("RecordDealTile", dict(seat=0, tile="1m")),
            ("RecordAnGangAddGang", dict(seat=0, type=3, tiles="1m")),
            ("RecordHule", dict(hules=[dict(seat=1)], deltaScores=[-32000, 32000, 0, 0])),
        ])
        payload = raw(dict(head={}, rounds=[rd]))
        self.assertEqual(summary(payload)["rounds"][0]["loser"], 0)
        snap = reconstruct_kyoku_state(load_paipu_bytes(payload)["rounds"][0]["events"])
        self.assertEqual((snap["last_actor"], snap["last_tile"]), (0, "1m"))

    def test_unfinished_hand_refuses_to_report_a_fictitious_tie(self):
        payload = raw(dict(head={}, rounds=[hand([])]))
        game = load_paipu_bytes(payload)
        self.assertIsNone(game["final_scores"])
        with self.assertRaises(ValueError):
            evaluate_game(game, 0, noop_model())
        with self.assertRaises(ValueError):
            summary(payload)

    def test_xml_rules_and_original_order_tsumogiri(self):
        root = """<mjloggm><GO type="{}"/>
          <INIT seed="3,0,0,0,0,64" ten="250,250,250,250" oya="3"
                hai0="0" hai1="1" hai2="2" hai3="3"/>
          <W4/><G4/><RYUUKYOKU sc="250,0,250,0,250,0,250,0"/>
        </mjloggm>"""
        for flags, mode in [(33, "4p-red-east"), (41, "4p-red-half")]:
            game = load_paipu_bytes(gzip.compress(root.format(flags).encode()))
            self.assertEqual((game["game_mode"], game["ruleset"]), (mode, "tenhou"))
            self.assertTrue(game["rounds"][0]["events"][2]["tsumogiri"])

    def test_rule_display_takes_precedence_over_date_title(self):
        row = [[3, 0, 0], [25000] * 4, [11], []]
        for s in range(4):
            row.extend([[12] * 13, [22] if s == 3 else [], [60] if s == 3 else []])
        row.append(["流局", [0] * 4])
        for label, mode, rules in [("四人東風喰赤", "4p-red-east", "tenhou"),
                                   ("四人東南喰赤", "4p-red-half", "tenhou"),
                                   ("玉の間東喰赤", "4p-red-east", "mjsoul"),
                                   ("金之间南", "4p-red-half", "mjsoul")]:
            payload = raw(dict(name=list("ABCD"), title=["2026-12-13"], log=[row], rule=dict(disp=label)))
            game = load_paipu_bytes(payload)
            self.assertEqual((game["game_mode"], game["ruleset"]), (mode, rules))
            self.assertEqual(game["rounds"][0]["events"][2]["tsumogiri"], rules == "tenhou")

    def test_source_flag_and_game_mode_survive_a_dojo_save(self):
        start = dict(type="start_kyoku", scores=[25000] * 4)
        events = [start, dict(type="ryukyoku", deltas=[0] * 4)]
        for ruleset in (None, "mjsoul", "tenhou"):
            p = raw(dict(format="dojo_mjai", ruleset=ruleset, game_mode="4p-red-east",
                         rounds=[dict(events=events)]))
            game = load_paipu_bytes(p)
            self.assertEqual((game["game_mode"], game["ruleset"]), ("4p-red-east", ruleset or "tenhou"))

    def test_legacy_dojo_events_can_supply_transfers_but_need_actual_seats(self):
        events = [
            dict(type="start_kyoku", scores=[25000] * 4),
            dict(type="reach_accepted", actor=1),
            dict(type="hora", actor=0, target=2, deltas=[4000, 0, -3000, 0]),
            dict(type="hora", actor=3, target=2, deltas=[0, 0, -2000, 2000]),
        ]
        record = dict(format="dojo_mjai", rounds=[dict(events=events)])
        game = load_paipu_bytes(raw(record))
        self.assertEqual(game["final_scores"], [29000, 24000, 20000, 27000])
        del events[-1]["target"]
        with self.assertRaisesRegex(ValueError, "和牌座位"):
            load_paipu_bytes(raw(record))

    def test_post_kan_indicator_is_hidden_from_author_until_next_action(self):
        # RiichiEnv appends dora then dahai after one discard action. The
        # author's Miai input ends at tsumo, opponents see both events.
        for kind in ("daiminkan", "kakan", "ankan"):
            draw = dict(type="tsumo", actor=1, pai="7s")
            marker = dict(type="dora", dora_marker="F")
            move = dict(type="dahai", actor=1, pai="7s", tsumogiri=True)
            closed = kind == "ankan"
            original = [
                dict(type="start_kyoku", scores=[25000] * 4),
                dict(type=kind, actor=1),
                *([marker, draw] if closed else [draw, marker]),
                move,
                dict(type="ryukyoku", deltas=[0] * 4),
            ]
            archived = raw(original)
            rd = dict(events=original, scores_start=[25000] * 4, liqibang=0, hora_info=[], deltas=[0] * 4)
            game = dict(rounds=[rd])
            for _ in range(2):
                normalize_scores(game)
                expected = [marker, draw, move] if closed else [draw, move, marker]
                self.assertEqual(rd["events"][2:5], expected)
                self.assertEqual(raw(original), archived)

    def test_reconstructed_kan_discard_and_reaction_see_same_dora_as_review(self):
        events = [
            opening(), dict(type="tsumo", actor=0, pai="N"),
            dict(type="dahai", actor=0, pai="1m", tsumogiri=False),
            dict(type="daiminkan", actor=1, target=0, pai="1m", consumed=["1m"]*3),
            dict(type="tsumo", actor=1, pai="F"),
            dict(type="dora", dora_marker="E"),
            dict(type="dahai", actor=1, pai="F", tsumogiri=True),
            dict(type="ryukyoku", deltas=[0]*4), dict(type="end_kyoku"),
        ]
        payload = raw(dict(format="dojo_mjai", ruleset="mjsoul", game_mode="4p-red-east",
                           rounds=[dict(events=events)]))
        game = load_paipu_bytes(payload)

        def markers(view):
            return [e["dora_marker"] for e in map(json.loads, view.request()["events"]) if e["type"] == "dora"]

        for seat, index, expected in ((1, 5, []), (2, 6, ["E"])):
            views = []

            def capture(rows):
                for view, _, _ in rows:
                    cutoff = getattr(view, "decision_end", len(view.events))
                    visible = [json.loads(e) for e in view.events[:cutoff]]
                    if seat == 2 and visible[-1]["type"] == "dahai" and visible[-1].get("pai") == "F":
                        self.assertEqual(visible[-2], dict(type="dora", dora_marker="E"))
                        self.assertEqual(visible[-3]["pai"], "?")
                views.extend(markers(view) for view, _, _ in rows)
                return [{"candidates": []} for _ in rows]

            evaluate_game(game, seat, SimpleNamespace(tag="test", evaluate_batch=capture))
            self.assertEqual(views[-1], expected)
            spec = build_majsoul_replay_spec(payload, 1, index, seat)
            env, obs, states, _ = replay_env_to_steps(
                spec["seed"], spec["game_mode"], spec["steps"], seat, spec["init_state"], spec["ruleset"])
            self.assertIn(seat, obs)
            self.assertEqual(markers(states[seat]), expected)
            self.assertEqual(len(env.dora_indicators), 1 + len(expected))
            if seat == 1:
                self.assertTrue(spec["original_cut"]["tsumogiri"])

    def test_actual_cut_and_decision_categories_including_reach_and_pass(self):
        for category, seat, best, actual in (("dahai", 0, 0, 30), ("reach", 0, 0, 130), ("pass", 1, 41, 45)):
            events = [opening(), dict(type="tsumo", actor=0, pai="N")]
            if category == "reach":
                events.append(dict(type="reach", actor=0))
            events.append(dict(type="dahai", actor=0, pai="N", tsumogiri=True))
            if category == "reach":
                events.append(dict(type="reach_accepted", actor=0))
            events += [dict(type="ryukyoku", deltas=[0] * 4), dict(type="end_kyoku")]
            game = load_paipu_bytes(raw(dict(format="dojo_mjai", rounds=[dict(events=events)])))
            model = SimpleNamespace(tag="test", evaluate_batch=lambda rows: [dict(candidates=[
                dict(idx=best, value=0.0, label="A"), dict(idx=actual, value=-0.009, label="B"),
            ]) for row in rows])
            report = evaluate_game(game, seat, model)
            self.assertEqual(list(report["by_kind"]), [category])
            self.assertEqual(report["by_kind"][category]["overall_play"], report["overall_play"])
            self.assertEqual(report["by_kind"][category]["decisions"], 1)
            bad, = report["rounds"][0]["bad_moves"]
            self.assertEqual(bad.get("actual_tsumogiri"), True if seat == 0 else None)


class LuckTests(unittest.TestCase):
    def setUp(self):
        self.waiting = "1m 2m 3m 4m 5m 6m 1s 2s 3s 4p 6p E E".split()
        self.events = [dict(type="start_kyoku", tehais=[self.waiting, self.waiting, [], []], dora_marker="4p"),
                       dict(type="reach", actor=0), dict(type="reach_accepted", actor=0)]

    def test_luck_uses_only_opponent_tsumo_payment_after_own_riichi(self):
        start = opening()
        start["tehais"][1] = "1m 1m 1m 2m 3m 4m 1s 2s 3s 4p 6p N N".split()
        payments = [-700, 2500, -400, -400]
        events = [
            start, dict(type="tsumo", actor=0, pai="N"), dict(type="reach", actor=0),
            dict(type="dahai", actor=0, pai="N", tsumogiri=True), dict(type="reach_accepted", actor=0),
            dict(type="tsumo", actor=1, pai="5p"), dict(type="hora", actor=1, target=1, deltas=payments),
            dict(type="end_kyoku"),
        ]
        game = load_paipu_bytes(raw(dict(format="dojo_mjai", rounds=[dict(events=events)])))
        rd = game["rounds"][0]
        expected = compute_kyoku_luck(events, 0, rd["hora_info"], payments)["score"]
        with_fee = compute_kyoku_luck(events, 0, rd["hora_info"], rd["deltas"])["score"]
        self.assertNotEqual(expected, with_fee)
        report = evaluate_game(game, 0, noop_model())["rounds"][0]
        self.assertEqual((report["delta"], report["settlement_delta"]), (-1700, -700))
        self.assertEqual(report["luck_score"], expected)

    def test_ron_red_dora_and_ura_belong_to_each_eligible_winner(self):
        wins = [dict(type="hora", actor=s, target=2, ura_markers=["4p"]) for s in (0, 1)]
        events = [*self.events, dict(type="dahai", actor=2, pai="5pr"), *wins]
        stats = [compute_kyoku_luck(events, seat, wins, [5000, 1000, -5000, 0], ["4p"]) for seat in (0, 1)]
        self.assertEqual([s["dora_count"] for s in stats], [2, 2])
        self.assertEqual([s["ura_hits"] for s in stats], [1, 0])

    def test_tsumo_red_tile_is_counted_once(self):
        wins = [dict(type="hora", actor=0, target=0)]
        events = [*self.events, dict(type="tsumo", actor=0, pai="5pr"), *wins]
        stats = compute_kyoku_luck(events, 0, wins, [7000, -2000, -2000, -2000], ["4p"])
        self.assertEqual((stats["dora_count"], stats["ura_hits"]), (2, 1))

    def test_folding_does_not_count_as_failing_to_win_a_past_wait(self):
        events = [self.events[0], dict(type="tsumo", actor=0, pai="N"), dict(type="dahai", actor=0, pai="4p")]
        self.assertIsNone(compute_kyoku_luck(events, 0, [], [0] * 4)["tenpai_turn"])


if __name__ == "__main__":
    unittest.main()
