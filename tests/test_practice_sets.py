"""No network, user replay library or real model needed by these tests."""
from collections import OrderedDict, deque
from contextlib import nullcontext
from copy import deepcopy
from datetime import date
import hashlib
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import coach
import coach_records
import paipu_store
import practice_sets as sets


def _row(hand=1, topic="pressure", actual=1, best=2, event=3, **kwargs):
    row = dict(round_idx=hand, ev_idx=event, turn=4, topic=topic,
               actual_idx=actual, actual_label=f"move-{actual}",
               best_idx=best, best_label=f"move-{best}", shanten=1,
               is_match=actual == best, is_bad=actual != best, q_loss=0 if actual == best else 2,
               melds=[2, 1, 0, 0], riichi=[False] * 4, scores=[38000, 18000, 29000, 15000])
    row.update(kwargs)
    return row


def _snapshot(**games):
    rows, entries, ledgers = [], {}, {}
    for game, decisions in games.items():
        uid = "uuid-" + game
        rows.append(dict(uuid=uid, entry_id=game, seat=1, status="ready", at="2026-06-10 17:04:59"))
        entries[game] = dict(id=game, ms_uuid=uid, pov_seat=1, rel_path=f"majsoul/{game}.json")
        hands = {d["round_idx"] for d in decisions}
        rounds = [dict(round_idx=h, label="南2局", chang=1, ju=1, won=True,
                       dealt_in=False, deltas=[-9000, 9000, 0, 0]) for h in hands]
        ledgers[game] = dict(pov_seat=1, decisions=decisions, rounds=rounds,
                             digest=hashlib.sha256(game.encode()).hexdigest())
    return dict(rows=rows, date="2026-06-10"), entries, ledgers


def _pick(pool, seed=7, history=None, recent=(), seen=()):
    return sets._select(pool, history or {}, recent, random.Random(seed), seen=seen)


def _guard_row(*, multi=False, **kwargs):
    return _row(melds=[0, 0, 0, 0], riichi=[multi, False, True, False], **kwargs)


def _discard(pai, safe, q, shanten, ukeire, *, actual=False):
    return dict(mjai_type="dahai", pai=pai, genbutsu_vs=safe, q=q, shanten=shanten,
                ukeire=ukeire, is_actual=actual)


