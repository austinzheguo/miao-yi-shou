"""The same concrete-action scoring for live play and archived replays."""
from dataclasses import dataclass
import math

from mahjong_engine import Q_BAD_MIN, SCORE_SCALE, is_near_best, mjai_to_deaka

SCORE_VERSION = "miai-c-2612-policy-1"
REPORT_FIELDS = ("decisions", "match_rate", "good_rate", "mistake_rate", "mean_loss")


def _same_variant(candidate, move):
    """Preserve red tiles in chi/pon and distinguish different possible kans."""
    if candidate["type"] != move.get("type"):
        return False
    if candidate["type"] in ("chi", "pon"):
        return sorted(candidate["consumed"]) == sorted(move.get("consumed", []))

    def tile(m):
        return mjai_to_deaka(m.get("pai") or (m.get("consumed") or [""])[0])

    return tile(candidate) == tile(move)


def grade_decision(res, actual_idx, turn, kind, move=None):
    """A missing/ambiguous choice or a forced action is not a decision."""
    candidates = res["candidates"]
    if len(candidates) < 2:
        return None
    matches = [c for c in candidates if c["idx"] == actual_idx]
    if move is not None and 38 <= actual_idx <= 42:
        matches = [c for c in matches if _same_variant(c["mjai"], move)]
    if len(matches) != 1:
        return None
    actual, best = matches[0], candidates[0]
    gap = (actual["training_loss"] if "training_loss" in actual else
           max(0.0, best["value"] - actual["value"]) * SCORE_SCALE)
    return {
        "turn": turn, "kind": kind,
        "actual_idx": actual["idx"], "best_idx": best["idx"],
        "actual_label": actual["label"], "best_label": best["label"],
        "q_loss": gap, "is_match": gap == 0.0,
        "is_best": is_near_best(gap), "is_bad": gap >= Q_BAD_MIN,
    }


def verified_decisions(rows):
    """Preserve pending rows in the timeline, never in scores or exercises."""
    return [d for d in rows if not d.get("pending_teacher")]


def decision_counts(rows):
    verified = verified_decisions(rows)
    return dict(turns=len(verified), pending_count=len(rows) - len(verified),
                bad=sum(bool(d["is_bad"]) for d in verified))


@dataclass
class DecisionStats:
    decisions: int = 0
    matched: int = 0
    good: int = 0
    bad: int = 0
    loss_sum: float = 0.0

    def add(self, decision):
        if decision.get("pending_teacher"):
            return
        gap = decision["q_loss"]
        self.decisions += 1
        self.matched += decision["is_match"]
        self.good += decision["is_best"]
        self.bad += decision["is_bad"]
        self.loss_sum += gap / SCORE_SCALE

    @property
    def score(self):
        # Dojo metric, monotone in mean raw loss. Mean loss at the
        # mistake boundary earns 50. Round only the final number as in JS.
        if not self.decisions:
            return None
        mean_gap = self.loss_sum / self.decisions * SCORE_SCALE
        return math.floor(1000.0 / (1.0 + mean_gap / Q_BAD_MIN) + 0.5) / 10

    def report(self):
        def percent(count):
            return round(100.0 * count / self.decisions, 1) if self.decisions else None

        return {
            "decisions": self.decisions,
            "match_rate": percent(self.matched),
            "good_rate": percent(self.good),
            "mistake_rate": percent(self.bad),
            "mean_loss": self.loss_sum / self.decisions if self.decisions else None,
        }
