"""No stored identity, engine or account connection required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import miai_review as m
import miai_api as api


def opt(t, tile, prob, **fields):
    return dict(prob=prob, mjai=dict(type=t, pai=tile, **fields))


def game():
    evs = [dict(type="start_kyoku", tehais=[["1m"]*13, ["2m"]*13, ["3m"]*13, ["4m"]*13]),
           dict(type="tsumo", actor=2, pai="8s"), dict(type="tsumo", actor=1, pai="5m"),
           dict(type="dahai", actor=1, pai="5m")]
    return dict(game_mode="4p-red-half", ruleset="mjsoul", rounds=[dict(idx=1, events=evs)])


class TestMiai(unittest.TestCase):
    def setUp(self):
        self.top = [opt("reach_dahai", "5m", .45), opt("dahai", "5m", .36, tsumogiri=True),
                    opt("dahai", "5m", .19, tsumogiri=False)]
        self.d = dict(actual_idx=104, actual_label="立直", best_idx=4, best_label="五万", q_loss=1.2)
        self.choices = [[4, dict(type="dahai",pai="5m"), 2, "五万"],
                        [104, dict(type="reach",pai="5m"), .8, "立直"]]

    def test_encoded_declaration_is_concrete(self):
        self.assertEqual(m.action(dict(type="reach_dahai",pai="5mr")),("reach","5mr"))
        self.assertNotEqual(m.action(dict(type="reach",pai="5m")),m.action(dict(type="dahai",pai="5m")))

    def test_meld_red_tile_choice_survives(self):
        a=dict(type="pon",pai="5s",consumed=["5s","5sr"])
        self.assertNotEqual(m.action(a),m.action(dict(a,consumed=["5s","5s"])))

    def test_hidden_information_kept_out(self):
        g=game()
        v=list(m.events_for(g,1))
        self.assertEqual(v[1]["tehais"],[["?"]*13,["2m"]*13,["?"]*13,["?"]*13])
        self.assertEqual(v[2]["pai"],"?")
        self.assertEqual(v[3]["pai"],"5m")
        self.assertEqual(g["rounds"][0]["events"][1]["pai"],"8s")
        with self.assertRaises(ValueError):
            list(m.events_for(dict(g,game_mode="4p-red-east"),1))

    def test_mikiri_flags_and_frame_count(self):
        response=SimpleNamespace(stdout="\n".join(json.dumps(dict(top_k=self.top if k==3 else [])) for k in range(6)),returncode=0)
        with patch.object(m.subprocess,"run",return_value=response) as run:
            self.assertEqual(m.infer(game(),1),{3:self.top})
            args=run.call_args.args[0]
            self.assertEqual(args[args.index("--bot")+1],"C")
            self.assertNotIn("8s",run.call_args.kwargs["input"])
            response.stdout=""
            with self.assertRaises(ValueError):
                m.infer(game(),1)

    def test_corrupted_cache_is_not_reused(self):
        with TemporaryDirectory() as d, patch.object(m.paipu_store,"REPLAYS_DIR",Path(d)):
            m.save("ok",dict(hands=[{}],turns=[{}]))
            self.assertEqual(m.read("ok")["turns"],[{}])
            m.location("ok").replace(m.location("wrong"))
            self.assertIsNone(m.read("wrong"))
            m.location("ok").write_bytes(b"oops")
            self.assertIsNone(m.read("ok"))

    def test_trumped_response_across_declaration_deposit(self):
        g=game()
        g["rounds"][0]["events"] = g["rounds"][0]["events"][:1]+[
            dict(type="dahai",actor=0,pai="3s"),dict(type="reach_accepted",actor=0),dict(type="pon",actor=2)]
        doc=m.from_ledger(g,dict(pov_seat=1,decisions=[],rounds=[]))
        self.assertEqual(doc["turns"],[])

    def test_refresh_resumes_and_skips_completed(self):
        with TemporaryDirectory() as d, patch.object(m.paipu_store,"REPLAYS_DIR",Path(d)), \
             patch.object(m,"check_engine"), patch.object(api,"window",return_value=([{"start_time":1700000000}],{})), \
             patch.object(api,"pending",return_value=({},b"a","1")), patch.object(m,"analyze") as infer:
            w=api.Worker()
            with patch.object(api.threading.Thread,"start"):
                w.start()
                w.stop()
                w._run()
                infer.assert_not_called()
                w.start()
                w._run()
                infer.assert_called_once()
                m.save("1",dict(hands=[{}], turns=[{}]))
                w.start()
                w._run()
                infer.assert_called_once()
                self.assertEqual(w.status()["reused"],1)

    def test_window_never_backfills_missing_with_older_match(self):
        recs=[dict(uuid=str(i).zfill(12)) for i in range(203)]
        with patch.object(api.sync,"catalog",return_value=(recs,0)),patch.object(api.sync,"find_matches",return_value={}):
            self.assertEqual(api.window()[0],recs[:200])
            self.assertEqual(api.window(recs[-1]["uuid"])[0],recs[-1:])