class GuardTests(unittest.TestCase):
    def test_first_vs_later_pressure_and_independent_control_are_distinct(self):
        samples = _snapshot(
            A=[_guard_row(best=1), _guard_row(event=5), _guard_row(multi=True, event=9)],
            B=[_guard_row()], C=[_guard_row(best=1)],
            D=[_row(riichi=[True, False, False, False]), _row(melds=[2, 0, 0, 0], event=4),
               _guard_row(event=6, topic="riichi"), _guard_row(event=7, topic="call")],
            E=[_guard_row(multi=True)])
        _, pools = sets._collect(*samples)
        p = pools["guard"]
        self.assertEqual((p.n, p.bad, p.hands, p.bad_hands, p.bad_at_first), (6, 4, 4, 3, 2))
        self.assertEqual([(c.game, c.opportunity) for c in p.groups["control"]], [("C", 1)])
        for seed in range(20):
            cards = _pick(p, seed)
            self.assertEqual(len({c.game for c in cards}), 3)
            later = next(c for c in cards if c.game == "A")
            self.assertEqual((later.row["ev_idx"], later.opportunity), (5, 2))
            self.assertIn("C", {c.game for c in cards})
            self.assertEqual({c.opportunity for c in cards if c.row["is_bad"]}, {1, 2})

    def tip(self, moves, *, multi=True, declared=None, hand=None):
        _, pools = sets._collect(*_snapshot(A=[_guard_row(multi=multi)]))
        card = pools["guard"].groups["issue"][0]
        board = dict(riichi_declared=declared or [False, True, False, multi], oya=3, human_hand=hand)
        return sets._tip("guard", card, dict(board=board, all_legal=moves), {})

    def test_common_genbutsu_uses_resolved_pov_annotations_and_counts_red_once(self):
        # Coalesce red only for coverage. The concrete red cut still matters.
        tip = self.tip([_discard("5pr", [1, 3], 6, 2, 18),
                        _discard("5p", [1, 3], 5, 2, 18),
                        _discard("C", [1], 4, 1, 8, actual=True),
                        _discard("1s", [3], 3, 1, 9)], hand=["5pr", "5p", "5p", "1s", "C"])
        self.assertIn("下家立直，可切现物 2 种（五筒、中）", tip)
        self.assertIn("上家（庄家）立直，可切现物 2 种（五筒、一索）", tip)
        self.assertIn("共同现物 1 种（五筒）", tip)
        self.assertIn("实战切中，是下家的现物", tip)
        self.assertIn("首选切赤五筒，是下家、上家的现物", tip)
        self.assertIn("比切一索多 1 向听", tip)
        self.assertIn("向听数不同，进张枚数不能直接比", tip)
        self.assertIn("还留有 2 枚对当前立直家的共同现物", tip)
        self.assertNotIn("未见进张少", tip)

    def test_no_common_and_missing_annotations_are_different(self):
        moves = [_discard("9m", [1], 2, 0, 4, actual=True), _discard("4s", [3], 1, 0, 7)]
        tip = self.tip(moves)
        self.assertIn("共同现物 0 种", tip)
        self.assertIn("实战与首选相同", tip)
        self.assertNotIn("最看好", tip)
        with self.assertRaises(ValueError):
            self.tip(moves, declared=[False, False, True, True])
        del moves[1]["genbutsu_vs"]
        with self.assertRaises(ValueError):
            self.tip(moves)

    def test_speed_comparison_uses_ukeire_only_at_equal_shanten(self):
        for n, kind in ((0, "待牌"), (1, "进张")):
            tip = self.tip([_discard("2p", [], 3, n, 6),
                            _discard("4m", [1], 2, n, 3, actual=True)], multi=False)
            self.assertIn("行动前为 1 向听", tip)
            self.assertIn(f"未见{kind}少 3 枚", tip)
            self.assertNotIn("向听数不同", tip)
            self.assertNotIn("共同现物", tip)
        tip = self.tip([_discard("2p", [1], 3, 1, 6),
                        _discard("4m", [], 2, 1, 3, actual=True)], multi=False)
        self.assertIn("保留最低向听数", tip)


