"""Round-trip a synthetic blob under a unique test-only credential target."""
from pathlib import Path
import os
import subprocess
import sys
import unittest
from unittest.mock import patch
import uuid

import sync_vault as store


class Storage(unittest.TestCase):
    def test_malformed_is_never_logged(self):
        for a,p in [("a","0"*64),("a@example.org","fake-secret"),("a\0b@example.org","a"*64)]:
            with self.assertRaises(store.Unavailable) as error:
                store.Vault().save(a,p)
            self.assertNotIn("fake-secret",str(error.exception))

    @unittest.skipUnless(os.name=="nt","native Windows vault")
    def test_cross_process_and_forget(self):
        vault = store.Vault()
        vault.target = "MiaoYiShou/SyntheticTest/"+uuid.uuid4().hex
        self.assertFalse(vault.exists())
        try:
            vault.save("dummy@example.invalid","b"*64)
            self.assertTrue(vault.exists())
            code = """import sys
sys.path.insert(0,sys.argv[1])
import sync_vault
v=sync_vault.Vault()
v.target=sys.argv[2]
assert v.target.startswith('MiaoYiShou/SyntheticTest/')
assert v.load()==('dummy@example.invalid','b'*64)
"""
            subprocess.run([sys.executable,"-I","-B","-c",code,str(Path(store.__file__).parent),vault.target],
                           check=True,timeout=12)
            vault.save("dummy2@example.invalid","c"*64)
            self.assertTrue(vault.load()==("dummy2@example.invalid","c"*64))
        finally:
            vault.forget()
        self.assertIsNone(vault.load())
        vault.forget()
