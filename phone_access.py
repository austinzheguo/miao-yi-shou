"""Opt-in LAN companion to the loopback server. Temporary codes, device sessions and games stay in memory."""
from __future__ import annotations
import asyncio
from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
import json
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
from time import monotonic
from urllib.parse import urlsplit

import phone_pin
import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol
from fastapi import HTTPException, Request
from starlette.responses import HTMLResponse, JSONResponse

ROOT = Path(__file__).resolve().parent
PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
PAIR_SECONDS, SESSION_SECONDS, MAX_DEVICES = 120, 8 * 3600, 6
current = ContextVar("phone_device", default=None)
# Only explicitly supported capabilities are exposed through the phone listener.
READ = frozenset("""
models state paipu/list paipu/table_round paipu/rescore_batch miai/status miai/library
coach/stats practice_sets lab/transfer lab/queue
""".split())
WRITE = frozenset("""
practice-today new_game action undo step_bot next_round hint set_difficulty puzzle puzzle_deep_analysis
puzzle_cancel_analysis import_game import_as_puzzle play_mistakes review_current_play
study/prepare study/load study/answer paipu/save paipu/rescore paipu/rescore_batch
paipu/rescore_batch/stop paipu/open_majsoul majsoul_load_turn growth/report shape_review
coach/profiles coach/profile coach/jade coach/jade/start coach/august coach/august/start
coach/august/transfer coach/start coach/prepare coach/discard coach/claim coach/submit
coach/rollout sequence/hands sequence/start sequence/answer south/menu south/opening
south/trace south/start lens/turn lens/paths lab/activity lab/recheck lab/add
""".split())
TABLE_WRITES = frozenset("new_game action undo step_bot next_round set_difficulty import_game".split())
READ_PARAM = re.compile(r"(?:puzzle_analysis|paipu/(?:file|placement)|intake/turns|account-sync/turns)/[a-zA-Z0-9_.-]+")
WRITE_PARAM = re.compile(r"(?:practice_sets|intake/practice)/[a-zA-Z0-9_-]+")
SAFE_STATIC = re.compile(r"/static/(?:art|audio|brand|css|data|js|tiles)/[\w./-]+\.(?:js|css|png|svg|webp|jpg|woff2?|json|ogg|mp3|wav|m4a)")
FORWARDED = {"forwarded","x-real-ip","x-original-url","x-rewrite-url"}
HEADERS = {"Cache-Control":"private, no-store", "Referrer-Policy":"no-referrer",
           "X-Content-Type-Options":"nosniff", "X-Frame-Options":"DENY",
           "Cross-Origin-Resource-Policy":"same-origin",
           "Content-Security-Policy":"default-src 'self'; script-src 'self' 'unsafe-inline'; "
           "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' data: blob:; "
           "connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'"}


@dataclass(frozen=True)
class Adapter:
    name: str
    addr: IPv4Interface
    private: bool

    @property
    def ip(self):
        return str(self.addr.ip)

    def public(self):
        return dict(name=self.name, ip=self.ip, private=self.private)


