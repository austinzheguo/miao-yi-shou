"""Check the public source defaults with no private settings or game records."""
import os
import runpy
import unittest
from unittest.mock import patch

import account_sync
from player_profile import account_id


class LocalProfile(unittest.TestCase):
    def test_invalid_id_cannot_enable_sync(self):
        for value in ("", "0", "-7", " 17", "１２", "0001", "4294967296", "1.0", "10\n"):
            with self.subTest(value=value):
                self.assertEqual(account_id(value), 0)
        with patch.object(account_sync, "OWNER", 0), patch.object(account_sync.Path, "is_file", return_value=True):
            self.assertFalse(account_sync.available())

    def test_default_and_configured_profile(self):
        with patch.dict(os.environ, {}, clear=True):
            profile = runpy.run_module("player_profile")
            self.assertEqual((profile["OWNER"], profile["PLAYER"]), (0, "本机玩家"))
            os.environ.update(MIAO_ACCOUNT_ID="10001", MIAO_NICKNAME="  测试  ")
            profile = runpy.run_module("player_profile")
            self.assertEqual((profile["OWNER"], profile["PLAYER"]), (10001, "测试"))