class SampleTests(unittest.TestCase):
    def test_overlapping_pressure_uses_decision_time_melds_and_declarations(self):
        source = _snapshot(A=[
            _row(melds=[1, 0, 2, 0]),
            _row(melds=[2, 0, 1, 0], riichi=[False, False, False, True], event=4),
            _row(melds=[2, 1, 1, 0], riichi=[False, False, False, True], event=7),
            _row(hand=2, best=1),
        ])
        _, pools = sets._collect(*source)
        self.assertEqual((pools["threat"].n, pools["threat"].bad), (2, 1))
        self.assertEqual((pools["open"].n, pools["open"].bad), (2, 1))
        self.assertEqual(pools["threat"].groups["issue"][0].row["ev_idx"], 3)
        self.assertEqual(pools["open"].groups["issue"][0].row["ev_idx"], 7)
        self.assertEqual(pools["chase"].bad, 3)
        self.assertEqual(pools["chase"].bad_hands, 1)
        self.assertEqual(pools["chase"].groups["issue"][0].row["ev_idx"], 3)

    def test_chase_limits_wind_and_uses_instant_tie_break_not_outcome(self):
        source = _snapshot(A=[_row(hand=i) for i in range(1, 6)])
        for rd in source[2]["A"]["rounds"]:
            rd["chang"], rd["ju"] = [(0, 1), (1, 0), (1, 1), (1, 2), (1, 3)][rd["round_idx"]-1]
        _, first = sets._collect(*source)
        self.assertEqual(first["chase"].hands, 2)
        for rd in source[2]["A"]["rounds"]:
            rd.update(won=False, dealt_in=True, deltas=[10000, -10000, 0, 0])
        source[0]["rows"][0]["rank"] = 4
        _, changed = sets._collect(*source)
        self.assertEqual(first, changed)
        source[2]["A"]["decisions"][2]["scores"] = [40000, 20000, 20000, 20000]
        _, changed = sets._collect(*source)
        self.assertEqual(changed["chase"].hands, 1)
        self.assertEqual(changed["chase"].groups["issue"][0].row["round_idx"], 4)

    def test_same_hand_cannot_supply_opposite_cases_control_or_second_call(self):
        source = _snapshot(A=[
            _row(topic="call", actual=45, best=45, melds=[0]*4),
            _row(topic="call", actual=45, best=38, melds=[0]*4, event=4),
            _row(topic="call", actual=41, best=45, melds=[0]*4, event=12),
            _row(topic="call", actual=41, best=45, hand=2),
        ])
        _, pools = sets._collect(*source)
        pool = pools["call"]
        self.assertEqual((pool.n, pool.bad, pool.hands, pool.bad_hands), (3, 2, 1, 1))
        self.assertEqual(list(pool.groups), ["missed"])
        self.assertEqual(pool.groups["missed"][0].row["ev_idx"], 4)
        with self.assertRaises(ValueError):
            _pick(pool)

    def test_riichi_direction_excludes_pure_discard_variants_and_false_ties(self):
        source = _snapshot(
            a=[_row(1, "riichi", 100, 106), _row(2, "riichi", 5, 136)],
            b=[_row(1, "riichi", 37, 2), _row(2, "riichi", 5, 7)],
            c=[_row(1, "riichi", 108, 108, actual_label="different tile")])
        _, pools = sets._collect(*source)
        p = pools["riichi"]
        self.assertEqual((p.n, p.bad, p.bad_hands), (5, 4, 4))
        selected = _pick(p)
        self.assertEqual(len(selected), 2)
        self.assertEqual({c.row["actual_idx"] for c in selected}, {5, 37})

    def test_rare_control_and_third_slot_get_distinct_matches_when_possible(self):
        source = _snapshot(A=[_row(), _row(2, best=1)], B=[_row()], C=[_row()])
        _, pools = sets._collect(*source)
        for seed in range(20):
            cards = _pick(pools["threat"], seed)
            self.assertEqual({c.game for c in cards}, {"A", "B", "C"})
            self.assertEqual(len({c.deal for c in cards}), 3)
            self.assertEqual(sum(c.row["is_match"] for c in cards), 1)
        local = _snapshot(A=[_row(), _row(2, best=1), _row(3)])
        _, pools = sets._collect(*local)
        self.assertEqual(len({c.deal for c in _pick(pools["open"])}), 3)

    def test_position_issue_pair_changes_rank_when_offered(self):
        source = _snapshot(A=[_row()], B=[_row()], C=[_row(scores=[38000, 15000, 29000, 18000])],
                           D=[_row(best=1)])
        _, pools = sets._collect(*source)
        for seed in range(15):
            cards = _pick(pools["chase"], seed)
            self.assertIn("C", {c.game for c in cards})

    def test_postpone_recent_repeats_and_prioritize_previous_day_mistakes(self):
        source = _snapshot(A=[_row()], B=[_row()], C=[_row()], D=[_row(best=1)])
        _, pools = sets._collect(*source)
        pool = pools["threat"]
        a, b, c = pool.groups["issue"]
        history = {a.deal: ("2024-05-10", "bad", 3), b.deal: (date.today().isoformat(), "bad", 1)}
        self.assertEqual({x.game for x in _pick(pool, history=history)}, {"A", "C", "D"})
        self.assertEqual({x.game for x in _pick(pool, recent={a.deal})}, {"B", "C", "D"})
        self.assertEqual({x.game for x in _pick(pool, seen={c.deal})}, {"A", "B", "D"})

    def test_wrong_seat_missing_and_duplicate_source_never_add_opportunities(self):
        doc, entries, ledgers = _snapshot(a=[_row()], b=[_row()], c=[_row()], d=[_row()])
        doc["rows"][0]["seat"] = 2
        doc["rows"][1]["status"] = "pending"
        ledgers["c"]["pov_seat"] = 3
        doc["rows"].extend([dict(status="missing"), deepcopy(doc["rows"][-1])])
        info, pools = sets._collect(doc, entries, ledgers)
        self.assertEqual((info["covered"], info["total"]), (1, 6))
        self.assertEqual(pools["threat"].n, 1)
        with self.assertRaises(ValueError):
            _pick(pools["threat"])

    def test_gap_condition_uses_absolute_seats_and_actual_sticks(self):
        def tip(scores):
            _, pools = sets._collect(*_snapshot(A=[_row(scores=scores)]))
            card = pools["chase"].groups["issue"][0]
            return sets._placement(card, dict(honba=1, kyotaku=2))
        self.assertIn("严格超过 5,000", tip([30000, 20000, 33000, 15000]))
        self.assertIn("至少达到 5,000", tip([15000, 20000, 33000, 30000]))
        tied = tip([15000, 15000, 33000, 35000])
        self.assertIn("同点时上家在前", tied)
        self.assertIn("严格超过 0", tied)
        self.assertIn("2,000", tied)
        self.assertIn("1 本场", tied)

    def test_riichi_same_tile_and_call_best_branch(self):
        def action(kind, pai, q):
            return dict(mjai_type=kind, pai=pai, label=kind+"-"+pai, q=q)
        reach = action("reach", "5mr", 8)
        options = [reach, action("dahai", "5m", 7), action("dahai", "5mr", 5)]
        self.assertIn("3.000", sets._branches("riichi", options, reach))
        self.assertIn("切牌也有变化", sets._branches("riichi", options[:2], reach))
        skip = action("none", "", 7)
        choices = [skip, action("pon", "1p", 2), action("chi", "1p", 6)]
        tip = sets._branches("call", choices, skip)
        self.assertIn("chi-1p", tip)
        self.assertIn("1.000", tip)

    def test_declaring_deposit_changes_standing_but_keeps_current_scores_intact(self):
        row = _row(topic="riichi", scores=[40000, 14800, 30700, 14500])
        _, pools = sets._collect(*_snapshot(A=[row]))
        card = pools["chase"].groups["issue"][0]
        tip = sets._placement(card, dict(honba=1, kyotaku=0))
        self.assertIn("当前第 3 位", tip)
        self.assertIn("缴棒后暂列第 4 位", tip)
        self.assertIn("与对家相差 700 点", tip)
        self.assertEqual(row["scores"], [40000, 14800, 30700, 14500])

    def test_own_river_faces_collapse_red_and_normal_without_mixing_opponents(self):
        chi, pon, ankan = dict(type="chi"), dict(type="pon"), dict(type="ankan")
        board = dict(melds=[[], [chi, pon], [chi, ankan], [chi, pon]],
                     discards=[[], [dict(pai="5p", called=True)], [dict(pai="1s")], [dict(pai="1s")]])
        legal = [dict(mjai_type="dahai", pai=p, is_actual=p=="1s") for p in ("5pr", "5p", "1s")]
        tip = sets._river(dict(board=board, all_legal=legal))
        self.assertIn("1 种在下家自己的牌河出现过，首选在其中，实战不在", tip)
        self.assertIn("1 种在上家自己的牌河出现过，实战在其中，首选不在", tip)
        self.assertNotIn("对家", tip)

    def test_first_call_clue_only_uses_the_proposed_meld(self):
        board = dict(round_label="南3局", seat_winds=["南", "西", "北", "东"], dora_tiles=["5m"])
        value = sets._called_meld(board, dict(mjai_type="pon", pai="S", consumed=["S", "S"]))
        self.assertIn("连风南刻", value)
        self.assertIn("不能再走断幺九", value)
        red = sets._called_meld(board, dict(mjai_type="chi", pai="3m", consumed=["4m", "5mr"]))
        self.assertIn("可见宝牌加 2 番", red)
        self.assertIn("若靠断幺九", red)
        self.assertNotIn("melds", board)


