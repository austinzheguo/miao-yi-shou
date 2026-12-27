"""Read-only match playback. No game session, inference or training mutations."""
import json

from board_utils import reconstruct_kyoku_state, rotate_kyoku_state, sort_tile_key, seats_by_rank
import paipu_store

# Only the actions resolved by the table can trigger sounds. Passes, draws,
# suppressed calls and reach_accepted do not constitute another announcement.
CUES = {"dahai": "tile", "chi": "chi", "pon": "pon", "reach": "reach",
        "daiminkan": "kan", "ankan": "kan", "kakan": "kan"}


def cues(events, pov):
    result = []
    for ev in events:
        actor, kind = ev.get("actor"), ev.get("type")
        sound = CUES.get(kind)
        if kind == "hora":
            sound = "tsumo" if actor == ev.get("target") else "ron"
        if sound and actor in (0, 1, 2, 3):
            result.append({"name": sound, "seat": (actor - pov) % 4,
                           "tile": ev.get("pai") if sound == "tile" else None})
    return result


def playback(entry_id, hand):
    entry, raw = paipu_store.load_entry_bytes(entry_id)
    if entry.get("category") != "majsoul" or paipu_store.library_section(entry) != "play":
        raise ValueError("请选择已归档的全局对战。")
    game = json.loads(raw)
    pov = entry["pov_seat"]
    rounds = game["rounds"]
    if (game.get("format") != "dojo_mjai" or game.get("uuid") != entry.get("ms_uuid")
            or pov not in range(4) or not 1 <= hand <= len(rounds)):
        raise ValueError("牌谱或局次不匹配。")
    seat = next(s for s in entry["seats"] if s["seat"] == pov)
    rd = rounds[hand - 1]
    events = rd["events"]
    if not 1 <= len(events) <= 500 or events[0]["type"] != "start_kyoku":
        raise ValueError("局面记录不完整。")
    order = [(pov + i) % 4 for i in range(4)]
    frames, markers = [], []
    for i, ev in enumerate(events):
        kind = ev["type"]
        actor = ev.get("actor")
        signal = cues([ev], pov)
        if not signal and kind not in ("start_kyoku", "tsumo", "ryukyoku", "dora"):
            continue
        snap = reconstruct_kyoku_state(events[:i+1])
        board = rotate_kyoku_state(snap, pov)
        others = {label: sorted(snap["hands"][s], key=sort_tile_key)
                  for label, s in zip(("下家","对家","上家"), order[1:])}
        frames.append(dict(event=i, board=board, reveal=others, kind=kind,
                           seat=(actor-pov)%4 if actor in range(4) else None,
                           tile=ev.get("pai"), cue=signal))
    if not frames:
        raise ValueError("牌局中没有可回放的动作。")
    if frames[-1]["kind"] in ("hora", "ryukyoku"):
        end = (rounds[hand]["scores_start"] if hand < len(rounds) else game["final_scores"])
        sticks = rounds[hand].get("liqibang", 0) if hand < len(rounds) else 0
        ranks = seats_by_rank(end)
        frames[-1]["board"].update(scores=[end[s] for s in order],
                                   seat_ranks=[ranks.index(s)+1 for s in order], kyotaku=sticks)
    for grade, field in (("low","bads"), ("mid","improvements")):
        for idx, row in enumerate(seat.get(field) or []):
            if row["round_idx"] != rd["idx"]:
                continue
            # Decision indices point to the next event. Show the board BEFORE
            # that action, including for a pass with no explicit MJAI event.
            stop = row["ev_idx"]
            if 0 < stop <= len(events):
                key = max(j for j, f in enumerate(frames) if f["event"] < stop)
                markers.append(dict(frame=key, grade=grade, index=idx, turn=row.get("turn"),
                                    actual=str(row.get("actual") or "").split(" (")[0][:18]))
    return dict(labels=[r["label"] for r in rounds], hand=hand, pov=pov,
                frames=frames, markers=sorted(markers, key=lambda x:x["frame"]))
