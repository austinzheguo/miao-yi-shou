"""Generate a legal four-player position using only the acting player's history."""

from collections import Counter

import riichienv

from dojo_rules import make_env
from majsoul_bridge import (
    _find_action_idx_for_ev,
    _find_pass_idx,
    _is_reaction_phase,
    _synthesize_wall_from_events,
)
from mahjong_engine import tile136_to_mjai


_TILE_NAMES = tuple(map(tile136_to_mjai, range(136)))
_FACE_ID = {face: i // 4 for i, face in enumerate(_TILE_NAMES)}
_OPEN_CALLS = {"chi", "pon", "daiminkan"}
_ACTIONS = _OPEN_CALLS | {"ankan", "kakan", "dahai", "reach"}


def _take_from_hand(event):
    kind = event["type"]
    if kind in ("dahai", "kakan"):
        # For kakan, consumed refers to the three tiles of the previous pon.
        return [event["pai"]]
    if kind in _OPEN_CALLS or kind == "ankan":
        return event["consumed"]
    return []


def _waits(hand):
    if len(hand) == 13:
        return riichienv.HandEvaluator(hand).get_waits()
    # A closed kan shortens the hand. HandEvaluator would need a full
    # meld object, but the shanten calculator infers fixed sets by length.
    owned = set(hand)
    waits = []
    for face in range(34):
        for tile in range(face * 4, face * 4 + 4):
            if tile not in owned:
                if riichienv.calculate_shanten(hand + [tile]) == -1:
                    waits.append(face)
                break
    return waits


def _declaration_weight(hand, waits, visible):
    """Soft preference for waits with plenty of outs at declaration time.

    The declarer knows their own hand and the public discards/melds/dora.
    Do not condition their choice on the POV's concealed hand, another
    proposal, or a tile which only appears *after* they declare. Eight outs
    are a fresh two-sided wait. A floor keeps even exhausted waits possible.
    """
    held = Counter(t // 4 for t in hand)
    outs = sum(max(0, 4 - visible[t] - held[t]) for t in waits)
    # A bounded heuristic prior, not a calibrated declaration probability.
    # The square favours wider waits, but the lower bound preserves variety.
    breadth = min(1.0, len(waits) / 2)
    return max(0.05, min(1.0, (outs / 8) ** 2) * breadth)


def _sample_hand(pool, size, exchanges, riichi, safe, rng, *, seen, silent_weight):
    """Approximate hand development with a public budget of tile exchanges.

    A uniformly random 13-tile hand late in a round would almost never be
    tenpai. Each opportunity proposes a shanten-minimizing replacement.
    The trial tiles are proposals, not the simulated wall.
    Riichi is hard evidence of tenpai, so continue searching for that shape.
    """
    attempts = 3 if silent_weight < 1.0 else 1
    fallback = None
    for _ in range(16 if riichi else attempts):
        order = rng.sample(pool, len(pool))
        hand = order[:size]
        limit = 48 if riichi else exchanges
        for tile in order[size:size + limit]:
            if riichienv.calculate_shanten(hand) == 0:
                break
            trial = hand + [tile]
            rng.shuffle(trial)
            hand = min((trial[:i] + trial[i + 1:] for i in range(size + 1)),
                       key=riichienv.calculate_shanten)
        ready = riichienv.calculate_shanten(hand) == 0
        if not riichi:
            if not ready or silent_weight >= 1.0 or rng.random() < silent_weight:
                return hand
            # A closed player who could declare but hasn't done so may be
            # damaten. Downweight, never exclude, those hands.
            fallback = hand
            continue
        if not ready:
            continue
        # Avoid furiten and waits that would normally have ended the round
        # after the declaration. This is a prior, not a rule banning furiten.
        waits = _waits(hand)
        if not waits or not safe.isdisjoint(waits):
            continue
        # Keep the last legal proposal if the bounded rejection sampler
        # runs out of attempts, without ever falling back to recorded tiles.
        fallback = hand
        if rng.random() < _declaration_weight(hand, waits, seen):
            return hand
    return fallback


class PublicRolloutSampler:
    """A reusable, redacted snapshot. Never stores or reads opponents' tiles.

    Replaying the sampled history through the rules engine rebuilds simultaneous
    claim windows, furiten and riichi flags. Editing hands on a live snapshot
    would retain hidden state (notably another player's cached pon or ron).
    """

    def __init__(self, game_mode, events, pov, ruleset="tenhou"):
        if not events or events[0].get("type") != "start_kyoku":
            raise ValueError("公开推演需要完整的一局记录。")
        self.game_mode = game_mode
        self.ruleset = ruleset
        self.pov = pov
        self.others = [s for s in range(4) if s != pov]
        self.sizes = [13] * 4
        draws = [0] * 4
        hand_discards = [0] * 4
        calls = [0] * 4
        defensive_cuts = [0] * 4
        remaining = [None] * 4
        opened = set()
        self.riichi = set()
        self.safe = [set() for _ in range(4)]
        self.declaration_seen = {}
        start = events[0]
        opening = {k: start[k] for k in ("type", "bakaze", "oya", "kyoku", "honba",
                                          "kyotaku", "scores", "dora_marker")}
        opening["tehais"] = [list(start["tehais"][pov]) if s == pov else [] for s in range(4)]
        self.events = [opening]
        # Own discards and own meld contributions are already accounted for
        # by the initial hand and own draws. Count a called discard only once.
        known = Counter(opening["tehais"][pov])
        known[start["dora_marker"]] += 1
        visible = [0] * 34
        visible[_FACE_ID[start["dora_marker"]]] += 1
        pending = None
        for ev in events[1:]:
            actor = ev.get("actor")
            kind = ev["type"]
            if pending is not None and kind in ("tsumo", "chi", "pon", "daiminkan", "dahai", "reach_accepted"):
                # A dora marker by itself does not close a ron window.
                for player in self.riichi:
                    self.safe[player].add(pending)
                pending = None
            if kind == "tsumo":
                draws[actor] += 1
                self.sizes[actor] += 1
                if actor == pov:
                    known[ev["pai"]] += 1
                else:
                    ev = {"type": "tsumo", "actor": actor, "pai": "?"}
            elif kind == "dora":
                known[ev["dora_marker"]] += 1
                visible[_FACE_ID[ev["dora_marker"]]] += 1
            elif kind == "reach":
                self.riichi.add(actor)
            elif kind in _ACTIONS:
                if kind in _OPEN_CALLS:
                    opened.add(actor)
                    calls[actor] += 1
                    defensive_cuts[actor] = 0
                if kind == "dahai" and not ev["tsumogiri"]:
                    hand_discards[actor] += 1
                removed = _take_from_hand(ev)
                for tile in removed:
                    visible[_FACE_ID[tile]] += 1
                self.sizes[actor] -= len(removed)
                if actor != pov:
                    known.update(removed)
                if kind == "dahai":
                    pending = _FACE_ID[ev["pai"]]
                    if self.riichi and actor not in self.riichi and not ev["tsumogiri"]:
                        # Consecutive hand discards safe against every declared
                        # opponent suggest folding. A push or fresh call resets
                        # this weak signal. The pending tile isn't safe yet.
                        if all(pending in self.safe[s] for s in self.riichi):
                            defensive_cuts[actor] += 1
                        else:
                            defensive_cuts[actor] = 0
                    self.safe[actor].add(pending)
                    remaining[actor] = 70 - sum(draws)
                    if actor in self.riichi and actor not in self.declaration_seen:
                        self.declaration_seen[actor] = visible.copy()
            elif kind != "reach_accepted":
                raise ValueError("公开推演遇到不支持的局面事件。")
            self.events.append(ev)
        # A closed hand cannot improve on a tsumogiri. Open hands progress
        # through calls too, so retain the turn-based approximation for them.
        # Riichi overrides both estimates with a hard tenpai constraint.
        self.exchanges = [draws[s] if s in opened else hand_discards[s] for s in range(4)]
        # Opening is more common with hands already close to completion.
        # Budget two extra proposals per called set, even for an open kan.
        # These are search attempts, not extra draws from the simulated wall.
        self.progress = [self.exchanges[s] + 2 * calls[s] for s in range(4)]
        self.silent_weight = [1.0] * 4
        for s in self.others:
            left = remaining[s]
            if s not in self.riichi and defensive_cuts[s]:
                # Reduce effective progress, without forcing a fold or a
                # particular shanten. Cap at a four-fold reduction.
                self.progress[s] //= 2 ** min(2, defensive_cuts[s])
                # Don't penalize a silent hand twice when under pressure.
                continue
            if s in self.riichi or s in opened or left is None or int(start["scores"][s]) < 1000:
                continue
            # With little time left there is less reason to declare. Ease
            # the penalty over the final six turns. Fewer than four tiles
            # left means a declaration wasn't possible on this discard.
            self.silent_weight[s] = 1 / (1 + min(3, max(0, (left - 3) / 8)))
        self.pool = []
        for tid, face in enumerate(_TILE_NAMES):
            if known[face]:
                known[face] -= 1
            else:
                self.pool.append(tid)
        if any(known.values()) or any(self.sizes[p] not in (1, 4, 7, 10, 13) for p in self.others):
            raise ValueError("公开信息中的牌数不一致，无法推演。")

    def _history(self, rng):
        order = list(self.others)
        rng.shuffle(order)
        order.sort(key=lambda s: s not in self.riichi)
        hidden = {}
        pool = self.pool
        for s in order:
            sample = _sample_hand(pool, self.sizes[s], self.progress[s], s in self.riichi,
                                  self.safe[s], rng, seen=self.declaration_seen.get(s),
                                  silent_weight=self.silent_weight[s])
            if sample is None:
                return None
            taken = set(sample)
            hidden[s] = [_TILE_NAMES[t] for t in sample]
            pool = [t for t in pool if t not in taken]

        # Reverse the public actions to fill private draws and starting hands.
        # A tsumogiri fixes its preceding draw. A hand discard must survive
        # reversing that draw, even if two copies have identical faces.
        events = list(self.events)
        draw_from_end = {}
        for i in range(len(events) - 1, 0, -1):
            ev = events[i]
            seat = ev.get("actor")
            if seat not in hidden:
                continue
            hand = hidden[seat]
            kind = ev["type"]
            if kind == "tsumo":
                use_last = draw_from_end.pop(seat)
                tile = hand.pop(-1 if use_last else rng.randrange(len(hand) - 1))
                events[i] = dict(ev, pai=tile)
            elif kind == "dahai":
                hand.append(ev["pai"])
                draw_from_end[seat] = ev["tsumogiri"]
            elif kind in ("ankan", "kakan"):
                hand.extend(_take_from_hand(ev))
                draw_from_end[seat] = True
            elif kind in _OPEN_CALLS:
                hand.extend(_take_from_hand(ev))
                draw_from_end.pop(seat, None)
        events[0] = dict(events[0], tehais=[hidden[s] if s in hidden else events[0]["tehais"][s]
                                           for s in range(4)])
        return events

    def _replay(self, events, rng):
        start = events[0]
        seed = rng.randrange(1 << 31)
        # The synthesizer fills every unobserved slot, including dead wall and
        # ura indicators, from the remaining tile pool using this fresh seed.
        wall = _synthesize_wall_from_events({"events": events, "oya": start["oya"], "idx": seed})
        env = make_env(self.game_mode, seed=seed, ruleset=self.ruleset)
        obs = env.reset(oya=start["oya"], round_wind="ESWN".index(start["bakaze"]),
                        scores=start["scores"], honba=start["honba"],
                        kyotaku=start["kyotaku"], wall=wall)
        for event in events[1:]:
            kind = event["type"]
            if kind == "tsumo" and _is_reaction_phase(obs):
                obs = env.step({s: _find_pass_idx(o)[1] for s, o in obs.items()})
            elif kind in _ACTIONS:
                seat = event["actor"]
                result = _find_action_idx_for_ev(obs[seat], event) if seat in obs else None
                if not result:
                    return None
                actions = {seat: result[1]}
                for s, o in obs.items():
                    if s != seat:
                        passed = _find_pass_idx(o)
                        if not passed:
                            return None
                        actions[s] = passed[1]
                obs = env.step(actions)
        # Reject samples which changed a public event or did not reach this
        # exact decision (e.g. a kan after riichi that changes the waits).
        history = env.mjai_log[1:]
        if self.pov not in obs or len(history) != len(events):
            return None
        if history[1:] != events[1:]:
            return None
        return env, history

    def sample(self, rng):
        for _ in range(5):
            events = self._history(rng)
            if events is not None:
                world = self._replay(events, rng)
                if world is not None:
                    return world
        # No fallback to the recorded hands, even in rare constrained positions.
        return None


def original_hand_world(env, events, rng):
    """Explicit hindsight comparison. Keep all hands and active claims intact."""
    world = env.clone()
    wall = list(world.wall)
    shown = set(world.dora_indicators)
    slots = [i for i, tid in enumerate(wall) if tid not in shown]
    unseen = [wall[i] for i in slots]
    rng.shuffle(unseen)
    for slot, tile in zip(slots, unseen, strict=True):
        wall[slot] = tile
    world.wall = wall
    return world, events
