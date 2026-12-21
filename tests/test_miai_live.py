"""Live feedback, grading and wrong-move replay share one legal decision."""
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import miai_live as live
import miai_policy as ai
import server
from move_scoring import grade_decision
from puzzle_gen import PuzzleBank


class LiveTests(unittest.TestCase):
    def test_default_all_konten_but_preserve_explicit_levels(self):
        self.assertEqual(server.NewGameReq().difficulties, ["konten"]*3)
        self.assertEqual(server.ImportGameReq(seed=11).difficulties, ["konten"]*3)
        self.assertEqual(server.GameSession(seed=17)._ui_diffs(), ["konten"]*3)
        self.assertEqual(server._normalize_diffs(["master", "bad"]), ["master","konten","konten"])

    def test_physical_first_and_equivalent_discards(self):
        move = lambda p,draw: dict(type="dahai", pai=p, tsumogiri=draw)
        top = [(.35, move("1m",False)), (.34, move("5m",True)), (.30, move("5m",False)),
               (.009, move("5mr",True)), (.001, dict(type="reach_dahai", pai="1m"))]
        with patch.object(ai,"_matches",return_value=True):
            rows = live.candidates([(math.log(p),m) for p,m in top], [])
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["idx"], 0)
        self.assertAlmostEqual(rows[1]["miai_prob"], .64)
        self.assertGreater(rows[1]["training_loss"], 0)
        red = next(r for r in rows if r["mjai"]["pai"]=="5mr")
        self.assertTrue(grade_decision(dict(candidates=rows),red["idx"],1,"live")["is_bad"])
        self.assertEqual(live.hint(rows,0,True)["top"][0]["idx"],100)

    def test_weights_match_existing_training_thresholds(self):
        self.assertEqual(live.teacher.loss(.30,.50),.4)
        self.assertLess(live.teacher.loss(.01,.50),1)
        self.assertGreater(live.teacher.loss(.00999,.50),1)
        self.assertEqual(live.teacher.loss(.50,.50,top=True),0)

    def test_hint_does_not_change_play_and_undo_drops_mistake(self):
        session = server.GameSession("4p-red-east", seed=814, human_seat=0, ruleset="mjsoul")
        move = lambda p: dict(type="dahai",actor=0,pai=p)
        options = session.obs_map[0].legal_actions()
        names = list(dict.fromkeys(ai.tile136_to_mjai(o.tile) for o in options
                                    if o.tile is not None and ai.riichienv_action_to_idx(o)<37))
        low = next(i for i, o in enumerate(options) if o.tile is not None and ai.tile136_to_mjai(o.tile)==names[1])
        ranked = [(0,move(names[0])),(-6,move(names[1]))]
        with patch.object(ai.Policy,"rank",return_value=[ranked]), patch.object(ai,"available",return_value=True):
            h = session.get_miai_hint()
            self.assertIsNone(session.states[0]._selected)
            self.assertEqual(h,session.get_miai_hint())
            self.assertEqual(session.replay_steps,[])
            with patch.object(live,"evaluate",side_effect=AssertionError("recomputed hint")):
                session.apply_human_action(low)
            self.assertEqual(len(session._ledger),1)
            self.assertEqual(session._ledger[0][1]["best_label"],h["top"][0]["label"])
            self.assertEqual(session._ledger[0][1]["q_loss"],h["top"][1]["training_loss"])
            self.assertIn("0/0",session._bad_options)
            session.undo_last_human_action()
            self.assertEqual(session._ledger,[])
            self.assertEqual(session._bad_options,{})
            self.assertEqual(session.get_miai_hint(),h)

    def test_personal_queue_excludes_delayed_and_includes_non_miai_errors(self):
        opts = [dict(label="play",prob=.005),dict(label="skip",prob=.995)]
        turn = dict(turn=7,best=1,actual=0,options=opts,bad=False)
        with patch.object(live.teacher,"archive",return_value={(2,4):turn,(2,3):dict(turn,delayed=True)}):
            items, sources = live.personal_job(dict(source="majsoul",pov_seat=3),
                    dict(rounds=[dict(idx=2,label="东2局")]),b"sample",3)
        self.assertEqual(list(sources), [(2,4)])
        self.assertEqual(items[0]["actual"],"play")
        self.assertEqual(live.apply_cached_weights([{"label":o["label"]} for o in opts],turn)[0]["label"],"skip")

    def test_deep_and_preview_cancellation_are_separate(self):
        with patch("puzzle_gen.MiaiModel.get",return_value=NS(hw_profile={"prefetch_depth":0,"batch_rounds":1})):
            bank=PuzzleBank()
        bank._pending_jobs=[dict(puzzle_id=x) for x in ("p1","p2","deep_1")]
        bank.cancel_preview("deep_1")
        bank.cancel_preview("p1")
        self.assertEqual([j["puzzle_id"] for j in bank._pending_jobs],["p2","deep_1"])
