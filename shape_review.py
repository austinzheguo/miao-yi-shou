"""Public-tile comparison for two revealed discards. No replay or model access."""

from collections import Counter
from typing import Annotated, Self

import riichienv
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mahjong_engine import TILE_NAMES_37, mjai_to_deaka

router = APIRouter()
_KIND = {p: TILE_NAMES_37.index(mjai_to_deaka(p)) for p in TILE_NAMES_37}

Tile = Annotated[str, Field(pattern=r"^(?:[1-9][mps]|5[mps]r|[ESWNPFC])$")]
Meld = Annotated[list[Tile], Field(min_length=3, max_length=4)]


class Discard(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    pai: Tile
    called: bool


class ShapeRequest(BaseModel):
    """Seat zero is the player. Called discards are still in their original river."""

    model_config = ConfigDict(extra="forbid", strict=True)
    hand: list[Tile] = Field(min_length=2, max_length=14)
    rivers: list[Annotated[list[Discard], Field(max_length=40)]] = Field(min_length=4, max_length=4)
    melds: list[Annotated[list[Meld], Field(max_length=4)]] = Field(min_length=4, max_length=4)
    dora_markers: list[Tile] = Field(min_length=1, max_length=5)
    first: Tile
    second: Tile

    def visible(self) -> Counter[int]:
        tiles = [*self.hand, *self.dora_markers]
        tiles.extend(d.pai for river in self.rivers for d in river if not d.called)
        tiles.extend(p for seat in self.melds for group in seat for p in group)
        return Counter(_KIND[p] for p in tiles)

    @model_validator(mode="after")
    def validate_board(self) -> Self:
        if len(self.hand) + 3 * len(self.melds[0]) != 14:
            raise ValueError("手牌和副露数量不一致")
        if self.first == self.second or self.first not in self.hand or self.second not in self.hand:
            raise ValueError("需要两张不同的可切手牌")
        exposed = Counter()
        for groups in self.melds:
            for group in groups:
                ks = sorted(_KIND[p] for p in group)
                if ks[0] != ks[-1] and not (len(ks) == 3 and ks[-1] < 27
                        and ks[0] // 9 == ks[-1] // 9 and ks == [ks[0], ks[0] + 1, ks[0] + 2]):
                    raise ValueError("副露无法组成顺子、刻子或杠")
                exposed.update(group)
        if Counter(d.pai for r in self.rivers for d in r if d.called) - exposed:
            raise ValueError("被鸣走的牌缺少对应副露")
        if max(self.visible().values()) > 4:
            raise ValueError("同一牌种最多四枚")
        return self


def _shanten(hand: list[int]) -> int:
    # Native API uses physical tile IDs. Suit fives share one kind for shape.
    copies = [0] * 34
    ids = []
    for kind in hand:
        ids.append(kind * 4 + copies[kind])
        copies[kind] += 1
    return int(riichienv.calculate_shanten(ids))


def _progress(hand: list[int], shanten: int, left: list[int], sources: dict[int, str]) -> list[dict]:
    """Include exhausted waits at tenpai. They can block ron on *all* waits."""
    progress = []
    for k, rem in enumerate(left):
        if (rem or shanten == 0) and hand.count(k) < 4 and _shanten([*hand, k]) < shanten:
            tile = {"pai": TILE_NAMES_37[k], "rem": rem}
            if shanten == 0 and k in sources:
                tile["source"] = sources[k]
            progress.append(tile)
    return progress


def _line(tiles: list[dict]) -> dict:
    unseen = sum(t["rem"] for t in tiles)
    furiten = any("source" in t for t in tiles)
    return {"tiles": tiles, "unseen": unseen, "furiten": furiten, "clean": 0 if furiten else unseen}


def _tenpai_choices(held: list[str], draw: int, left: list[int], sources: dict[int, str]) -> list[dict]:
    """Every distinct discard reaching tenpai on this draw, including dead waits."""
    after = [_KIND[p] for p in held] + [draw]
    lines = []
    # The drawn kind itself cannot be an option. Discarding it would restore
    # the one-shanten shape. Keep the real red/normal identity of held cuts.
    for k in sorted(set(after) - {draw}):
        hand = after.copy()
        hand.remove(k)
        if _shanten(hand) != 0:
            continue
        tiles = _progress(hand, 0, left, {**sources, k: "next"})
        cuts = sorted({p for p in held if _KIND[p] == k})
        lines.append({"cuts": cuts, **_line(tiles)})
    # Prefer showing the widest non-discard-furiten wait, then self-draw
    # availability. This is display order only, never a recommendation.
    lines.sort(key=lambda line: (-line["clean"], -line["unseen"]))
    return lines


@router.post("/api/shape_review")
def shape_review(req: ShapeRequest) -> dict:
    seen = req.visible()
    left = [4 - seen[k] for k in range(34)]
    river = {_KIND[d.pai]: "river" for d in req.rivers[0]}
    sides, paths, live = [], [], []
    for cut in (req.first, req.second):
        held = req.hand.copy()
        held.remove(cut)
        hand = [_KIND[p] for p in held]
        shanten = _shanten(hand)
        sources = {**river, _KIND[cut]: "now"}
        progress = _progress(hand, shanten, left, sources)
        live.append({_KIND[t["pai"]] for t in progress if t["rem"]})
        side = {"cut": cut, "shanten": shanten, "unseen": sum(t["rem"] for t in progress)}
        if shanten == 0:
            side.update(_line(progress))
        sides.append(side)
        paths.append((held, sources))

    def entries(kinds: set[int]) -> list[dict]:
        return [{"pai": TILE_NAMES_37[k], "rem": left[k]} for k in sorted(kinds)]

    common = live[0] & live[1]
    for side, kinds in zip(sides, live):
        side["only"] = entries(kinds - common)
    draws = []
    if all(side["shanten"] == 1 for side in sides):
        for k in sorted(common):
            # Both discards are transfers from hand to river. The hypothetical
            # draw is the sole newly visible tile on either branch.
            after = left.copy()
            after[k] -= 1
            choices = [_tenpai_choices(held, k, after, sources) for held, sources in paths]
            draws.append({"pai": TILE_NAMES_37[k], "choices": choices})
    return {"sides": sides, "shared": entries(common), "draws": draws}