def adapters():
    """Read Windows metadata only. Never contact a gateway or enumerate peers."""
    if sys.platform != "win32":
        return []
    script = r"""
    $ErrorActionPreference='Stop'
    [Console]::OutputEncoding=[System.Text.Encoding]::UTF8
    $rows=@(Get-NetAdapter -Physical | Where-Object {$_.Status -eq 'Up'} | ForEach-Object {
      $i=$_.ifIndex
      $p=Get-NetConnectionProfile -InterfaceIndex $i -ErrorAction SilentlyContinue
      $name=$_.Name
      Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $i -ErrorAction SilentlyContinue |
        Where-Object {$_.AddressState -eq 'Preferred' -and !$_.SkipAsSource} |
        ForEach-Object {[pscustomobject]@{name=$name;ip=$_.IPAddress;prefix=$_.PrefixLength;private=([string]$p.NetworkCategory -eq 'Private')}}
    })
    ConvertTo-Json -InputObject $rows -Compress
    """
    import os
    exe = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    out = subprocess.run([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                         timeout=12, check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return eligible(json.loads(out.stdout.decode("utf-8-sig")))


def eligible(rows):
    found = {}
    for row in rows:
        addr = IPv4Interface(f"{row['ip']}/{row['prefix']}")
        if (addr.network.prefixlen <= 30 and addr.ip not in (addr.network.network_address,addr.network.broadcast_address)
                and any(addr.network.subnet_of(net) for net in PRIVATE)):
            found[addr.ip] = Adapter(str(row["name"]), addr, bool(row["private"]))
    return sorted(found.values(), key=lambda x:(not x.private,x.ip))


def allowed(method, path):
    if method == "GET" and (path in ("/","/favicon.ico") or SAFE_STATIC.fullmatch(path)):
        return True
    if not path.startswith("/api/"):
        return False
    key = path[5:]
    if method == "GET":
        return key in READ or bool(READ_PARAM.fullmatch(key))
    if method == "POST":
        return key in WRITE or bool(WRITE_PARAM.fullmatch(key))
    return False


def same_origin(req, host, *, api):
    h = req.headers
    if (len(h.getlist("host")) != 1 or h["host"] != host or len(h.getlist("origin")) > 1
            or any(k in FORWARDED or k.startswith("x-forwarded-") for k in h.keys())):
        return False
    if h.get("sec-fetch-site","same-origin") not in (("same-origin",) if api else ("same-origin","none")):
        return False
    if (req.method != "GET" or "origin" in h) and h.get("origin") != "http://"+host:
        return False
    if "referer" in h:
        try:
            ref = urlsplit(h["referer"])
            if ref.scheme != "http" or ref.netloc != host:
                return False
        except ValueError:
            return False
    return not api or h.getlist("x-miao-phone") == ["1"]


def local_only(req):
    port=req.scope["server"][1]
    if (current.get() is not None or not req.client or req.client.host not in ("127.0.0.1","::1")
            or not any(same_origin(req,f"{host}:{port}",api=True) for host in ("127.0.0.1","localhost"))):
        raise HTTPException(403,"请在电脑本机窗口管理手机访问。")


async def small_json(req):
    if (req.headers.get("content-type","").split(";")[0] != "application/json"
            or not re.fullmatch(r"[0-9]{1,3}",req.headers.get("content-length",""))
            or "transfer-encoding" in req.headers):
        return {}
    try:
        data = await req.json()
        return data if isinstance(data,dict) else {}
    except (ValueError,UnicodeError):
        return {}


def error(status, message):
    return JSONResponse({"detail":message}, status_code=status, headers=HEADERS)


@dataclass
class Device:
    id: str
    ip: str
    label: str
    since: float
    last: float
    game: object = None
    setup: str | None = None


class Access:
    """All registry operations occur on the desktop event loop, without awaits between check and mutation."""
    def __init__(self, adapter, port, pins=None):
        self.pins = pins or phone_pin.Store(None)
        self.adapter = adapter
        self.host = f"{adapter.ip}:{port}"
        self.url = f"http://{self.host}/"
        self.cookie = f"miao_device_{port}"
        self.devices = {}
        self.active = True
        self.deadline = 0
        self.code = self.challenge = ""

    def contains(self, ip):
        try:
            addr = IPv4Address(ip)
            net = self.adapter.addr.network
            return addr in net and addr not in (net.broadcast_address, net.network_address)
        except ValueError:
            return False

    def expire(self):
        now=monotonic()
        if self.deadline <= now:
            self.code = ""
        for key, device in list(self.devices.items()):
            if now - device.since >= SESSION_SECONDS:
                self.devices.pop(key)

    async def issue(self):
        self.expire()
        if len(self.devices) >= MAX_DEVICES:
            raise HTTPException(409,"最多允许 6 台设备，请先撤销旧设备。")
        try:
            code = await self.pins.issue()
        except (OSError, ValueError, MemoryError):
            raise HTTPException(503, "暂时无法生成配对码。") from None
        self.code = code
        self.deadline = monotonic()+PAIR_SECONDS
        self.challenge = secrets.token_hex(6)
        return code

    async def pair(self, req, data):
        try:
            async with self.pins.lock:
                self.expire()
                if not self.active:
                    return error(403, "电脑已关闭访问。")
                self.pins.check_limit()
                if len(self.devices) >= MAX_DEVICES:
                    return error(409, "设备已满，请在电脑撤销旧设备。")
                record = self.pins.load()
                pin = data.get("pin")
                if phone_pin.valid(pin) and self.code and secrets.compare_digest(self.code, pin):
                    self.code = ""
                    return self.grant(req, record.generation if not record.damaged else None)
                if not self.code and not record.digest:
                    return error(409, "请在电脑生成新的一次性码。")
                if not await asyncio.to_thread(record.accepts, pin):
                    self.pins.incorrect(self)
                if not self.active or record != self.pins.load():
                    return error(409, "手机访问或固定码已变更，请重新配对。")
                return self.grant(req, None)
        except HTTPException as e:
            return error(e.status_code, e.detail)
        except (OSError, ValueError, MemoryError):
            return error(503, "暂时无法验证，请稍后重试。")

    def grant(self, req, setup):
        now = monotonic()
        ua=req.headers.get("user-agent","")
        label=next((s for s in ("iPhone","iPad","Android","Windows","Macintosh") if s in ua),"浏览器")
        value=secrets.token_urlsafe(32)
        key=hashlib.sha256(value.encode()).digest()
        self.devices[key]=Device(secrets.token_hex(8),req.client.host,label,now,now,setup=setup)
        result=JSONResponse({"ok":True},headers=HEADERS)
        result.set_cookie(self.cookie,value,httponly=True,samesite="strict",path="/")
        return result

    def session(self, req):
        self.expire()
        raw=req.cookies.get(self.cookie,"")
        if not re.fullmatch(r"[\w-]{43}",raw,re.ASCII):
            return None
        key=hashlib.sha256(raw.encode()).digest()
        device=self.devices.get(key)
        if self.active and device and device.ip==req.client.host:
            device.last=monotonic()
            return device

    def revoke(self, device_id):
        for key,device in list(self.devices.items()):
            if device.id==device_id:
                self.devices.pop(key)

    def close(self):
        self.active=False
        self.devices.clear()
        self.code=""

    def status(self):
        self.expire()
        now=monotonic()
        return dict(enabled=self.active, url=self.url, adapter=self.adapter.public(),challenge=self.challenge,
                    remaining=max(0,int(self.deadline-now)) if self.code else 0,
                    cooldown=max(0,int(self.pins.blocked-now)+1),
                    devices=[dict(id=d.id,label=d.label,ip=d.ip,ago=int(now-d.last),
                                  minutes=max(1,int((d.since+SESSION_SECONDS-now)/60))) for d in self.devices.values()])


class Gate:
    def __init__(self,access,app):
        self.access,self.app=access,app

    async def __call__(self,scope,receive,send):
        if scope["type"]=="websocket":
            return await send({"type":"websocket.close","code":1008})
        if scope["type"]!="http":
            return
        req=Request(scope,receive)
        path=scope["path"]
        a=self.access
        api=path.startswith(("/api/","/phone/"))
        def reject(status=403,message="请在电脑端操作。"):
            return error(status,message)(scope,receive,send)
        if (not a.active or not req.client or not a.contains(req.client.host)
                or not same_origin(req,a.host,api=api)
                or any(x in path for x in ("..","\\","//","%","\0"))
                or "upgrade" in req.headers):
            return await reject()
        if path=="/phone/pair" and req.method=="POST" and not scope["query_string"]:
            response = await a.pair(req, await small_json(req))
            return await response(scope,receive,send)
        device=a.session(req)
        if device is None:
            if path=="/" and req.method=="GET":
                page = (ROOT/"phone_pair.html").read_text(encoding="utf8")
                # Inline just the keypad. No additional public assets or endpoints.
                pad = (ROOT/"static/js/pin_pad.js").read_text(encoding="utf8")
                page = page.replace("/* PIN_PAD */", pad).replace("<!-- FIXED -->", '<meta name="fixed-pin" content="1">')
                return await HTMLResponse(page,headers=HEADERS)(scope,receive,send)
            return await reject(401,"请回到手机首页重新配对。")
        if path in ("/phone/pin-status", "/phone/pin-set") and req.method=="POST" and not scope["query_string"]:
            try:
                result = await a.pins.control(path[7:], await small_json(req), a, req, device)
                return await JSONResponse(result, headers=HEADERS)(scope,receive,send)
            except HTTPException as e:
                return await reject(e.status_code, e.detail)
            except (OSError, ValueError, MemoryError):
                return await reject(503, "无法保存固定码，请检查电脑的本地存储。")
        if path=="/phone/session" and req.method in ("GET","POST"):
            minutes=max(1,int((device.since+SESSION_SECONDS-monotonic())/60))
            response=JSONResponse(dict(active=req.method=="GET",minutes=minutes),headers=HEADERS)
            if req.method=="POST":
                a.revoke(device.id)
                response.delete_cookie(a.cookie)
            return await response(scope,receive,send)
        if not allowed(req.method,path):
            return await reject()
        if path[5:] in TABLE_WRITES and not req.headers.get("x-dojo-state"):
            return await reject(409,"请先刷新手机牌面。")
        if req.method=="POST" and (not re.fullmatch("[0-9]{1,9}",req.headers.get("content-length","0"))
                                   or int(req.headers.get("content-length","0"))>8*1024*1024
                                   or "transfer-encoding" in req.headers):
            return await reject(413,"请求过大。")
        scope["miao.phone"]=device
        token=current.set(device)
        started=False
        async def private_send(event):
            nonlocal started
            if event["type"]=="http.response.start":
                started=True
                remove={k.lower().encode() for k in HEADERS}
                event["headers"]=[(k,v) for k,v in event["headers"] if k.lower() not in remove and
                                  not k.lower().startswith(b"access-control-")]
                event["headers"].extend((k.lower().encode(),v.encode()) for k,v in HEADERS.items())
            await send(event)
        try:
            await self.app(scope,receive,private_send)
        except Exception:
            if not started:
                await reject(500,"电脑暂时无法完成该操作。")
        finally:
            current.reset(token)


class QuietPhoneHTTP(H11Protocol):
    """Disable only LAN request logging. Uvicorn access_log=False resets global desktop handlers."""
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.access_log=False


class Listener(uvicorn.Server):
    def capture_signals(self):
        # Embedded in the desktop loop. Only the outer server owns Ctrl+C.
        return nullcontext()


def bind(ip):
    for port in range(8770,8790):
        sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            sock.bind((ip,port))
            sock.setblocking(False)
            return sock
        except OSError:
            sock.close()
    raise HTTPException(409,"找不到可用端口，请检查网卡或关闭不用的手机访问实例。")


class Manager:
    def __init__(self):
        self.pins = phone_pin.Store(phone_pin.private_file())
        self.access=self.task=self.monitor=self.server=None
        self.lock=asyncio.Lock()
        self.note=""

    def snapshot(self):
        if self.access and self.access.active:
            return self.access.status()
        return dict(enabled=False,note=self.note)

    async def stop(self):
        async with self.lock:
            await self._stop()

    async def _stop(self):
        if self.access:
            self.access.close()
        if self.monitor and self.monitor is not asyncio.current_task():
            self.monitor.cancel()
        if self.task:
            self.server.should_exit=True
            for srv in getattr(self.server,"servers",[]):
                srv.close()
            await asyncio.gather(self.task,return_exceptions=True)
        self.access=self.task=self.monitor=self.server=None

    async def watch(self,access):
        while access.active:
            await asyncio.sleep(45)
            try:
                ok=access.adapter in await asyncio.to_thread(adapters)
            except Exception:
                ok=False
            if not ok:
                async with self.lock:
                    if self.access is access:
                        self.note="网卡或网络类别已变化，手机访问已停止。"
                        await self._stop()
                return

    async def start(self, app, adapter):
        if self.access and self.access.active:
            raise HTTPException(409,"手机访问已开启，请先停止原访问。")
        await self._stop()
        sock=bind(adapter.ip)
        access=Access(adapter,sock.getsockname()[1],self.pins)
        self.access=access
        self.note=""
        try:
            config=uvicorn.Config(Gate(access,app), host=adapter.ip, port=sock.getsockname()[1],
                                  http=QuietPhoneHTTP,proxy_headers=False,ws="none",lifespan="off",
                                  log_config=None,server_header=False,timeout_keep_alive=4,
                                  timeout_graceful_shutdown=4,limit_concurrency=64)
            self.server=Listener(config)
            async def run():
                try:
                    await self.server.serve(sockets=[sock])
                finally:
                    access.close()
                    sock.close()
            self.task=asyncio.create_task(run())
            for _ in range(150):
                if self.task.done():break
                if self.server.started:
                    self.monitor=asyncio.create_task(self.watch(access))
                    return await access.issue()
                await asyncio.sleep(.02)
        except BaseException:
            await self._stop()
            sock.close()
            raise
        await self._stop()
        raise HTTPException(503,"启动失败，请检查电脑网卡后重试。")

    async def control(self,req,op):
        local_only(req)
        data=await small_json(req)
        async with self.lock:
            extra={}
            if op in ("pin-status", "pin-set", "pin-reset", "pin-disable"):
                if req.scope["query_string"]:
                    return error(400, "请求地址无效。")
                try:
                    result = await self.pins.control(op, data, self.access, req)
                    return JSONResponse(result, headers=HEADERS)
                except HTTPException as e:
                    return error(e.status_code, e.detail)
                except (OSError, ValueError, MemoryError):
                    return error(503, "无法保存固定码，请检查本地存储。")
            if op in ("networks","start"):
                try:
                    rows=await asyncio.to_thread(adapters)
                except Exception:
                    raise HTTPException(503,"无法读取物理网卡，请核对 Windows 网络连接。") from None
                if op=="networks":
                    extra["networks"]=[row.public() for row in rows]
                else:
                    adapter=next((r for r in rows if r.public()==data.get("adapter")),None)
                    if not adapter or data.get("trusted") is not True:
                        raise HTTPException(400,"请刷新网卡并确认这是可信家庭网络。")
                    extra["pin"]=await self.start(req.app,adapter)
            elif op=="stop":
                await self._stop()
            elif op=="status":
                pass
            elif not self.access or not self.access.active:
                raise HTTPException(409,"请重新开启手机访问。")
            elif op=="renew":
                extra["pin"]=await self.access.issue()
            elif op=="revoke":
                self.access.revoke(data.get("id"))
            elif op=="qr":
                import segno
                extra["image"]=segno.make_qr(self.access.url,error="m").png_data_uri(scale=7)
            else:
                raise HTTPException(404)
            return JSONResponse({**self.snapshot(),**extra},headers=HEADERS)


manager=Manager()

def practice_count(folder,version,hand=None):
    """Keep new daily activity separate from all historical browser grades."""
    from datetime import date
    from contextlib import closing
    import sqlite3
    path=folder/"device-practice.sqlite3"
    if hand is None and not path.exists():
        return 0
    if hand is not None:
        folder.mkdir(parents=True,exist_ok=True)
    day=date.today().isoformat()
    with closing(sqlite3.connect(path, timeout=4)) as db, db:
        if hand is not None:
            db.execute("CREATE TABLE IF NOT EXISTS daily(day TEXT, digest TEXT, PRIMARY KEY(day,digest))")
            digest=hashlib.sha256(f"{day}/{version}/{hand}".encode()).hexdigest()
            db.execute("INSERT OR IGNORE INTO daily VALUES (?,?)",(day,digest))
            db.execute("DELETE FROM daily WHERE day < ?",(day,))
        return db.execute("SELECT count(*) FROM daily WHERE day=?",(day,)).fetchone()[0]


async def practice(req,folder,version):
    if current.get() is None:
        local_only(req)
    data=await small_json(req)
    hand=data.get("hand")
    if hand is not None and (type(hand) is not int or abs(hand)>2**53-1):
        raise HTTPException(400,"无效练习编号。")
    enabled=bool(manager.access and manager.access.active)
    if not enabled and hand is not None:
        return JSONResponse(dict(enabled=False),headers=HEADERS)
    try:
        n=await asyncio.to_thread(practice_count,folder,version,hand)
    except Exception:
        raise HTTPException(503,"跨设备计数暂不可用。") from None
    return JSONResponse(dict(enabled=enabled,count=n),headers=HEADERS)
