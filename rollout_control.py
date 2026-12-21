"""Paired simulation checkpoints. No policy weights are changed here."""
from __future__ import annotations

from collections import Counter
from math import sqrt
from statistics import stdev
from time import monotonic


# Every product entry point shares this target, including stale browser requests.
ROLLOUTS = 200


class Deadline(Exception):
    pass


def evidence(stats, terminal):
    """Conservative display heuristic, not a sequential significance test.

    Compare every alternative against the *same* first policy action. Hand
    income differences share a wall. For matches only discordant last places
    contribute. An observed zero variance never proves separation.
    """
    ids = list(stats)
    n = terminal.finished if terminal else len(stats[ids[0]]["round_deltas"])
    checks = []
    for key in ids[1:]:
        if terminal:
            # Counts are keyed by zero-based ranks (0..3).
            plus = sum(c for (a, b), c in terminal.joint.items() if b == 3 and a != 3)
            minus = sum(c for (a, b), c in terminal.joint.items() if a == 3 and b != 3)
            changed = plus + minus
            avg = 100 * (plus - minus) / n if n else 0
            se = sqrt(max(0, (10000 * changed / n - avg**2)/(n-1))) if n > 1 else None
        else:
            left, right = stats[ids[0]], stats[key]
            if left["paired_count"] != n or right["paired_count"] != n:
                return n, [], False
            diffs = [a-b for a,b in zip(left["round_deltas"], right["round_deltas"], strict=True)]
            avg = sum(diffs) / n if n else 0
            changed = sum(x != 0 for x in diffs)
            se = stdev(diffs) / sqrt(n) if n > 1 else None
        good = n >= 32 and changed >= 10 and bool(se) and abs(avg) > 3.5 * se
        checks.append(dict(other=key, mean=round(avg, 2), changed=changed,
                           se=round(se, 2) if se is not None else None, clear=good))
    return n, checks, bool(checks) and all(c["clear"] for c in checks)


def _pack(stats, terminal, rng):
    if not terminal:
        return [dict(row, only_fourth=list(row["only_fourth"].items()),
                     yaku_cnt=list(row["yaku_cnt"].items())) for row in stats.values()]
    data = {k:getattr(terminal,k) for k in (
        "attempted","finished","counts","sticks","scores","continued")}
    data["pairs"] = terminal.report()[terminal.ids[0]]["pairs"]
    data["rng"] = rng.getstate()
    return data


def _restore(data, stats, terminal, rng):
    if not terminal:
        for empty, row in zip(stats.values(), data, strict=True):
            empty.update(row)
            for field in ("only_fourth", "yaku_cnt"):
                empty[field] = Counter(dict(row[field]))
        return
    for k in ("attempted","finished","counts","sticks","scores","continued"):
        setattr(terminal,k,data[k])
    for a,b,n,d,sq in data["pairs"]:
        terminal.joint[a,b] = n
        terminal.adjustment[a,b] = d
        terminal.squared[a,b] = sq
    version, state, gauss = data["rng"]
    rng.setstate((version,tuple(state),gauss))


class Pilot:
    """Optional precision controller; durable queues additionally save each chunk."""
    def __init__(self, *, seconds=0, resume=None, save=None, smart=True, fixed=False):
        self.fixed = fixed
        if fixed:
            smart, seconds = False, 0
        self.seconds, self.resume, self.save = seconds, resume, save
        self.smart = smart
        self.last = None
        self.start = None

    def run(self, fn, *args, **kwargs):
        self.start = monotonic()
        cancelled = kwargs.get("cancel_check")
        def check():
            if cancelled and cancelled():
                return True
            if self.seconds and monotonic()-self.start >= self.seconds:
                raise Deadline
            return False
        try:
            return fn(*args, **dict(kwargs,cancel_check=check,control=self))
        except Deadline:
            if self.last is None:
                raise ValueError("时间上限内未完成首组配对，请延长时间。") from None
            for row in self.last.values():
                row["smart"]["reason"] = "time"
            return self.last

    def begin(self, stats, terminal, rng, seed, limit):
        self.limit = limit
        self.seed = seed
        self.valid = 0
        self.budget = limit * 3 if self.fixed else limit
        if not self.resume:
            return 0
        r = self.resume
        if (r["limit"] != limit or r["ids"] != list(stats)
                or r["match"] != bool(terminal) or r["seed"] != seed
                or not 0 < r["offset"] < self.budget):
            raise ValueError("推演参数已变化，请重新加入精算。")
        _restore(r["data"],stats,terminal,rng)
        self.valid = evidence(stats, terminal)[0]
        if self.fixed and (not 0 <= self.valid <= r["offset"] or self.valid >= limit):
            raise ValueError("推演存档计数异常，请重新加入精算。")
        return r["offset"]

    def check_budget(self, offset):
        # A rare rejected world must not shorten a run. Bound retries for
        # impossible public states, even on resume, and never publish as ready.
        if offset >= self.budget or (not self.valid and offset >= 32):
            raise ValueError(f"仅完成 {self.valid}/{self.limit} 组有效配对，无法继续采样，请核对局面后重试。")

    def commit(self, offset, stats, terminal, rng, report):
        n, checks, clear = evidence(stats,terminal)
        # Do not claim a clear result when incomplete pairs are common.
        clear = clear and n >= offset * .95
        self.valid = n
        if self.fixed:
            if n > self.limit or n > offset or any(r["n_rollouts"] != n for r in report.values()):
                raise ValueError("有效配对计数异常。")
            done = n == self.limit
            if not done:
                self.check_budget(offset)
        else:
            done = offset >= self.limit or (self.smart and clear)
        info = dict(reason="complete" if self.fixed and done else "clear" if self.smart and clear else "cap" if done else "sampling",
                    metric="fourth" if terminal else "points", n=n, limit=self.limit,
                    attempted=offset, reference=next(iter(stats)), checks=checks)
        for row in report.values():
            row["smart"] = info
        self.last = report
        if self.save:
            snapshot = None if done else dict(limit=self.limit, seed=self.seed, ids=list(stats),
                match=bool(terminal),offset=offset,data=_pack(stats,terminal,rng))
            self.save(snapshot,report,done)
        return done
