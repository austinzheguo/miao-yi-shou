"""Only synthetic ASGI requests, no listener or user credentials."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from fastapi import HTTPException, Request

import phone_access as ph


def adapter():
    return ph.Adapter("test", ipaddress.IPv4Interface("192.168.77.6/24"), True)


class PhoneAccessTests(unittest.TestCase):
    def setUp(self):
        self.a=ph.Access(adapter(),8770)
        self.pin=asyncio.run(self.a.issue())

    def req(self,path="/api/models",ip="192.168.77.100",method="GET",headers=None):
        h={"host":self.a.host,"x-miao-phone":"1","origin":"http://"+self.a.host}
        h.update(headers or {})
        return Request(dict(type="http",path=path,method=method,query_string=b"",scheme="http",
                            client=(ip,8080),server=(adapter().ip,8770),
                            headers=[(k.encode(),v.encode()) for k,v in h.items() if v is not None]))

    def authorize(self):
        r=asyncio.run(self.a.pair(self.req(),{"pin":self.pin}))
        self.assertEqual(r.status_code,200)
        self.assertIn("HttpOnly",r.headers["set-cookie"])
        self.assertIn("SameSite=strict",r.headers["set-cookie"])
        return {"cookie":r.headers["set-cookie"].split(";")[0]}

    def send(self,req):
        out=[]
        async def send(event):out.append(event)
        async def app(scope,receive,emit):
            self.assertIsInstance(scope["miao.phone"],ph.Device)
            self.assertIs(ph.current.get(),scope["miao.phone"])
            await emit(dict(type="http.response.start",headers=[(b"access-control-allow-origin",b"*")],status=200))
            await emit(dict(type="http.response.body",body=b"data"))
        asyncio.run(ph.Gate(self.a,app)(req.scope,None,send))
        self.assertIsNone(ph.current.get())
        if len(out)>1:
            headers=dict(out[0]["headers"])
            self.assertNotIn(b"access-control-allow-origin",headers)
            self.assertIn(b"no-store",headers[b"cache-control"])
        return out[0].get("status",out[0].get("code"))

    def test_only_physical_network_candidates_covered_by_private_block(self):
        ips=["127.0.0.1","0.0.0.0","8.8.8.8","169.254.2.7","100.72.1.9","172.16.0.4","192.168.0.33","10.1.2.3"]
        opts=[dict(ip=x,prefix=24,private=False,name="test") for x in ips]
        opts.append(dict(ip="192.168.0.1",prefix=8,private=True,name="wide"))
        self.assertEqual({x.ip for x in ph.eligible(opts)},set(ips[-3:]))
        self.assertEqual(ph.eligible([]),[])

    def test_subnet_enforced_even_with_cookie(self):
        h=self.authorize()
        for ip in ("192.168.78.100","127.0.0.1","203.0.113.10","192.168.77.0","192.168.77.255","::1"):
            self.assertEqual(self.send(self.req(ip=ip,headers=h)),403)
        self.assertEqual(self.send(self.req(ip="192.168.77.101",headers=h)),401)

    def test_pair_is_single_use_and_not_part_of_snapshot(self):
        self.authorize()
        self.assertEqual(asyncio.run(self.a.pair(self.req(),{"pin":self.pin})).status_code,409)
        info=self.a.status()
        self.assertNotIn("pin",info)
        self.assertNotIn("cookie",info)
        self.assertTrue(info["url"].endswith(":8770/"))
        self.assertEqual(info["remaining"],0)

    def test_expiry_and_rotation(self):
        self.a.deadline=0
        self.assertEqual(asyncio.run(self.a.pair(self.req(),{"pin":self.pin})).status_code,409)
        self.pin=asyncio.run(self.a.issue())
        h=self.authorize()
        self.assertEqual(self.send(self.req(headers=h)),200)
        with patch("phone_access.monotonic",return_value=ph.monotonic()+ph.SESSION_SECONDS+1):
            self.assertEqual(self.send(self.req(headers=h)),401)
            self.assertFalse(self.a.status()["devices"])

    def test_five_errors_cancel_pairing_not_devices(self):
        h=self.authorize()
        asyncio.run(self.a.issue())
        for n in range(5):
            self.assertEqual(asyncio.run(self.a.pair(self.req(),{"pin":"wrong"})).status_code,403 if n<4 else 429)
        with self.assertRaises(HTTPException):asyncio.run(self.a.issue())
        self.assertEqual(self.send(self.req(headers=h)),200)
        self.assertFalse(self.a.code)

    def test_revoke_one_then_close_all(self):
        x=self.authorize()
        self.pin=asyncio.run(self.a.issue())
        y=self.authorize()
        self.a.revoke(self.a.session(self.req(headers=x)).id)
        self.assertEqual(self.send(self.req(headers=x)),401)
        self.assertEqual(self.send(self.req(headers=y)),200)
        self.a.close()
        self.assertEqual(self.send(self.req(headers=y)),403)
        self.assertFalse(self.a.devices)

    def test_gate_defaults_to_private_and_checks_live_channels(self):
        for path in ("/api/paipu/list","/static/data/trend_refs.json","/api/state","/static/js/app.js","/api/lab/transfer"):
            self.assertEqual(self.send(self.req(path)),401)
        self.assertEqual(self.send(self.req("/")),200)
        req=self.req()
        req.scope["type"]="websocket"
        self.assertEqual(self.send(req),1008)

    def test_host_origin_proxy_and_csrf(self):
        h=self.authorize()
        for k,v in (("host","localhost:8770"),("origin","null"),("origin","http://example.invalid"),
                    ("referer","https://example.invalid/"),("x-miao-phone",None),
                    ("sec-fetch-site","cross-site"),("forwarded","test"),("x-forwarded-for","127.0.0.1")):
            self.assertEqual(self.send(self.req(headers={**h,k:v})),403)
        self.assertEqual(self.send(self.req("/api/puzzle",method="POST",headers={**h,"origin":None})),403)
        self.assertEqual(self.send(self.req("/api/action",method="POST",headers=h)),409)

    def test_desktop_only_guard(self):
        with self.assertRaises(HTTPException):ph.local_only(self.req(method="POST"))
        good={"host":"127.0.0.1:8770","origin":"http://127.0.0.1:8770"}
        ph.local_only(self.req(ip="127.0.0.1",method="POST",headers=good))
        for key in ("origin","host","x-miao-phone"):
            with self.assertRaises(HTTPException):
                ph.local_only(self.req(ip="127.0.0.1",method="POST",headers={**good,key:None}))

    def test_paired_default_deny(self):
        h=self.authorize()
        for path in ("/api/account-sync/start","/api/phone/renew","/api/paipu/import_url",
                     "/api/majsoul_import_job","/api/paipu/restore/x","/api/private/new"):
            self.assertEqual(self.send(self.req(path,method="POST",headers=h)),403)
        for path in ("/api/account-sync/status","/openapi.json","/api/paipu/export/test",
                     "/static/index.html","/konten-dojo.user.js","/static/js/../account.json"):
            self.assertEqual(self.send(self.req(path,headers=h)),403)
        self.assertEqual(self.send(self.req("/api/lens/turn",method="POST",headers=h)),200)
        self.assertEqual(self.send(self.req("/api/paipu/file/test",headers=h)),200)

    def test_public_pair_screen_only_calls_local_endpoint(self):
        html=(ph.ROOT/"phone_pair.html").read_text(encoding="utf8")
        self.assertNotIn("https://",html)
        self.assertNotIn("http://",html)
        self.assertNotIn("location.search",html)
        self.assertIn('type="password"',html)
        self.assertNotIn("localStorage",html)

    def test_devices_limited(self):
        for _ in range(ph.MAX_DEVICES):
            self.pin=asyncio.run(self.a.issue())
            self.authorize()
        with self.assertRaises(HTTPException):asyncio.run(self.a.issue())

    def test_shared_count_dedup_and_no_write_on_first_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            self.assertEqual(ph.practice_count(folder,"v"),0)
            self.assertFalse(list(folder.iterdir()))
            with ThreadPoolExecutor(3) as pool:
                self.assertEqual(list(pool.map(lambda x:ph.practice_count(folder,"v",x),[7]*6)),[1]*6)
            self.assertEqual(ph.practice_count(folder,"v",8),2)
            self.assertEqual(ph.practice_count(folder,"v"),2)

    def test_busy_port_fallback_without_listening(self):
        from unittest.mock import MagicMock
        first,second=MagicMock(),MagicMock()
        first.bind.side_effect=OSError
        with patch("phone_access.socket.socket",side_effect=[first,second]):
            self.assertIs(ph.bind(adapter().ip),second)
        first.close.assert_called_once()
        second.bind.assert_called_once_with((adapter().ip,8771))

    def test_no_spare_port(self):
        from unittest.mock import MagicMock
        busy=MagicMock()
        busy.bind.side_effect=OSError
        with patch("phone_access.socket.socket",return_value=busy),self.assertRaises(HTTPException):
            ph.bind(adapter().ip)
        self.assertEqual(busy.close.call_count,20)
