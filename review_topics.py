"""Classify graded choices from the legal options and the public table at that instant."""
from __future__ import annotations

from board_utils import seats_by_rank

TOPICS = ("win", "riichi", "call", "kan", "special", "pressure", "discard")


def decision_topic(candidates, pressure):
    """One opportunity per choice, whether taken or declined.

    Miai C represents riichi discards as 100 + tile and folds the three
    types of kan into slot 42. A pass belongs to a response window.
    """
    slots = {choice["idx"] for choice in candidates}
    if 43 in slots:
        return "win"
    if 37 in slots or any(100 <= action <= 136 for action in slots):
        return "riichi"
    if slots.intersection((38, 39, 40, 41, 45)):
        return "call"
    if 42 in slots:
        if any((c.get("mjai") or {}).get("type") == "daiminkan" for c in candidates):
            return "call"
        return "kan"
    if 44 in slots:
        return "special"
    return "pressure" if pressure else "discard"


class PublicTable:
    """No wall, hidden hands, results, or subsequent decisions are consulted."""

    def __init__(self, seat, game_mode):
        self.seat = seat
        self.last_round = 3 if game_mode == "4p-red-east" else 7
        self.scores = []
        self.melds = [0] * 4
        self.late = False
        self.pressure = False
        self.avoid_four = False

    def observe(self, event):
        kind = event["type"]
        if kind == "start_kyoku":
            wind = "ESWN".index(event["bakaze"])
            self.late = wind * 4 + event["kyoku"] - 1 >= self.last_round
            self.scores = list(event["scores"])
            self.melds = [0] * 4
            self.pressure = False
        elif kind == "reach_accepted":
            actor = event["actor"]
            # A response to the declaration tile still uses pre-deposit points.
            self.scores[actor] -= 1000
            if actor != self.seat:
                self.pressure = True
        elif kind in ("chi", "pon", "daiminkan"):
            # An added kan upgrades an existing pon. A closed kan is not open.
            actor = event["actor"]
            self.melds[actor] += 1
            if actor != self.seat and self.melds[actor] >= 2:
                self.pressure = True
            return
        else:
            return

        order = seats_by_rank(self.scores)
        third, fourth = order[2:]
        self.avoid_four = (self.late and self.seat in (third, fourth)
                           and self.scores[third] - self.scores[fourth] <= 8000)
