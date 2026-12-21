"""Offline checks in the companion's Python environment; never starts a connection."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from contextlib import asynccontextmanager
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sync_login as app
from cn_client import pb, Stop
from sync_catalog import Invalid, OWNER, game_row, validate
from native_format import make_replay
from test_native_format import fixture


def game(n=0,room=12):
    head=pb.RecordGame(uuid=f"261218-13571357-0000-0000-0000-{n:012d}",start_time=1797500000-n*100,
                       end_time=1797500500-n*100)
    head.config.category=2
    head.config.meta.mode_id=room
    head.config.mode.mode=2
    for i in (3,1,2,0):
        head.accounts.add(seat=i,account_id=OWNER if i==3 else i+1)
        head.result.players.add(seat=i,part_point_1=[10000,20000,30000,40000][i])
    return head


def page(items, total=5):
    return pb.ResGameRecordList(total_count=total,record_list=items)


class Native(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        app.stop.clear()
        self.notify=lambda msg:None
        self.sleep=AsyncMock()

    async def read(self,pages,limit=50,anchor=None):
        self.fetch=SimpleNamespace(ranked_page=AsyncMock(side_effect=pages))
        return await app.history(self.fetch,12,limit,self.notify,self.sleep,anchor)

    async def test_paging_other_rooms_and_seat_order(self):
        result=await self.read([page([game(0,16),game(1)]),page([game(2),game(3),game(4,9)])])
        self.assertEqual([r["seat"] for r in result],[3,3,3])
        self.assertEqual(result[0]["scores"],[10000,20000,30000,40000])
        self.assertEqual([x.args[0] for x in self.fetch.ranked_page.await_args_list],[0,2])

    async def test_anchor_and_unlimited_scan(self):
        anchor=game_row(game(1),12)
        pages=[page([game(0),game(1)]),page([game(2),game(3),game(4)])]
        self.assertEqual(len(await self.read(pages,anchor=anchor)),2)
        self.assertEqual(len(await self.read(pages,0,anchor)),5)
        self.assertEqual(len(await self.read(pages,anchor=dict(anchor,seat=1))),5)

    async def test_duplicate_empty_or_reverse_page_stops(self):
        for pages in ([page([])], [page([game()]),page([game()])], [page([game(3),game(2)])]):
            with self.assertRaises(Stop):
                await self.read(pages)

    async def test_wrong_player_or_unfinished_stops(self):
        for head in (game(),game(1)):
            if head.uuid.endswith("1"):
                head.accounts[0].account_id=42
            else:
                head.end_time=0
            with self.assertRaises(Invalid):
                await self.read([page([head],1)])

    async def test_cancel_before_network(self):
        app.stop.set()
        try:
            with self.assertRaises(Stop):
                await self.read([])
            self.fetch.ranked_page.assert_not_awaited()
        finally:
            app.stop.clear()

    async def test_pipe_limits_download_to_own_list(self):
        loader=AsyncMock(return_value=b"game")
        loader.ranked_page=AsyncMock(return_value=page([game()],1))
        @asynccontextmanager
        async def connection(*args,**kwargs):
            yield loader
        app.commands.put(dict(ids=[game(1).uuid]))
        with patch.object(app,"connected",connection),patch.object(app,"send"),self.assertRaises(Stop):
            await app.run(dict(room=12,source="server",limit=50))
        loader.assert_not_called()

    def test_room_defaults_and_verified_native_format(self):
        for room in (9,12,16):
            head,actions=fixture()
            head["config"]["meta"]["modeId"]=room
            for p in head["accounts"]:
                p["accountId"]=OWNER if p.get("seat",0)==0 else 100+p["seat"]
            raw=make_replay(head,actions,OWNER,head["uuid"],room=room)
            h=json.loads(raw)["head"]
            record=dict(seat=0,uuid=h["uuid"],start_time=h["startTime"],
                        scores=[r["partPoint1"] for r in sorted(h["finalResults"],key=lambda r:r["seat"])])
            validate(raw,record,room)
            if room!=12:
                with self.assertRaises(ValueError):
                    make_replay(head,actions,OWNER,head["uuid"])


if __name__=="__main__":
    unittest.main()
