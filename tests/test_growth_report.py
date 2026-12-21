"""Chronological, POV-only reports. All exercises, logs and scores are synthetic."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

import analysis_cache
import growth_report as gr


EPOCH = int(datetime(2026, 1, 1, 12).timestamp())
SCORES = [37000, 28000, 24000, 11000]


def entry(i, **fields):
    base = dict(id=f"game{i}", category="majsoul", source="majsoul", ruleset="mjsoul",
                game_mode="4p-red-half", room_id=12, ms_uuid=f"test-game-{i}",
                start_time=EPOCH+i*86400, created_at=EPOCH-i*60, seat_detected=True,
                account_key=gr._AUGUST, pov_seat=3, model_tag=gr.MiaiModel.tag,
                score_version=gr.SCORE_VERSION, ledger_version=gr.LEDGER_VERSION,
                seats=[dict(seat=s, score=v, rank=s+1, name="player", decisions=1, bad_count=1)
                       for s, v in enumerate(SCORES)])
    return dict(base, **fields)


def catalog(n):
    return dict(study_catalogs=[dict(room_id=12, account_key=gr._AUGUST, game_mode="4p-red-half",
                as_of="2026-12-01", records=[dict(uuid=f"test-game-{i}", start_time=EPOCH+i*86400,
                seat=3, rank=4, gap=SCORES[2]-SCORES[3], scores=SCORES) for i in range(n)])])


def hand(i=0, **kw):
    return dict(dict(round_idx=i, label=f"局{i}", chang=1, ju=2, won=False, dealt_in=False,
                     opened=False, to_open=False), **kw)


def action(topic="discard", bad=True, **kw):
    return dict(dict(topic=topic, round_idx=0, turn=2, scores=SCORES, melds=[0]*4,
                     riichi=[False]*4, actual_idx=3, best_idx=5,
                     q_loss=gr.Q_BAD_MIN if bad else 0.0, is_bad=bad), **kw)


def analysis(rows=None, rounds=None):
    return dict(pov_seat=3, decisions=rows or [action()], rounds=rounds or [hand()])


def summary(rows, rounds=None, room=12):
    e = entry(0)
    e["seats"][3].update(decisions=len(rows), bad_count=sum(r["is_bad"] for r in rows))
    return gr._summary(gr.Slot(EPOCH, 3, e), analysis(rows, rounds), room)


class GrowthTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.enterContext(patch.object(gr, "_AUGUST", gr.paipu_store.account_key(10001)))
        self.enterContext(patch.object(gr.paipu_store, "REPLAYS_DIR", self.tmp))

    def test_population_cut_before_matching_and_no_inference(self):
        # 35 real matches. Only the oldest and newest exist on disk. Imports
        # are in reverse order, which cannot influence date or coverage.
        with patch.object(analysis_cache, "get_many", return_value={"game34": analysis()}) as get_many:
            with patch.object(gr.MiaiModel, "get", side_effect=AssertionError):
                d = gr._build(gr.Request(window=30), [entry(0), entry(34)], catalog(35))
        self.assertEqual([e["id"] for e in get_many.call_args.args[0]], ["game34"])
        self.assertEqual(d["total"]["status"], {"missing": 29, "ready": 1})
        self.assertEqual(d["total"]["ranks"], [0, 0, 0, 30])
        self.assertEqual(d["total"]["far"], 30)
        self.assertEqual(d["total"]["oldest"], EPOCH+5*86400)
        self.assertEqual(d["total"]["scenes"]["all"]["n"], 1)
        self.assertEqual(d["earlier"]["ready"], 0)
        self.assertEqual(d["latest"]["ready"], 1)
        self.assertEqual([p["n"] for p in d["periods"]], [6]*5)
        self.assertEqual([p["ready"] for p in d["periods"]], [0, 0, 0, 0, 1])
        self.assertNotIn("test-game-", json.dumps(d))
        self.assertFalse(list(self.tmp.iterdir()))

    def test_same_name_other_account_and_other_room_stay_separate(self):
        with patch.object(analysis_cache, "get_many", return_value={}):
            d = gr._build(gr.Request(window=0), [entry(1), entry(2, room_id=9),
                           entry(3, account_key="a"*24), entry(4, room_id=11),
                           entry(5, room_id=None), entry(6, account_key=""),
                           entry(7, start_time=None), entry(8, seat_detected=False)], {})
        self.assertEqual(d["skipped"], 5)
        self.assertEqual(len(d["scopes"]), 3)
        self.assertTrue(d["course"])
        self.assertEqual(d["total"]["status"], {"pending": 1})
        self.assertEqual(d["total"]["scenes"]["all"]["n"], 0)
        self.assertEqual(d["earlier"]["n"], 0)
        self.assertEqual(d["latest"]["n"], 1)
        other = gr._build(gr.Request(), [entry(3, account_key="a"*24)], {})
        self.assertFalse(other["course"])
        self.assertEqual(other["training"], {})

    def test_confirmed_converted_pov_can_use_snapshot_but_native_wins(self):
        converted = entry(0, id="converted", converted=True, account_key="", start_time=None,
                          room_id=None, created_at=EPOCH+9)
        native = entry(0)
        native["seats"].reverse()
        for rows, expected in (([converted], "converted"), ([converted, native], "game0")):
            groups, skipped = gr._scopes(rows, catalog(1)["study_catalogs"])
            self.assertEqual(skipped, 0)
            self.assertEqual(len(groups), 2)
            for group in groups:
                self.assertEqual(len(group["games"]), 1)
                self.assertEqual(group["games"][0].entry["id"], expected)
        for patch_fields in (dict(seat_detected=None), dict(converted=False), dict(pov_seat=2),
                             dict(ms_uuid="not-matched"), dict(account_key="b"*24),
                             dict(room_id=9), dict(start_time=EPOCH+1), dict(room="金之间·半庄"),
                             dict(room="玉之间·东风"), dict(room="友人场")):
            with self.subTest(fields=patch_fields):
                groups, skipped = gr._scopes([dict(converted, **patch_fields)], catalog(1)["study_catalogs"])
                self.assertEqual(skipped, 1)
                self.assertEqual(len(groups), 1)
                self.assertIsNone(groups[0]["games"][0].entry)

    def test_wrong_scores_and_wrong_owner_never_count(self):
        wrong = entry(0)
        wrong["seats"][0]["score"] += 1
        d = gr._build(gr.Request(), [wrong, entry(1, pov_seat=0), entry(2, account_key="f"*24)], catalog(3))
        self.assertEqual(len(d["scopes"]), 1)
        self.assertEqual(d["total"]["ready"], 0)
        self.assertEqual(d["total"]["known"], 3)
        self.assertEqual(d["skipped"], 3)

    def test_outdated_missing_or_invalid_are_not_clean_games(self):
        cache = dict(game0=analysis(), game1=dict(analysis(), pov_seat=0),
                     game2=analysis([action(turn=3, q_loss=0)]))
        with patch.object(analysis_cache, "get_many", return_value=cache):
            d = gr._build(gr.Request(), [entry(i) for i in range(4)] +
                          [entry(4, model_tag="old")], catalog(6))
        self.assertEqual(d["total"]["status"], dict(missing=1, pending=1, ready=1, invalid=2, outdated=1))
        self.assertEqual(d["total"]["outcomes"]["hands"], 1)
        self.assertEqual(d["total"]["scenes"]["all"]["games"], 1)

    def test_batches_disjoint_periods_and_entries_for_examples(self):
        def get_many(group):
            self.assertLessEqual(len(group), 32)
            return {e["id"]: analysis() for e in group}
        with patch.object(analysis_cache, "get_many", side_effect=get_many) as get:
            d = gr._build(gr.Request(window=0), [entry(i) for i in range(73)], {})
        self.assertEqual(get.call_count, 3)
        self.assertEqual(sum(row["n"] for row in d["periods"]), 73)
        self.assertEqual(d["earlier"]["n"]+d["latest"]["n"], 73)
        self.assertLess(d["earlier"]["newest"], d["latest"]["oldest"])
        self.assertEqual([x["entry_id"] for x in d["examples"]["place"]], ["game72", "game71", "game70"])
        self.assertEqual(d["total"]["scenes"]["place"]["worst"], 1)

    def test_public_meld_pressure_and_actual_deal_in_are_different(self):
        data = summary([
            action("pressure", melds=[2, 0, 0, 0]),
            action("pressure", melds=[2, 0, 0, 1]),
            action("pressure", False, melds=[2, 0, 0, 1], riichi=[False, True, False, False]),
            action("pressure", round_idx=1, riichi=[True, False, False, False]),
        ], [hand(dealt_in=True, opened=True, to_open=True), hand(1, dealt_in=True, to_open=True),
            hand(2, dealt_in=True, opened=True), hand(3, won=True)])
        self.assertEqual(dict(data["outcomes"]), dict(hands=4, loss=3, opened=2, to_open=2,
                                                     loss_open=2, won=1, overlap=1))
        c = data["counts"]
        self.assertEqual((c["open"]["bad"], c["open"]["n"]), (1, 2))
        self.assertEqual((c["threat"]["bad"], c["threat"]["hands"]), (2, 1))
        self.assertEqual((c["guard"]["n"], c["pressure"]["n"]), (1, 4))
        self.assertEqual((c["all"]["bad"], c["all"]["bad_hands"], c["all"]["worst"]), (3, 2, 2))

    def test_missed_extra_and_tile_only_decisions(self):
        data = summary([
            action("call", actual_idx=45, best_idx=41),
            action("call", actual_idx=38, best_idx=45),
            action("call", actual_idx=41, best_idx=45, melds=[0, 0, 0, 1]),
            action("riichi", actual_idx=114, best_idx=11),
            action("riichi", actual_idx=4, best_idx=37),
            action("riichi", actual_idx=105, best_idx=109),
            action("riichi", False, actual_idx=10, best_idx=10),
        ])
        c = data["counts"]["call"]
        self.assertEqual((c["n"], c["taken"], c["missed"], c["extra"]), (2, 1, 1, 1))
        r = data["counts"]["riichi"]
        self.assertEqual((r["n"], r["taken"], r["missed"], r["extra"], r["variant"]), (4, 2, 1, 1, 1))

    def test_initial_opportunity_is_not_the_first_disagreement(self):
        # All reactions have turn 2. A skipped call remains a real opportunity
        # even if a later call is taken. A later mistake cannot replace it.
        rows = [
            action("discard", ev_idx=1),
            action("call", False, actual_idx=45, best_idx=45, ev_idx=2),
            action("call", actual_idx=45, best_idx=41, ev_idx=3),
            action("call", actual_idx=38, best_idx=45, ev_idx=4),
            action("call", actual_idx=41, best_idx=45, ev_idx=5, melds=[0, 0, 0, 1]),
            action("call", actual_idx=41, best_idx=45, ev_idx=1, round_idx=1),
            action("call", False, actual_idx=45, best_idx=45, ev_idx=1, round_idx=2)
        ]
        s = gr.Slot(EPOCH, 3, entry(0), status="ready")
        s.entry["seats"][3].update(decisions=len(rows), bad_count=5)
        cache = dict(analysis(rows, [hand(i) for i in range(4)]), digest="a"*64)
        s.summary = gr._summary(s, cache, 12)
        c = gr._counts([s], "call")
        self.assertEqual([c[k] for k in ("n", "bad", "hands", "bad_hands", "repeated_hands", "worst")],
                         [5, 3, 3, 2, 1, 2])
        self.assertEqual([c["first"][k] for k in ("n", "bad", "taken", "missed", "extra", "bad_games")],
                         [3, 1, 1, 0, 1, 1])
        self.assertEqual([c["first_bad"][k] for k in ("n", "bad", "taken", "missed", "extra")],
                         [2, 2, 1, 1, 1])
        self.assertEqual(s.summary["examples"]["call"]["missed"]["event"], 3)
        old = gr._examples([s])["call"]
        initial = gr._examples([s], "first_examples")["call"]
        self.assertEqual(len(old), 1)
        self.assertEqual(initial, [dict(entry_id="game0", seat=3, start=EPOCH, hand=1, label="局1",
                                        turn=2, event=1, stamp="a"*64)])
        self.assertNotIn("missed", s.summary["first_examples"]["call"])
        self.assertNotIn("best_idx", json.dumps(initial))
        self.assertEqual(gr._counts([s], "all")["first"]["bad"], 2)

    def test_first_direction_and_same_or_different_cut_across_games(self):
        # Includes generic declaration (37), two types of five, same direction
        # different tiles, and a later disagreement after an initial pass.
        rows = [
            action("riichi", actual_idx=5, best_idx=105),
            action("riichi", actual_idx=105, best_idx=9),
            action("riichi", False, round_idx=1, actual_idx=6, best_idx=6),
            action("riichi", round_idx=1, actual_idx=134, best_idx=4),
            action("riichi", round_idx=2, actual_idx=4, best_idx=37),
            action("riichi", round_idx=3, actual_idx=103, best_idx=108),
            action("riichi", round_idx=4, actual_idx=3, best_idx=8)
        ]
        slots = [gr.Slot(EPOCH+i, 3, entry(i), status="ready",
                          summary=summary(rows, [hand(h) for h in range(5)])) for i in range(2)]
        # Matching local hand IDs in two different games are separate samples.
        c = gr._period(slots)["scenes"]["riichi"]
        self.assertEqual((c["games"], c["bad_games"], c["hands"], c["first"]["bad_games"]), (2, 2, 10, 2))
        self.assertEqual(c["repeated_hands"], 2)
        for group, expected in ((c, [14, 12, 4, 4, 4, 2, 4, 2]),
                                (c["first"], [10, 8, 4, 0, 4, 2, 0, 2]),
                                (c["first_bad"], [10, 10, 4, 2, 4, 2, 2, 2])):
            self.assertEqual([group[k] for k in ("n", "bad", "missed", "extra", "variant",
                                                 "same_cut", "diff_cut", "unknown_cut")], expected)
            self.assertEqual((group["variant_taken"], group["variant_skipped"]), (2, 2))
            for direction, buckets in group["cut"].items():
                self.assertEqual(sum(buckets.values()), group[direction])
        self.assertEqual(c["first_bad"]["cut"]["extra"]["diff_cut"], 2)
        self.assertEqual(c["first"]["cut"]["missed"]["unknown_cut"], 2)

    def test_repeated_or_invalid_event_sequence_quarantines_only_affected_game(self):
        cache = {}
        entries = []
        for i, event in enumerate((7, 6, True, 8)):
            e = entry(i)
            e["seats"][3].update(decisions=2, bad_count=2)
            entries.append(e)
            cache[e["id"]] = analysis([action(ev_idx=7), action(ev_idx=event)])
        with patch.object(analysis_cache, "get_many", return_value=cache):
            d = gr._build(gr.Request(), entries, catalog(len(entries)))
        self.assertEqual(d["total"]["status"], dict(invalid=3, ready=1))
        valid = d["total"]["scenes"]["all"]
        self.assertEqual((valid["n"], valid["hands"], valid["first"]["bad"], valid["first_bad"]["n"]),
                         (2, 1, 1, 1))
        self.assertEqual(d["first_examples"]["all"][0]["event"], 7)
        self.assertEqual(d["model"], gr.MiaiModel.tag)
        self.assertEqual(d["bad_threshold"], gr.Q_BAD_MIN)

    def test_pressure_context_changes_after_initial_opportunity(self):
        rows = [action("pressure", False, melds=[2, 0, 0, 0]),
                action("pressure", False, melds=[2, 0, 0, 1]),
                action("pressure", melds=[2, 0, 0, 1]),
                action("pressure", melds=[2, 0, 0, 1], riichi=[False, True, False, False]),
                action("pressure", round_idx=1, melds=[0, 0, 0, 1], riichi=[False, True, False, False])]
        s = gr.Slot(EPOCH, 3, entry(0), status="ready", summary=summary(rows, [hand(), hand(1)]))
        scenes = gr._period([s])["scenes"]
        threat, opened = scenes["threat"], scenes["open"]
        self.assertEqual((threat["n"], threat["own_open"], threat["own_open_bad"]), (3, 2, 1))
        self.assertEqual((threat["first"]["own_open"], threat["first_bad"]["own_open"]), (0, 1))
        self.assertEqual((opened["n"], opened["vs_riichi"], opened["vs_riichi_bad"]), (4, 2, 2))
        self.assertEqual((opened["first"]["vs_riichi"], opened["first_bad"]["vs_riichi"]), (1, 1))
        self.assertEqual((opened["first"]["bad"], opened["first_bad"]["bad"], opened["repeated_hands"]),
                         (1, 2, 1))
        self.assertEqual((scenes["pressure"]["n"], scenes["all"]["n"]), (5, 5))

    def test_empty_scenes_and_periods_keep_initial_and_affected_populations_separate(self):
        for scene in gr._period([])["scenes"].values():
            self.assertEqual((scene["first"]["n"], scene["first_bad"]["n"], scene["repeated_hands"]), (0, 0, 0))
        slots = []
        for i in (1, 0, -1):
            rows = [action("call", False, actual_idx=45, best_idx=45), action("call", actual_idx=45, best_idx=41)]
            slots.append(gr.Slot(EPOCH+i*86400, 3, entry(i), status="ready", summary=summary(rows)))
        training = {"call": {"start": datetime.fromtimestamp(EPOCH).date().isoformat()}}
        gr._track(slots, training)
        for half in ("before", "after"):
            c = training["call"][half]
            self.assertEqual((c["n"], c["first"]["n"], c["first"]["bad"], c["first_bad"]["missed"]),
                             (2, 1, 0, 1))
            self.assertEqual((c["games"], c["bad_games"], c["first"]["bad_games"]), (1, 1, 0))

    def test_pressure_shape_is_before_the_current_discard(self):
        rows = [action("pressure", bad, round_idx=h, shanten=shanten, melds=[2, 0, 0, 1])
                for h, bad, shanten in [(0, False, 2), (0, True, 1), (0, True, 0),
                                        (1, True, 0), (2, True, None)]]
        slot = gr.Slot(EPOCH, 3, entry(0), summary=summary(rows, [hand(i) for i in range(3)]))
        for tag in ("pressure", "threat", "open"):
            c = gr._counts([slot], tag)
            for part, expected in ((c, [5, 2, 1, 1, 0]), (c["first"], [3, 1, 0, 1, 0]),
                                   (c["first_bad"], [3, 1, 1, 0, 0])):
                self.assertEqual([part[k] for k in ("n", "tenpai_bad", "one_away_bad", "two_plus", "two_plus_bad")],
                                 expected)

    def test_south_position_at_time_of_choice_never_final_rank(self):
        rows = [action(scores=[25000]*4), action(scores=[20000, 20000, 22000, 38000]),
                action(round_idx=1), action(round_idx=2), action("win"),
                action(round_idx=3, scores=[40000, 33000, 10000, 17000])]
        hands = [hand(), hand(1, ju=1), hand(2, chang=2), hand(3, ju=3)]
        c = summary(rows, hands)["counts"]
        self.assertEqual([c["chase"][k] for k in ("n", "fourth", "far")], [2, 2, 1])
        self.assertEqual([c["place"][k] for k in ("n", "fourth", "far")], [2, 1, 0])
        self.assertEqual(c["all"]["n"], len(rows))
        east = summary(rows, hands, room=11)["counts"]
        self.assertNotIn("place", east)
        self.assertNotIn("chase", east)

    def test_choose_both_directions_from_different_games_without_spoilers(self):
        games = []
        for i in range(5):
            actual, best = (2, 102) if i != 4 else (102, 2)
            row = action("riichi", actual_idx=actual, best_idx=best)
            s = gr.Slot(EPOCH-i, 3, entry(i))
            s.summary = gr._summary(s, analysis([row]), 12)
            games.append(s)
        examples = gr._examples(games)["riichi"]
        self.assertEqual([e["entry_id"] for e in examples], ["game0", "game1", "game4"])
        self.assertEqual(set(examples[0]), {"entry_id", "seat", "start", "hand", "label", "turn"})

    def test_training_read_only_current_version_and_exclusive_days(self):
        unit = json.loads(gr.august_course.COURSE.read_text(encoding="utf-8-sig"))[0]
        key, code = unit["cards"][0]["board_hash"], unit["id"]
        day = datetime.fromtimestamp(EPOCH).date()
        def add(mode, grade, offset, version=gr.coach_records._VERSION, scope=gr.august_course.SCOPE):
            db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,?)",
                       (mode, code, key, str(day+timedelta(days=offset)), grade, version, scope))
        file = self.tmp / "training.sqlite3"
        db = sqlite3.connect(file)
        with db:
            db.execute("CREATE TABLE attempts (mode,focus,level,day,grade,version,scope)")
            add("august", "ok", -2, version="obsolete")
            add("august", "ok", -1, scope="other")
            add("august", "bad", 0)
            add("august", "ok", 1)
            add("august_fresh", "mid", 1)
            add("august_check", "ok", 2)
        db.close()
        before = file.read_bytes()
        t = gr._training()
        self.assertEqual(file.read_bytes(), before)
        row = t[code]
        self.assertEqual(row["start"], str(day))
        self.assertEqual(row["first"], dict(good=0, bad=1, n=1))
        self.assertEqual(row["repeat"]["good"], 1)
        self.assertEqual((row["fresh"]["good"], row["check"]["good"]), (0, 1))
        slots = [gr.Slot(EPOCH+i*86400, 3, status="ready" if i in (-31, 0, 1) else "missing")
                 for i in range(35, -36, -1)]
        gr._track(slots, t)
        self.assertEqual((row["before"]["coverage"], row["before"]["ready"]), (30, 0))
        self.assertEqual((row["after"]["coverage"], row["after"]["ready"]), (30, 1))

    def test_empty_and_stale_selection(self):
        self.assertEqual(gr._build(gr.Request(), [], {})["scopes"], [])
        with self.assertRaises(ValidationError):
            gr.Request(window=500)
        with self.assertRaises(HTTPException) as caught:
            gr._build(gr.Request(scope_id="changed"), [], catalog(1))
        self.assertEqual(caught.exception.status_code, 409)

    def test_broken_training_database_does_not_hide_games(self):
        (self.tmp / "training.sqlite3").write_bytes(b"invalid")
        d = gr._build(gr.Request(), [], catalog(1))
        self.assertIn("training_error", d)
        self.assertEqual(d["total"]["known"], 1)
        self.assertEqual(d["total"]["ready"], 0)