def _puzzle(bank, game, seat, row):
    best = row["best_idx"]
    opts = [dict(action_idx=i, label=f"move-{i}", q=2 if i == best else 0,
                 mjai_type="dahai", pai=f"{i}m", is_actual=i == row["actual_idx"])
            for i in (best, 3-best)]
    board = dict(melds=[[dict(type="chi", tiles=[])]*n for n in (1, 0, 0, 2)],
                 riichi_declared=[False]*4, oya=0, round_label="南2局", honba=0,
                 kyotaku=0, seat_winds=["E", "S", "W", "N"])
    return dict(board=board, replay=dict(game_mode="4p-red-half", wall="never display"),
                turn=4, shanten=1, waits=[], at_furiten=False, all_legal=opts, ranked=opts)


class PracticeRouteTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(paipu_store, "REPLAYS_DIR", self.root))
        self.enterContext(patch.object(paipu_store, "INDEX_PATH", self.root / "index.json"))
        self.enterContext(patch.object(sets.study_catalog, "PATH", self.root / "catalog.json"))
        self.enterContext(patch.object(sets, "_cached", None))
        self.enterContext(patch.object(sets, "_recent", deque(maxlen=2)))
        self.enterContext(patch.object(coach, "_sessions", OrderedDict()))
        self.snapshot = self.enterContext(patch.object(sets.replay_intake, "_snapshot",
            return_value=_snapshot(A=[_row()], B=[_row(best=1)], C=[_row()])))
        self.bank = self.enterContext(patch.object(coach, "_building",
                                                  side_effect=lambda: nullcontext(object())))
        self.enterContext(patch.object(sets.review_paipu, "load_paipu_bytes",
                                      return_value=dict(ruleset="mjsoul", game_mode="4p-red-half")))
        self.enterContext(patch.object(coach, "_position", side_effect=_puzzle))
        folder = self.root / "majsoul"
        folder.mkdir()
        for game in "ABC":
            (folder / f"{game}.json").write_bytes(game.encode())

    def test_menu_shares_read_refreshes_on_index_change_and_never_trains(self):
        info = sets.menu()
        self.assertEqual((info["covered"], info["total"]), (3, 3))
        self.assertEqual(len(info["topics"]), 6)
        self.assertEqual(info["topics"][1]["key"], "guard")
        first, *rest = info["topics"]
        self.assertTrue(first["available"])
        self.assertEqual((first["hands"], first["controls"]), (3, 1))
        self.assertFalse(rest[-1]["available"])
        self.assertEqual(sets.menu(), info)
        self.snapshot.assert_called_once()
        paipu_store.INDEX_PATH.write_text("{}", encoding="utf-8")
        self.assertEqual(sets.menu(), info)
        self.assertEqual(self.snapshot.call_count, 2)
        self.bank.assert_not_called()
        self.assertFalse((self.root / "training.sqlite3").exists())

    def test_no_answers_exposed_before_complete_idempotent_submission(self):
        ticket = sets.practice("threat")
        self.assertEqual(len(ticket["questions"]), 3)
        self.assertEqual(ticket["mode"], "pair")
        for q in ticket["questions"]:
            self.assertEqual([a["label"] for a in q["actions"]], ["move-1", "move-2"])
            for field in ("pair", "tip", "actual", "q", "gap", "wall", "replay", "is_actual",
                          "entry_id", "action_idx", "digest", "stamp"):
                self.assertNotIn(f'"{field}"', json.dumps(q))
        token = ticket["token"]
        with self.assertRaises(HTTPException):
            coach.submit(coach.Submit(token=token, picks=[0, 0]))
        req = coach.Submit(token=token, picks=[0]*3)
        results = coach.submit(req)["results"]
        pairs = [r["pair"] for r in results]
        self.assertEqual({p["entry_id"] for p in pairs}, set("ABC"))
        for p in pairs:
            self.assertIn("上家 2 副露", p["tip"])
            self.assertIn("1 向听", p["tip"])
            self.assertEqual((p["seat"], p["event"], p["hand"]), (1, 3, 1))
        self.assertEqual(results, coach.submit(req)["results"])
        with self.assertRaises(HTTPException):
            coach.submit(coach.Submit(token=token, picks=[1]*3))
        first, *rest = sets.menu()["topics"]
        self.assertEqual(first["training"], dict(n=3, good=1, bad=2, hands=3))
        self.assertFalse(any(t["training"]["n"] for t in rest))
        self.assertFalse(coach_records.stats())
        self.snapshot.assert_called_once()

    def test_unknown_or_sparse_section_never_builds(self):
        for key, status in (("unknown", 404), ("call", 409)):
            with self.assertRaises(HTTPException) as ctx:
                sets.practice(key)
            self.assertEqual(ctx.exception.status_code, status)
        self.bank.assert_not_called()

    def test_guard_annotations_and_opportunity_number_only_after_complete_submission(self):
        self.snapshot.return_value = _snapshot(A=[_guard_row(best=1), _guard_row(event=6)],
                                                B=[_guard_row(best=1)], C=[_guard_row()])

        def puzzle(*args):
            pz = _puzzle(*args)
            pz["board"].update(melds=[[], [], [], []], riichi_declared=[False, True, False, False])
            for move in pz["all_legal"]:
                move.update(shanten=1, ukeire=5, genbutsu_vs=[1] if move["pai"] == "2m" else [])
            return pz

        with patch.object(coach, "_position", side_effect=puzzle):
            ticket = sets.practice("guard")
        self.assertEqual(ticket["title"], "门清对立直")
        for hidden in ("genbutsu_vs", "ukeire", "opportunity", "实战切", "首选切", "tip"):
            self.assertNotIn(hidden, json.dumps(ticket, ensure_ascii=False))
        results = coach.submit(coach.Submit(token=ticket["token"], picks=[0]*3))["results"]
        tips = {r["pair"]["entry_id"]: r["pair"]["tip"] for r in results}
        self.assertIn("本局第 2 次", tips["A"])
        self.assertIn("本局第 1 次", tips["B"])
        self.assertIn("可切现物 1 种（二万）", tips["C"])
        menu = {t["key"]: t for t in sets.menu()["topics"]}
        self.assertEqual(menu["guard"]["training"]["n"], 3)
        self.assertEqual(menu["guard"]["bad_at_first"], 1)
        self.assertEqual(menu["guard"]["bad_hands"], 2)
        self.assertEqual(menu["threat"]["training"]["n"], 0)

    def test_changed_bytes_reject_entire_set_even_after_menu_read(self):
        sets.menu()
        (self.root / "majsoul" / "B.json").write_bytes(b"D")
        with self.assertRaises(HTTPException) as ctx:
            sets.practice("threat")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertFalse(coach._sessions)
        self.assertFalse(sets._recent)
        sets.menu()
        self.assertEqual(self.snapshot.call_count, 2)

    def test_changed_model_grade_or_candidate_rejects_entire_set(self):
        with patch.object(sets.move_diagnosis, "diagnose", return_value=dict(grade="ok", gap=0, best_idx=1)):
            with self.assertRaises(HTTPException) as ctx:
                sets.practice("threat")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertFalse(coach._sessions)
        self.assertFalse(sets._recent)
        with patch.object(coach, "_position", side_effect=lambda *a: _puzzle(*a) | dict(
                ranked=[dict(label="new model")])):
            with self.assertRaises(HTTPException) as ctx:
                sets.practice("open")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertFalse(coach._sessions)


if __name__ == "__main__":
    unittest.main()
