"""Single user-initiated login. Only replay bytes and non-secret progress use the pipe."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

HERE = Path(__file__).resolve().parent
CLIENT = HERE.parent / "玉南批量补谱"
sys.path[:0] = [str(CLIENT), str(HERE)]
from sync_catalog import Invalid, LIMITS, OWNER, ROOMS, UUID, game_row, merge

if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    # Keep third party output (if any) out of the framed protocol.
    wire = sys.stdout.buffer
    sys.stdout = sys.stderr

from cn_client import Credentials, LoginSlot, Stop, connected
from main import form_error
from batch import MIN_INTERVAL
from sync_vault import Vault, Unavailable

stop = threading.Event()
commands = queue.Queue()
messages = queue.Queue()
vault = Vault()


class RememberSlot(LoginSlot):
    """Never save a failed login. Retain a proof only until verified or cancelled."""
    pending = None

    def offer(self, creds, remember=False):
        self.pending = (creds.account,creds.proof) if remember else None
        if not self.submit(creds):
            self.pending = None
            return False
        return True

    def restore(self):
        pair = vault.load()
        if pair is None:
            raise Unavailable()
        creds = Credentials.__new__(Credentials)
        creds.account, creds.proof = pair
        return self.offer(creds)

    def verified(self):
        pair, self.pending = self.pending, None
        if pair and not stop.is_set():
            try:
                vault.save(*pair)
            except (Unavailable,OSError,UnicodeError):
                tell("登录成功，本机未能记住登录。继续本次同步。")
            else:
                tell("登录已保存在本机 Windows 凭据管理器中。")

    def clear(self):
        super().clear()
        self.pending = None


slot = RememberSlot()


def send(kind, raw=b"", **fields):
    wire.write(json.dumps(dict(kind=kind, **fields), separators=(",", ":")).encode("ascii") + b"\n")
    if raw:
        wire.write(raw)
    wire.flush()


def tell(message):
    if slot.waiting:
        message = "线路已连通，请在两分钟内确认本次登录。"
    messages.put(message)
    send("status", message=message)


def read_commands():
    try:
        pending = b""
        while True:
            part = os.read(0, 65536)
            if not part:
                return
            pending += part
            if len(pending) > 2**21:
                return
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                msg = json.loads(line)
                if msg.get("stop"):
                    return
                commands.put(msg)
    finally:
        stop.set()


def check():
    if stop.is_set():
        raise Stop("已取消本次同步。")


async def delay(seconds):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        check()
        await asyncio.sleep(.15)


async def history(fetch, room, limit, notify=tell, sleep=delay, anchor=None):
    rows, seen = [], set()
    offset = 0
    previous = None
    while True:
        check()
        notify(f"读取段位场清单 · 已核对 {offset} 场，匹配 {len(rows)} 场{ROOMS[room]}")
        page = await fetch.ranked_page(offset)
        games = page.record_list
        if not games:
            if offset < page.total_count or offset == 0:
                raise Stop("服务器未返回可核对的段位场清单。可用「按本机清单补谱」处理已知场次。")
            break
        if len(games) > 20 or offset >= 30000:
            raise Stop("历史清单分页异常，请缩小范围。")
        before = len(seen)
        for game in games:
            if not game.uuid or previous is not None and game.start_time > previous:
                raise Stop("历史清单顺序异常，未更新本机清单。")
            previous = game.start_time
            seen.add(game.uuid)
            item = game_row(game, room)
            if item:
                rows.append(item)
        if len(seen) == before:
            raise Stop("服务器重复返回相同分页，未继续发送请求。")
        offset += len(games)
        rows = merge(rows)
        if (limit and (len(rows) >= limit or anchor in rows)) or page.total_count and offset >= page.total_count:
            break
        await sleep(1.1)
    return rows[:limit or None]


async def run(plan):
    room, limit = plan["room"], plan["limit"]
    if room not in ROOMS or limit not in LIMITS or plan["source"] not in ("server", "saved"):
        raise Stop("请返回喵之一手重新选择同步范围。")
    async with connected(slot, tell, stop.is_set, room=room) as fetch:
        # connected yields only after the owner, idle status and login have
        # all been verified. A rejection, wrong account or active game cannot save.
        check()
        slot.verified()
        rows = await history(fetch, room, limit, anchor=plan.get("anchor")) if plan["source"] == "server" else []
        check()
        send("history", rows=rows)
        deadline = time.monotonic() + 120
        while commands.empty():
            if time.monotonic() >= deadline:
                raise Stop("核对本机目录超时，请稍后重试。")
            await delay(.1)
        keys = commands.get_nowait()["ids"]
        if (not isinstance(keys, list) or len(set(keys)) != len(keys)
                or any(not UUID.fullmatch(k) for k in keys) or limit and len(keys) > limit
                or plan["source"] == "server" and not set(keys) <= (
                    {r["uuid"] for r in rows} | set(plan.get("known", [])))):
            raise Stop("本机待补清单未通过核对。")
        for i, key in enumerate(keys, 1):
            if i > 1:
                await delay(MIN_INTERVAL)
            check()
            tell(f"正在取回{ROOMS[room]}原谱 · 第 {i} / {len(keys)} 场")
            from sync_rules import sync_bytes
            raw = sync_bytes(await fetch(key))
            send("replay", raw, uuid=key, size=len(raw))
        check()


def work(plan):
    try:
        asyncio.run(run(plan))
        send("done")
    except (Stop, Invalid) as exc:
        send("paused" if stop.is_set() else "error", message=str(exc))
    except Exception:
        send("error", message="线路、牌谱格式或服务响应异常，已断开。没有自动重试。")
    finally:
        slot.clear()
        messages.put(None)


class Login:
    def __init__(self, root, plan, *, testing=False):
        self.root = root
        self.cancelled = False
        root.title("喵之一手  ·  雀魂登录  ·  国际中文服")
        root.configure(bg="#112532")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.cancel)
        root.report_callback_exception = lambda *args: self.cancel()
        self.confirm = tk.BooleanVar(root, False)
        self.submitted = False
        self.enabled = not testing
        try:
            self.saved = self.enabled and vault.exists()
        except (Unavailable,OSError):
            self.saved = self.enabled = False
        self.reuse = tk.BooleanVar(root, self.saved)
        self.remember = tk.BooleanVar(root, False)
        self.info = tk.StringVar(root, "正在检查国际中文服线路，暂时无需填写。")
        font = "Microsoft YaHei UI"
        box = tk.Frame(root, bg="#112532", padx=24, pady=20)
        box.pack(fill="both", expand=True)

        def label(text, size=10, color="#ccdde5", bold=False, **kw):
            widget = tk.Label(box, text=text, fg=color, bg="#112532", justify="left",
                              anchor="w", font=(font, size, "bold" if bold else "normal"), **kw)
            widget.pack(fill="x", pady=(0, 7))
            return widget

        limit = "可读取的全部" if not plan["limit"] else "最近 "+str(plan["limit"])+" 场"
        label("本机玩家    /    "+ROOMS[plan["room"]]+"    /    "+limit, 15, "#ffe0a0", True)
        source = "读取雀魂段位场清单并自动补缺" if plan["source"] == "server" else "仅按本机清单取回缺少的原谱"
        label("国际中文服   ·   "+source+"   ·   本机 Miai C 复盘", color="#8fddcb")
        ttk.Separator(box).pack(fill="x", pady=(4, 10))
        label("使用网页版绑定邮箱和雀魂密码。同步结束后自动断开。\n独立登录可能使其他客户端下线。非官方取谱有账号受限风险。", color="#ffc69f")

        def option(parent, text, var, action):
            return tk.Checkbutton(parent,text=text,variable=var,command=action,bg="#112532",
                fg="#a4e5d4",selectcolor="#112532",activebackground="#112532",activeforeground="white",
                font=(font,10),disabledforeground="#90aab6")

        self.saved_row = tk.Frame(box,bg="#112532")
        if self.saved:
            self.saved_row.pack(fill="x",pady=(0,8))
        self.reuse_check = option(self.saved_row,"使用本机已保存的登录",self.reuse,self.switch)
        self.reuse_check.pack(side="left")
        self.forget_btn = tk.Button(self.saved_row,text="忘记登录",command=self.forget,
                font=(font,10),fg="#ffe0a0",bg="#294757",relief="flat",padx=10,pady=4)
        self.forget_btn.pack(side="right")

        def field(title, secret):
            label(title, 10, "#e9f5f7", True)
            e = tk.Entry(box, font=(font, 12), bd=0, relief="flat", show="●" if secret else "",
                         exportselection=False, width=40, state="disabled", disabledbackground="#b5c6cb")
            e.pack(fill="x", ipady=5, pady=(0, 10))
            if secret:
                for seq in ("<<Copy>>", "<<Cut>>", "<Button-2>"):
                    e.bind(seq, lambda _: "break")
            return e

        self.email = field("绑定邮箱", False)
        self.password = field("雀魂密码", True)
        self.keep = option(box,"记住登录（仅限这台电脑的当前 Windows 用户）",self.remember,None)
        self.keep.pack(anchor="w")
        label("保存邮箱和可用于登录的凭据，其他使用此 Windows 用户的程序可能读取。\n请仅在个人电脑上启用。下次仍需确认对局已结束。" if self.enabled else
              "本机凭据管理器不可用，本次仅支持手动登录。",size=9,color="#a9c0ca")
        self.agree = tk.Checkbutton(box, variable=self.confirm, bg="#112532", fg="#eef6fb",
                                    selectcolor="#112532", activebackground="#112532", activeforeground="white",
                                    font=(font, 10), text="我已结束对局，同意本次登录，取谱期间不会重登或开局",
                                    state="disabled", disabledforeground="#90aab6", command=self.controls)
        self.agree.pack(anchor="w", pady=(0, 8))
        label("", color="#9fe4cd", bold=True, textvariable=self.info, height=3, wraplength=460)
        self.submit = tk.Button(box, text="登录并同步", command=self.login, font=(font, 11, "bold"),
                                fg="#112532", bg="#f8d594", relief="flat", padx=22, pady=6, state="disabled")
        self.submit.pack(side="left")
        tk.Button(box, text="取消本次同步", command=self.cancel, font=(font, 10), fg="#e5eff3",
                  bg="#294757", relief="flat", padx=16, pady=7).pack(side="right")
        root.bind("<Return>", lambda _: self.login())
        self.controls()
        root.update_idletasks()
        w, h = max(530, root.winfo_reqwidth()+4), root.winfo_reqheight()+4
        root.geometry(f"{w}x{h}+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h)//2-18)}")

    def switch(self):
        self.clear()
        self.info.set("已选择本机登录，确认对局已结束后即可同步。" if self.reuse.get() else
                      "本次手动输入。勾选记住登录后，验证成功才替换原凭据。")

    def forget(self):
        if self.submitted:
            return
        from tkinter import messagebox
        if not messagebox.askyesno("忘记登录","从本机移除喵之一手保存的登录？牌谱和训练记录会保留。",
                                   parent=self.root,default="no"):
            return
        try:
            vault.forget()
        except (Unavailable,OSError):
            self.info.set("未能删除。请打开 Windows 凭据管理器，移除喵之一手的 MiaoYiShou 凭据。")
            return
        self.saved = False
        self.reuse.set(False)
        self.saved_row.pack_forget()
        self.clear()
        self.info.set("已忘记登录。可以取消同步或重新输入。")

    def controls(self):
        ready = slot.waiting and not stop.is_set()
        reuse = self.saved and self.reuse.get()
        for field in (self.email, self.password):
            field.configure(state="normal" if ready and not reuse else "disabled")
        self.keep.configure(state="normal" if self.enabled and not reuse and not self.submitted else "disabled")
        for btn in (self.reuse_check,self.forget_btn):
            btn.configure(state="normal" if not self.submitted else "disabled")
        self.agree.configure(state="normal" if ready else "disabled")
        self.submit.configure(state="normal" if ready and self.confirm.get() else "disabled",
                              text="确认并同步" if reuse else "登录并同步")

    def clear(self):
        for e in (self.email, self.password):
            e.configure(state="normal")
            e.delete(0, "end")
        self.confirm.set(False)
        self.remember.set(False)
        self.controls()

    def login(self):
        if not slot.waiting or stop.is_set() or not self.confirm.get():
            return
        if self.saved and self.reuse.get():
            try:
                submitted = slot.restore()
            except (Unavailable,OSError):
                self.reuse.set(False)
                self.clear()
                self.info.set("保存的登录不可用，请手动输入。勾选记住登录即可在验证后更新。")
                return
        else:
            error = form_error(self.email.get(), self.password.get())
            if error:
                self.info.set(error.replace("尚未联网。", "尚未提交登录。"))
                return
            submitted = slot.offer(Credentials(self.email.get(), self.password.get()),
                                   self.enabled and self.remember.get())
        self.submitted = submitted
        self.clear()
        self.info.set("正在核实本人身份和对局状态。" if submitted else "线路已失效，请返回同步页。")

    def cancel(self):
        stop.set()
        self.cancelled = True
        self.clear()
        self.info.set("正在安全断开，请稍候…")

    def tick(self):
        if stop.is_set() and not self.cancelled:
            self.cancel()
        while not messages.empty():
            msg = messages.get_nowait()
            if msg is None:
                self.clear()
                self.root.destroy()
                return
            if not self.cancelled:
                self.info.set(msg)
                self.controls()
                if slot.waiting:
                    (self.agree if self.reuse.get() else self.email).focus_set()
                    self.root.lift()
        self.root.after(130, self.tick)


def launch():
    import msvcrt
    import cn_client
    if cn_client.OWNER != OWNER:
        raise Stop("本机账号配置不一致。")
    if sys.argv[1:] == ["--self-test"]:
        root = tk.Tk()
        root.withdraw()
        login = Login(root, dict(room=12, limit=200, source="server"), testing=True)
        assert login.password.cget("show") and login.submit.cget("state") == "disabled"
        root.destroy()
        send("done")
        return
    if len(sys.argv) != 1:
        return
    threading.Thread(target=read_commands, daemon=True).start()
    plan = commands.get(timeout=10)
    with (CLIENT/"window.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Stop("已有另一个本机取谱窗口，请先结束那次任务。") from None
        root = tk.Tk()
        login = Login(root, plan)
        root.after(100, login.tick)
        threading.Thread(target=work, args=(plan,), daemon=False).start()
        root.mainloop()


if __name__ == "__main__":
    try:
        launch()
    except Stop as exc:
        send("error", message=str(exc))
    except Exception:
        send("error", message="未能打开本机登录窗口，请检查玉南批量补谱组件。")
