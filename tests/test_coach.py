"""Training sessions are scored on the server, independently of old puzzle history."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from pydantic import ValidationError

import coach
import coach_records as log
import paipu_store
import move_diagnosis


def card(face="1p", reverse=False):
    options = [dict(action_idx=0, label="切一万", mjai_type="dahai", pai="1m", q=1.0, rank=1),
               dict(action_idx=1, label="切二万", mjai_type="dahai", pai="2m", q=0.0, rank=2),
               dict(action_idx=2, label="切三万", mjai_type="dahai", pai="3m", q=.8, rank=3)]
    if reverse:
        options[1]["q"] = 2.0
        options[1], options[0] = options[0], options[1]
    options.sort(key=lambda o: -o["q"])
    for i, o in enumerate(options,1):
        o["rank"]=i
    p = dict(board=dict(human_hand=[face], melds=[[]]*4), turn=6, shanten=2, waits=[], at_furiten=False,
             all_legal=options, ranked=options, replay={"ruleset":"mjsoul", "game_mode":"4p-red-half", "seed":1, "wall":"secret"},
             hidden_hands=["secret"], ron_tiles=["secret"], analysis={"answer":"secret"},
             similar={"code":"discard_shape", "exact":True, "level":"close", "topic":"discard"})
    p["diagnoses"] = move_diagnosis.diagnoses(p)
    return p


class TrainingTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(paipu_store, "REPLAYS_DIR", self.folder))
        self.enterContext(patch.multiple(coach, _sessions=OrderedDict(), _profiles=OrderedDict(),
                                         _recent=OrderedDict()))
        self.bank = Mock()
        self.enterContext(patch.object(coach, "get_puzzle_bank", return_value=self.bank))

    def issue(self, mode="similar"):
        issued = coach._issue(mode, "seat-A", [card(), card("2s", True)], [], "test-key")
        self.token = issued["token"]
        self.choices = [[o["pai"] for o in q["actions"]] for q in issued["questions"]]
        return issued

    def send(self, picks=None):
        if picks is None:
            picks = self.select("1m", "2m")
        return coach.submit(coach.Submit(token=self.token, picks=list(picks)))

    def select(self, *tiles):
        return [a.index(t) for a,t in zip(self.choices, tiles, strict=True)]

    def test_no_answers_or_hidden_state_before_submit_and_order_is_not_value_order(self):
        data = self.issue()
        self.assertEqual(set(data), {"mode","token","questions"})
        a, b = data["questions"]
        self.assertEqual(set(a), {"board","turn","shanten","waits","at_furiten","game_mode","actions"})
        self.assertEqual(a["actions"], b["actions"])
        self.assertNotIn("secret", str(a))
        for opt in a["actions"]:
            self.assertEqual(set(opt), {"label","pai","mjai_type","consumed"})
        for invalid in ([0], [0, 1, 2], [-1, 0], [0, 3]):
            with self.assertRaises(HTTPException):
                self.send(invalid)
        for invalid in ([True, 0], [1.1, 0], ["1", 2]):
            with self.assertRaises(ValidationError):
                self.send(invalid)
        self.assertEqual(log.stats(), [])
        result = self.send()["results"]
        self.assertEqual([r["grade"] for r in result], ["ok","ok"])
        self.assertNotIn("replay", result[0])

    def test_retries_are_idempotent_even_after_completing_in_another_worker(self):
        self.issue()
        with ThreadPoolExecutor(max_workers=4) as pool:
            attempts=list(pool.map(lambda _:self.send(), range(8)))
        self.assertTrue(all(r == attempts[0] for r in attempts))
        with self.assertRaises(HTTPException):
            self.send((1,1))
        self.assertEqual(log.stats(["seat-A"])[0]["n"], 2)
        self.assertEqual(log.stats(["seat-B"]), [])
        self.assertFalse((self.folder/"study_progress.json").exists())

    def test_first_choice_below_04_counts_and_one_is_a_bad_move(self):
        self.issue()
        results=self.send(self.select("3m", "1m"))["results"]
        self.assertEqual([r["grade"] for r in results],["ok","bad"])
        self.assertEqual(log.stats()[0]["bad"],1)
        self.assertEqual(log.stats()[0]["good"],1)

    def test_coverage_is_atomic_and_skipped_cards_cannot_appear_again(self):
        log.reserve(["seen"])
        with self.assertRaises(ValueError):
            log.reserve(["new","seen"])
        self.assertEqual(log.seen(),{"seen"})
        self.assertFalse(log.stats())
        p = card()
        with patch("similar_drills.generate",return_value=[p]):
            with self.assertRaises(ValueError):
                coach._questions(self.bank,coach.Start(mode="similar"),p,1,"seat-A")

    def test_no_rollout_with_unsubmitted_or_expired_tickets(self):
        self.issue("variation")
        req=coach.Rollout(token=self.token, position=0,second=1,n=10)
        with self.assertRaises(HTTPException):
            coach.rollout(req)
        self.send()
        with self.assertRaises(HTTPException):
            coach.rollout(req.model_copy(update={"second":0}))
        with self.assertRaises(HTTPException):
            coach.rollout(req.model_copy(update={"position":-1}))
        self.bank.start_deep_analysis.assert_not_called()
        coach.rollout(req)
        args=self.bank.start_deep_analysis.call_args.kwargs
        self.assertEqual((args["horizon"],args["perspective"],args["n_rollouts"],args["queued"]),
                         ("match","public",200,True))
        self.assertEqual([o["action_idx"] for o in args["ranked"]],[0,1])
        coach._sessions[self.token]["until"]=0
        with self.assertRaises(HTTPException):
            coach.rollout(req)
        with self.assertRaises(HTTPException) as err:
            self.send()
        self.assertEqual(err.exception.status_code,410)

    def test_failed_disk_write_can_be_retried_without_losing_first_verdict(self):
        self.issue()
        with patch.object(log,"commit",side_effect=OSError()):
            with self.assertRaises(HTTPException) as err:
                self.send()
        self.assertEqual(err.exception.status_code,503)
        self.assertFalse(coach._sessions[self.token].get("submitted"))
        self.assertEqual(self.send()["stats"][0]["n"],2)

    def test_delayed_checks_require_previous_day_and_same_training_scope(self):
        class Tomorrow(date):
            @classmethod
            def today(cls):
                return date.today()+timedelta(days=1)
        self.issue()
        self.send()
        self.assertEqual(log.due("seat-A"),[])
        self.issue("check")
        with self.assertRaises(HTTPException):
            self.send()
        with patch.object(log,"date",Tomorrow):
            self.assertEqual(log.due("seat-A"),[dict(key="test-key",code="discard_shape")])
            self.assertEqual(log.due("seat-B"),[])
            self.send()
            self.send()
            self.assertEqual(log.due("seat-A"),[])
            self.issue("check")
            with self.assertRaises(HTTPException):
                self.send()
            self.assertEqual({r["mode"]:r["today"] for r in log.stats()},{"check":2,"similar":0})

    def test_variable_source_cycles_hands_and_skips_unusable_turn(self):
        late = [dict(round_idx=1,ev_idx=n) for n in range(8)] + [dict(round_idx=2,ev_idx=1)]
        req = coach.Start(mode="variation",entry_id="test")
        with patch.object(coach,"_read",return_value=({"pov_seat":1},b"",{},"a")), \
             patch.object(coach,"_profile",return_value=({}, {},late)), \
             patch.object(coach,"load_paipu_bytes",return_value={}), \
             patch.object(coach.secrets.SystemRandom,"shuffle",lambda *args:None):
            seed,choice,scope=coach._source(self.bank,req)
        with patch.object(coach,"_position",side_effect=[ValueError(),card()]) as pose, \
             patch("score_variations.generate",return_value=["three"]):
            self.assertEqual(coach._questions(self.bank,req,seed,choice,scope),(["three"],[]))
            self.assertEqual([c.args[-1]["round_idx"] for c in pose.call_args_list],[1,2])

    def test_personal_answer_can_differ_from_original_with_matching_concrete_move(self):
        pz=card()
        next(o for o in pz["all_legal"] if o["action_idx"]==1)["is_actual"]=True
        row={"actual_label":"切二万","best_label":"切一万"}
        req=coach.Start(mode="similar",entry_id="test",key="key",action_idx=0,action_label="切一万")
        with patch.object(coach,"_read",return_value=({"pov_seat":1},b"",{},"a")), \
             patch.object(coach,"_profile",return_value=({}, {"key":row},[])), \
             patch.object(coach,"load_paipu_bytes",return_value={}), \
             patch.object(coach,"_position",return_value=pz):
            self.assertEqual(coach._source(self.bank,req),(pz,0,"a"))
            req.action_label="切三万"
            with self.assertRaises(ValueError):
                coach._source(self.bank,req)

    def test_current_replay_and_model_are_required(self):
        meta={"source":"tenhou","pov_seat":1,"category":"majsoul","ruleset":"mjsoul"}
        with patch.object(paipu_store,"load_entry_bytes",return_value=(meta,b"")):
            with self.assertRaises(ValueError):
                coach._read("test")
            meta["source"]="majsoul"
            with self.assertRaises(ValueError):
                coach._read("test")

    def test_delayed_check_keeps_the_new_skill_even_if_the_original_error_is_different(self):
        p = card()
        moves = p["all_legal"]
        for o, (kind, idx, q) in zip(moves, (("reach",103,0.),("dahai",3,-1.2),("reach",104,-1.8))):
            o.update(mjai_type=kind, action_idx=idx, q=q, is_actual=idx==3)
        row=dict(actual_label=moves[1]["label"], best_label=moves[0]["label"])
        self.assertEqual(move_diagnosis.diagnose(p,3)["code"],"riichi_decision")
        req=coach.Start(mode="check",entry_id="test",key="key",focus="riichi_discard")
        with patch.object(coach,"_read",return_value=({"pov_seat":1},b"",{},"a")), \
             patch.object(coach,"_profile",return_value=({}, {"key":row},[])), \
             patch.object(coach,"load_paipu_bytes",return_value={}), \
             patch.object(coach,"_position",return_value=p):
            self.assertEqual(coach._source(self.bank,req),(p,104,"a"))
            req.focus="call_method"
            with self.assertRaises(ValueError):
                coach._source(self.bank,req)

    def test_unmatched_questions_do_not_create_or_consume_blind_checks(self):
        p=card("2s")
        p["similar"]["exact"]=False
        ticket=coach._issue("similar","seat-A",[p],[],"key")
        coach.submit(coach.Submit(token=ticket["token"],picks=[0]))
        with log.db() as c:
            self.assertEqual(log._pending(c,"seat-A","9999-01-01"),[])
        self.assertEqual(log.stats()[0]["n"],1)
        req=coach.Start(mode="check",entry_id="test",key="key",focus="discard_shape")
        with patch("similar_drills.generate",return_value=[p]) as gen, \
             patch.object(log,"due",return_value=[dict(key="key",code="discard_shape")]):
            with self.assertRaisesRegex(ValueError,"保留盲测"):
                coach._questions(self.bank,req,card(),1,"seat-A")
            gen.return_value=[p,card("3s")]
            cards, fingerprints=coach._questions(self.bank,req,card(),1,"seat-A")
            self.assertEqual(len(fingerprints),1)
            self.assertTrue(cards[0]["similar"]["exact"])
            req.key="different"
            with self.assertRaises(ValueError):
                coach._questions(self.bank,req,card(),1,"seat-A")
        self.assertEqual(log.seen(),set())

    def test_practice_after_a_morning_check_schedules_a_new_blind_check(self):
        rows=[dict(focus="riichi_both",grade="ok",gap=0,topic="riichi",level="close")]
        log.commit("first","similar","A",rows,[1],"item1")
        with log.db() as c:
            c.execute("UPDATE attempts SET day='2001-01-01'")
        log.commit("second","check","A",rows,[1],"item1")
        log.commit("third","similar","A",rows,[1],"item2")
        self.assertEqual(log.due("A"),[])
        with log.db() as c:
            self.assertEqual(log._pending(c,"A","9999-01-01"),[dict(key="item2",code="riichi_both")])
