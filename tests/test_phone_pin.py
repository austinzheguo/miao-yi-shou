"""Temporary, synthetic stores only. Never contact a listener or print a PIN."""
import asyncio
import ipaddress
import json
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException, Request

import phone_access as ph
import phone_pin as pp


def generate(n=10):
    return "0" + "".join(secrets.choice("0123456789") for _ in range(n-1))


class FixedPinTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name)/"test"/"phone-pin.json"
        self.pins = pp.Store(self.file)
        self.adapter = ph.Adapter("test", ipaddress.IPv4Interface("192.168.77.7/24"), True)
        self.a = ph.Access(self.adapter, 8770, self.pins)
        self.pin, self.next = generate(12), generate(9)

    def request(self, cookie="", path="/phone/pin-set", body=None, extra=None):
        raw = json.dumps(body or {}).encode()
        async def receive():
            return {"type": "http.request", "body": raw, "more_body": False}
        h = {"host": self.a.host, "origin": "http://"+self.a.host, "content-type": "application/json",
             "content-length": str(len(raw)), "x-miao-phone": "1", "cookie": cookie, **(extra or {})}
        return Request(dict(type="http", method="POST", scheme="http", path=path, query_string=b"",
                            server=(self.adapter.ip,8770), client=("192.168.77.103",1234),
                            headers=[(k.encode(),v.encode()) for k,v in h.items() if v is not None]), receive)

    async def grant(self, code):
        response = await self.a.pair(self.request(), {"pin":code})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(code.encode() in response.body)
        return response.headers["set-cookie"].split(";")[0]

    async def send(self, req):
        events = []
        async def send(event):
            events.append(event)
        await ph.Gate(self.a, None)(req.scope, req.receive, send)
        body = events[-1]["body"]
        self.assertFalse(self.pin.encode() in body or self.next.encode() in body)
        self.assertNotIn(b"digest",body)
        self.assertNotIn(b"salt",body)
        return events[0]["status"]

    def set_body(self, pin=None):
        code = self.pin if pin is None else pin
        return dict(pin=code,confirm=code)

    async def admin(self, operation="pin-set", **data):
        return await self.pins.control(operation, data, self.a, None)

    async def test_off_by_default_no_disk_write(self):
        self.assertFalse((await self.admin("pin-status"))["configured"])
        self.assertFalse(self.file.parent.exists())
        self.assertFalse(ph.manager.pins.path.is_relative_to(ph.ROOT))

    async def test_ascii_length_and_confirmation_server_side(self):
        self.assertTrue(pp.valid(generate(6)) and pp.valid(generate(12)))
        for v in (None, True, int(generate()), generate(5), generate(13), generate()+"\n",
                  "０"*8, "+", [], {}, generate()+" "):
            with self.assertRaises(HTTPException):
                await self.admin(**self.set_body(v) if v is not None else dict(pin=v,confirm=v))
        with self.assertRaises(HTTPException):
            await self.admin(pin=self.pin,confirm=self.next)
        self.assertFalse(self.file.exists())

    async def test_otp_can_enroll_once_but_cannot_be_the_pin(self):
        otp = await self.a.issue()
        c = await self.grant(otp)
        self.assertEqual(await self.send(self.request(c,body=self.set_body(otp))),400)
        self.assertEqual(await self.send(self.request(c,body=self.set_body())),200)
        self.assertEqual(await self.send(self.request(c,body=self.set_body(self.next))),403)
        self.assertTrue(self.pins.load().accepts(self.pin))

    async def test_restart_salt_and_replacement(self):
        await self.admin(**self.set_body())
        first = self.pins.load()
        self.assertFalse(self.pin in self.file.read_text())
        self.assertEqual(set(json.loads(self.file.read_text())),{"generation","salt","digest","format"})
        self.a = ph.Access(self.adapter,8770,pp.Store(self.file))
        await self.grant(self.pin)
        await self.admin("pin-reset", **self.set_body())
        after = self.pins.load()
        self.assertTrue(first.salt!=after.salt and first.digest!=after.digest)
        self.assertFalse(after.accepts(self.pin[1:]))

    async def test_two_credentials_independent(self):
        await self.admin(**self.set_body())
        temp = await self.a.issue()
        await self.grant(self.pin)
        await self.grant(temp)
        self.assertFalse(self.a.code)
        await self.grant(self.pin)
        self.assertEqual((await self.a.pair(self.request(),dict(pin=temp))).status_code,403)

    async def test_cross_origin_unauthenticated_and_manager_denied(self):
        self.assertEqual(await self.send(self.request(body=self.set_body())),401)
        c = await self.grant(await self.a.issue())
        for name,value in [("origin",None),("x-miao-phone",None),("sec-fetch-site","cross-site"),
                           ("host","example.invalid"),("x-forwarded-host",self.a.host)]:
            self.assertEqual(await self.send(self.request(c,body=self.set_body(),extra={name:value})),403)
        for path in ("/phone/pin-reset","/phone/pin-disable","/api/phone/pin-set","/api/phone/pin-status"):
            self.assertEqual(await self.send(self.request(c,path,self.set_body())),403)
        req = self.request(c,body=self.set_body())
        req.scope["query_string"] = b"x"
        self.assertEqual(await self.send(req),403)
        self.assertFalse(self.file.exists())

    async def test_mobile_old_code_and_pair_failures_share_limit(self):
        c = await self.grant(await self.a.issue())
        await self.admin(**self.set_body())
        data = dict(old=generate(),**self.set_body(self.next))
        for _ in range(2):
            self.assertEqual(await self.send(self.request(c,body=data)),403)
            self.assertEqual((await self.a.pair(self.request(),dict(pin=generate()))).status_code,403)
        self.assertEqual(await self.send(self.request(c,body=data)),429)
        self.assertEqual((await self.a.pair(self.request(),dict(pin=self.pin))).status_code,429)
        self.assertEqual(await self.send(self.request(c,body={**data,"old":self.pin})),429)
        with patch("phone_pin.monotonic", return_value=pp.monotonic()+61):
            self.assertEqual(await self.send(self.request(c,body={**data,"old":self.pin})),200)
            self.assertFalse(self.pins.load().accepts(self.pin))
            await self.grant(self.next)

    async def test_disable_invalidates_preexisting_setup_rights(self):
        c = await self.grant(await self.a.issue())
        await self.admin(**self.set_body())
        await self.admin("pin-disable",confirm=True)
        self.assertEqual(await self.send(self.request(c,body=self.set_body(self.next))),403)
        self.assertEqual((await self.a.pair(self.request(),dict(pin=self.pin))).status_code,409)
        self.assertIsNotNone(self.a.session(self.request(c)))
        current = await self.grant(await self.a.issue())
        self.assertEqual(await self.send(self.request(current,body=self.set_body(self.next))),200)

    async def test_session_revoked_during_hash_cannot_commit(self):
        c = await self.grant(await self.a.issue())
        original = pp.Record.create
        async def revoke(fn, *args):
            self.a.revoke(self.a.session(self.request(c)).id)
            return original(*args)
        with patch("phone_pin.asyncio.to_thread",side_effect=revoke):
            self.assertEqual(await self.send(self.request(c,body=self.set_body())),401)
        self.assertFalse(self.file.exists())

    async def test_shutdown_during_verify_cannot_grant(self):
        await self.admin(**self.set_body())
        async def close(fn,*args):
            self.a.close()
            return True
        with patch("phone_pin.asyncio.to_thread",side_effect=close):
            self.assertEqual((await self.a.pair(self.request(),self.set_body())).status_code,409)
        self.assertFalse(self.a.devices)

    async def test_failed_replace_preserves_record_and_removes_temp(self):
        await self.admin(**self.set_body())
        before = self.file.read_bytes()
        with patch("phone_pin.os.replace",side_effect=OSError),self.assertRaises(OSError):
            await self.admin("pin-reset",**self.set_body(self.next))
        self.assertTrue(before==self.file.read_bytes())
        self.assertFalse(list(self.file.parent.glob(".pin-*")))
        with self.assertRaises(HTTPException):
            self.pins.save(pp.Record(),pp.Record())
        self.assertTrue(before==self.file.read_bytes())

    async def test_damage_not_treated_as_new_when_mobile_enrolling(self):
        self.file.parent.mkdir()
        self.file.write_text("{")
        c = await self.grant(await self.a.issue())
        self.assertEqual(await self.send(self.request(c,body=self.set_body())),403)
        self.assertTrue((await self.admin("pin-status"))["damaged"])
        await self.admin("pin-reset",**self.set_body())
        await self.grant(self.pin)

    async def test_two_simultaneous_initial_sets(self):
        c = await self.grant(await self.a.issue())
        d = await self.grant(await self.a.issue())
        results = await asyncio.gather(self.send(self.request(c, body=self.set_body())),
                                       self.send(self.request(d, body=self.set_body(self.next))))
        self.assertEqual(sorted(results),[200,403])
