"""Regression tests for Miai C projection and post-kan decision timing."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import os

import miai_review
from miai_projection import ProjectionPool
from review_paipu import reaction_marker


def rinshan(kind="kakan"):
    return [dict(type=kind, actor=3),dict(type="tsumo", actor=3, pai="6m"),
            dict(type="dahai", actor=3, pai="4s"),dict(type="dora", dora_marker="4p")]


class MarkerTiming(TestCase):
    def test_projector_receives_reveal_before_opponent_response(self):
        for kind in ("kakan","daiminkan"):
            log = rinshan(kind)
            original = deepcopy(log)
            game = dict(game_mode="4p-red-half",ruleset="mjsoul",rounds=[dict(events=log)])
            self.assertIs(reaction_marker(log,3),log[3])
            public = list(miai_review.events_for(game,0))[1:-1]
            self.assertEqual([e["type"] for e in public],[kind,"tsumo","dora","dahai"])
            self.assertEqual(public[1]["pai"],"?")
            self.assertEqual(public[2],log[3])
            self.assertEqual(log,original)

    def test_ambiguous_indicators_are_not_folded(self):
        for change in (lambda e:e[0].update(type="ankan"),
                       lambda e:e[1].update(actor=2),
                       lambda e:e[2].update(actor=1),
                       lambda e:e[3].update(dora_marker="?"),
                       lambda e:e.append(dict(e[3])),
                       lambda e:e[1].update(type="reach_accepted")):
            log = rinshan()
            change(log)
            self.assertIsNone(reaction_marker(log,3))

    def test_archive_requires_corroboration_from_inference(self):
        # An old row with no timing proof stays unverified even if the raw
        # replay happens to have a recognizable open-kan pattern.
        state = SimpleNamespace(events=rinshan(),advance=lambda n:None,
                                enrich=lambda opt:None,accepted=[])
        d = dict(round_idx=1,ev_idx=3,scores=[25000]*4,turn=5,topic="call",
                 avoid_four=False,melds=[0]*4,shanten=2,actual_pos=0,
                 options=[dict(label="跳过")],is_bad=False)
        ledger = dict(pov_seat=0,rounds=[],decisions=[d])
        with patch.object(miai_review,"Public",return_value=state):
            def turn():
                game=dict(rounds=[dict(idx=1,events=state.events)])
                return miai_review.from_ledger(game,ledger)["turns"][0]
            self.assertTrue(turn()["delayed"])
            d["reaction_dora"]="5s"
            self.assertTrue(turn()["delayed"])
            d["reaction_dora"]="4p"
            self.assertFalse(turn()["delayed"])
            self.assertEqual(turn()["reaction_dora"],"4p")
            d["pending_teacher"]=True
            self.assertTrue(turn()["delayed"])


class RolloutTransfers(TestCase):
    def test_masked_suffixes_reuse_only_acknowledged_history(self):
        from miai_worker import _tails, _resume_tails
        events=[object(), object(), object()]
        view=SimpleNamespace()
        batch=[("a", 1, events)]
        self.assertIsNone(_tails([view],batch))
        view._rollout_ack=("a",2,events[1])
        packet=_tails([view],batch)
        self.assertEqual(packet,[("a",1,2,[events[2]])])
        cache={"a":SimpleNamespace(lane=0,seat=1,cursor=2,opening=events[0],east=False)}
        rows=_resume_tails(packet,cache,False)
        self.assertIs(rows[0][2][0],events[0])
        self.assertEqual(rows[0][2][2:],events[2:])
        for missing in (("x",1,2,[]), ("a",1,1,[]), ("a",0,2,[])):
            self.assertIsNone(_resume_tails(packet+[missing],cache,False))
        self.assertEqual(cache["a"].cursor,2)
        self.assertIsNone(_resume_tails(packet,cache,True))
        self.assertIsNone(_tails([view],[("b",1,events)]))
        self.assertIsNone(_tails([view],[("a",1,events[:1])]))
        events[1]=object()
        self.assertIsNone(_tails([view],batch))


class ProjectionOrder(TestCase):
    def test_append_only_and_lane_order(self):
        pool=ProjectionPool(None,size=2)
        streams=[pool.stream(i,False,"open") for i in range(3)]
        def project(jobs):
            return {lane:[([token],[(seat,{"type":"none"})]) for token,seat,*_ in items]
                    for lane,items in reversed(list(enumerate(jobs)))}
        rows=[(str(i),i,["open"]) for i in range(3)]
        with patch.object(pool,"_dispatch",side_effect=project) as calls:
            pool.prepare(streams,rows)
            self.assertEqual([s.frames[0].cells for s in streams],["0","1","2"])
            for s in streams:
                s.frames.clear()
            rows[1][-1].append("draw")
            pool.prepare(streams,rows)
            self.assertEqual([s.cursor for s in streams],[1,2,1])
            self.assertEqual(calls.call_args.args[0],[[],[("1",1,False,1,["draw"])]])
            pool.retire("1",streams[1])
            self.assertEqual(pool.retired,[[],["1"]])

    def test_exact_cuda_logits_and_branch_history(self):
        if os.getenv("MIAI_GPU_TESTS")!="1":
            self.skipTest("Set MIAI_GPU_TESTS=1 with the local model and CUDA installed")
        import miai_policy
        import numpy as np
        import torch
        actor=miai_policy._gpu()
        rng=np.random.default_rng(581)
        def stream():
            return SimpleNamespace(position=0,cache=None)
        a,b=[stream(),stream()],[stream(),stream()]
        for lengths in [(4,12),(7,1),(1,1),(16,16),(39,22),(8,16),(64,32),(8,8),(1,2)]:
            for x,y,n in zip(a,b,lengths):
                x.frames=y.frames=[SimpleNamespace(cells=rng.integers(-1,1451,(39,72),dtype=np.int16))
                                   for _ in range(n)]
            self.assertTrue(np.array_equal(actor.advance(a),actor.rollout(b)))
            for x,y in zip(a,b):
                self.assertEqual(x.position,y.position)
                self.assertTrue(torch.equal(x.cache,y.cache))
        self.assertTrue(actor._graphs)
        self.assertFalse(actor._graphs_off)
