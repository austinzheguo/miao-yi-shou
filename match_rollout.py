"""Paired terminal rollouts, separate from current-hand estimates.

Only paired, finished matches count. Never use the RNG inside a cloned
historical environment for the next deal. Branches share the nth fresh
deal seed, even if they reached it with a different dealer or honba.
"""
import random
from collections import Counter

from board_utils import seats_by_rank
from dojo_rules import make_env
from mahjong_engine import PlayerView, match_idx_to_legal


def _start_next(game, seed, ruleset):
    previous = game["env"]
    env = make_env(previous.game_mode, seed, ruleset)
    obs = env.reset(oya=int(previous.oya), round_wind=int(previous.round_wind),
                    honba=int(previous.honba), kyotaku=int(previous.riichi_sticks),
                    scores=list(previous.scores()))
    game.update(env=env, obs_map=obs, states=[PlayerView(i, quick_eval=True) for i in range(4)])


def _play_next(games, model, ruleset, cancelled):
    """Play one further hand for each remaining branch with the same rollout policy."""
    active = []
    for game, seed in games:
        _start_next(game, seed, ruleset)
        env = game["env"]
        game["key"] = (int(env.round_wind), int(env.kyoku_idx), int(env.honba))
        active.append(game)
    for _ in range(256):
        if not active:
            return True
        if cancelled and cancelled():
            return False
        batch, refs = [], []
        for game in active:
            game["acts"] = {}
            for seat, obs in game["obs_map"].items():
                state = game["states"][seat]
                state.update_events(list(obs.new_events()))
                legal = obs.legal_actions()
                if len(legal) == 1:
                    game["acts"][seat] = legal[0]
                elif legal:
                    batch.append((state, seat, "konten", legal))
                    refs.append((game, obs))
        if batch:
            for (game, obs), (state, seat, _, legal), (idx, kan) in zip(
                    refs, batch, model.evaluate_batch_indices(batch), strict=True):
                game["acts"][seat] = match_idx_to_legal(legal, idx, kan, obs, state, seat)
        pending = []
        for game in active:
            env = game["env"]
            if not game["acts"]:
                game["invalid"] = True
                continue
            game["obs_map"] = env.step(game["acts"])
            if not env.done() and not env.needs_initialize_next_round and (
                    int(env.round_wind), int(env.kyoku_idx), int(env.honba)) == game["key"]:
                pending.append(game)
            else:
                # No further decisions in this hand. Release per-seat history
                # while the remaining matches in this batch continue playing.
                game.pop("states", None)
        active = pending
    for game in active:
        game["invalid"] = True
    return True


class MatchStats:
    """Aggregates allow changes of practice rank without re-running a match.

    Each rank-pair cell carries the first two moments of the rounded point
    adjustment difference, enough to compute a paired standard error for
    any rank table. No private hands or per-world draws leave this module.
    """
    def __init__(self, options, pov, perspective, ruleset):
        self.ids = [o["action_idx"] for o in options]
        if len(set(self.ids)) != 2 or len(self.ids) != 2:
            raise ValueError("终局推演需要两个不同候选")
        self.pov, self.perspective, self.ruleset = pov, perspective, ruleset
        self.attempted = self.finished = 0
        self.counts = [[0] * 4 for _ in self.ids]
        self.sticks = [0, 0]
        self.scores = [0, 0]
        self.continued = [0, 0]
        self.joint = Counter()
        self.adjustment = Counter()
        self.squared = Counter()

    def advance(self, worlds, model, rng, cancelled=None):
        self.attempted += len(worlds)
        valid = [w for w in worlds if [g["opt_idx"] for g in w] == self.ids
                 and all(g["done"] for g in w)]
        schedules = [(w, random.Random(rng.getrandbits(64))) for w in valid]
        for w in valid:
            for g in w:
                g["continued"] = not g["env"].done()
        # A bounded pathological repeat is excluded for both alternatives.
        for _ in range(24):
            active = []
            for w, source in schedules:
                if any(g.get("invalid") for g in w):
                    continue
                seed = source.randrange(1 << 31)
                active.extend((g, seed) for g in w if not g["env"].done())
            if not active:
                break
            if not _play_next(active, model, self.ruleset, cancelled):
                return False
        for w in valid:
            if all(not g.get("invalid") and g["env"].done() for g in w):
                self._record(w)
        return True

    def _record(self, world):
        outcomes = []
        for game in world:
            scores = list(game["env"].scores())
            rank = seats_by_rank(scores).index(self.pov)
            score = int(scores[self.pov])
            # ceil((score - 25000) / 1000), including negative scores.
            outcomes.append((rank, score, (score - 25000 + 999) // 1000))
        self.finished += 1
        for i, (rank, score, adjustment) in enumerate(outcomes):
            self.counts[i][rank] += 1
            self.scores[i] += score
            self.sticks[i] += adjustment
            self.continued[i] += int(world[i]["continued"])
        key = (outcomes[0][0], outcomes[1][0])
        diff = outcomes[0][2] - outcomes[1][2]
        self.joint[key] += 1
        self.adjustment[key] += diff
        self.squared[key] += diff * diff

    def report(self):
        result = {}
        for i, key in enumerate(self.ids):
            pairs = []
            for (a, b), n in self.joint.items():
                diff = self.adjustment[a, b]
                pairs.append([a, b, n, diff, self.squared[a, b]] if not i else
                             [b, a, n, -diff, self.squared[a, b]])
            result[key] = {
                "horizon": "match", "perspective": self.perspective, "ruleset": self.ruleset,
                "action_idx": key, "other_idx": self.ids[1-i],
                "n_attempted": self.attempted, "n_rollouts": self.finished,
                "continued": self.continued[i], "counts": self.counts[i].copy(),
                "score_total": self.scores[i], "adjustment_total": self.sticks[i],
                "pairs": pairs,
            }
        return result
