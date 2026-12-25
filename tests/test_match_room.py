"""Regression checks for local table playback and authoritative sound triggers."""
import json
import unittest
from unittest.mock import patch
from pathlib import Path
import wave

import match_room as room


class TableTests(unittest.TestCase):
    def test_confirmed_actions_only(self):
        events = [{"type": typ, "actor": 0, "target": 2, "pai":"5mr"}
                  for typ in ("tsumo","none","reach","dahai","reach_accepted","chi",
                              "pon","ankan","kakan","daiminkan","dora","hora")]
        events.append(dict(type="hora",actor=2,target=2))
        cues = room.cues(events, 2)
        self.assertEqual([x["name"] for x in cues],
                         "reach tile chi pon kan kan kan ron tsumo".split())
        self.assertEqual(cues[1], dict(name="tile",seat=2,tile="5mr"))
        self.assertEqual(cues[-1]["seat"],0)

    def test_audio_deployment(self):
        root = Path(__file__).resolve().parents[1]/"static/audio/table"
        raw = set()
        for name in ("tile0 tile1 tile2 chi pon kan reach win voice-chi voice-pon voice-kan "
                     "voice-reach voice-ron voice-tsumo").split():
            with wave.open(str(root/f"{name}.wav")) as w:
                self.assertEqual(w.getsampwidth(),2)
                self.assertLess(w.getnframes(), w.getframerate())
                raw.add(w.readframes(w.getnframes()))
        self.assertEqual(len(raw), 14)

    def setUp(self):
        self.entry = dict(category="majsoul", source="dojo", ms_uuid="local", pov_seat=3,
                          seats=[dict(seat=3, bads=[dict(round_idx=1,ev_idx=2,turn=1,actual="切 五万 (5m)")],
                                      improvements=[dict(round_idx=1,ev_idx=3,turn=1,actual="跳过")])])
        events = [dict(type="start_kyoku",tehais=[["1s"]*13 for _ in range(4)]),
                  dict(type="tsumo",actor=3,pai="5m"),dict(type="dahai",actor=3,pai="5m"),
                  dict(type="ryukyoku")]
        self.game = dict(uuid="local",format="dojo_mjai",rounds=[
            dict(idx=1,label="东1局",events=events),
            dict(idx=2,label="东1局·1本",scores_start=[24000,25000,25000,25000],liqibang=1,events=events)],
            final_scores=[24000,25000,25000,26000])
        read = patch.object(room.paipu_store, "load_entry_bytes",
                            side_effect=lambda key:(self.entry,json.dumps(self.game).encode()))
        read.start()
        self.addCleanup(read.stop)

    def test_jump_before_decision_and_carry(self):
        data = room.playback("test",1)
        self.assertEqual([m["frame"] for m in data["markers"]],[1,2])
        self.assertEqual(data["markers"][0]["actual"], "切 五万")
        self.assertEqual(data["frames"][1]["board"]["human_hand"][-1],"5m")
        self.assertEqual(data["frames"][2]["cue"][0]["seat"],0)
        end = data["frames"][-1]["board"]
        self.assertEqual(end["scores"],[25000,24000,25000,25000])
        self.assertEqual(end["kyotaku"],1)
        last = room.playback("test",2)
        self.assertFalse(last["markers"])
        self.assertEqual(last["frames"][-1]["board"]["scores"][0],26000)

    def test_fail_closed_on_wrong_source_or_missing_hand(self):
        for hand in (0,-1,3):
            with self.assertRaises(ValueError):room.playback("test",hand)
        self.entry["source"]="majsoul"
        with self.assertRaises(ValueError):room.playback("test",1)
        self.entry.update(source="dojo",ms_uuid="another")
        with self.assertRaises(ValueError):room.playback("test",1)

    def test_archive_retries_only_for_an_unsaved_result(self):
        import server
        from unittest.mock import Mock
        sess = server.GameSession(seed=121)
        sess.env = Mock()
        sess.env.done.return_value = True
        sess.export_full_game_mjai = Mock(return_value=dict(rounds=[{}]))
        token = sess.state_token
        with patch.object(server,"_session",sess), patch.object(
                server,"_review_and_archive_paipu",
                side_effect=[({"seats":[]},None),({"archived_id":"saved"},None)]) as save:
            self.assertNotIn("archived_id",server.api_review_current_play(token))
            self.assertNotIn("archived_id",server.api_review_current_play(token))
            self.assertEqual(save.call_count,1)
            for _ in range(2):
                self.assertEqual(server.api_review_current_play(token,retry_archive=True)["archived_id"],"saved")
            self.assertEqual(save.call_count,2)
