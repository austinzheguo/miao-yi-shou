"""Run in the companion interpreter. No connection and no real account access."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import queue
import sys
import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sync_login as app


class Native(unittest.TestCase):
    def setUp(self):
        self.vault = MagicMock()
        self.vault.exists.return_value = False
        self.slot = app.RememberSlot()
        self.slot.waiting = True
        app.stop.clear()
        self.addCleanup(app.stop.clear)
        for k,v in dict(slot=self.slot,vault=self.vault,tell=MagicMock(),send=MagicMock(),
                        commands=queue.Queue()).items():
            p = patch.object(app,k,v)
            p.start()
            self.addCleanup(p.stop)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.plan = dict(room=12,limit=200,source="saved")

    def window(self,saved=False):
        self.vault.exists.return_value = saved
        return app.Login(self.root,self.plan)

    def submit(self,remember=True):
        view = self.window()
        view.email.insert(0,"dummy@example.invalid")
        view.password.insert(0,"fictional")
        view.remember.set(remember)
        view.agree.invoke()
        view.login()
        self.assertFalse(view.password.get() or view.email.get())
        self.vault.save.assert_not_called()
        self.assertIsNotNone(self.slot.value)
        self.slot.value.clear()

    def test_write_only_after_login_yields(self):
        self.submit()
        @asynccontextmanager
        async def connection(*args,**kwargs):
            self.vault.save.assert_not_called()
            yield None
        app.commands.put(dict(ids=[]))
        with patch.object(app,"connected",connection):
            asyncio.run(app.run(self.plan))
        self.vault.save.assert_called_once()
        self.assertIsNone(self.slot.pending)
        self.assertNotIn("dummy",str(app.send.call_args_list))

    def test_wrong_identity_or_cancel_does_not_save(self):
        self.submit()
        @asynccontextmanager
        async def rejected(*args,**kwargs):
            raise app.Stop("账号未通过校验")
            yield
        with patch.object(app,"connected",rejected):
            app.work(self.plan)
        self.assertIsNone(self.slot.pending)
        self.vault.save.assert_not_called()
        self.slot.waiting = True
        self.submit()
        app.stop.set()
        self.slot.verified()
        self.vault.save.assert_not_called()

    def test_default_off_and_unavailable(self):
        self.submit(False)
        self.slot.verified()
        self.vault.save.assert_not_called()
        self.vault.exists.side_effect = app.Unavailable()
        view = self.window()
        self.assertFalse(view.enabled)
        self.assertEqual(view.keep.cget("state"),"disabled")

    def test_saved_login_always_needs_new_confirmation(self):
        view = self.window(True)
        self.vault.load.return_value = ("dummy@example.invalid","a"*64)
        self.assertTrue(view.reuse.get())
        view.login()
        self.vault.load.assert_not_called()
        self.assertFalse(view.email.get() or view.password.get())
        self.assertEqual(view.password.cget("state"),"disabled")
        view.agree.invoke()
        view.login()
        self.assertTrue(self.slot.value.proof=="a"*64)
        self.assertFalse(self.slot.pending)
        self.vault.save.assert_not_called()
        self.assertFalse(view.confirm.get())
        self.assertNotIn("dummy",str(app.send.call_args_list))

    def test_forget_and_missing_restore(self):
        view = self.window(True)
        view.agree.invoke()
        self.vault.load.return_value = None
        view.login()
        self.assertFalse(view.reuse.get() or view.confirm.get())
        self.assertTrue(self.slot.waiting)
        with patch("tkinter.messagebox.askyesno",return_value=True):
            view.forget()
        self.vault.forget.assert_called_once()
        self.assertFalse(view.saved)
        self.assertEqual(view.password.cget("state"),"normal")


if __name__=="__main__":
    unittest.main()
