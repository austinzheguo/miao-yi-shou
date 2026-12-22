"""No internet, GPU, account or private records needed for installer regression tests."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import install_miai as installer
import install_windows as setup
import miai_files

ROOT = Path(__file__).resolve().parents[1]


class ModelInstall(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.target = Path(self.temp) / "喵之一手 模型"
        self.payload = {name: name.encode() for name in installer.FILES}
        hashes = {k: hashlib.sha256(v).hexdigest() for k, v in self.payload.items()}
        self.enterContext(patch.dict(installer.FILES, hashes))
        self.enterContext(patch.dict(installer.CHECKSUMS,
                                     {k: hashes[k] for k in installer.CHECKSUMS}))
        self.fetch = self.enterContext(patch.object(installer, "download", side_effect=self.fake_download))

    def fake_download(self, path, digest):
        if path.name == installer.ZIP:
            with ZipFile(path, "w") as archive:
                for name, data in self.payload.items():
                    archive.writestr(f"{installer.ZIP[:-4]}/{name}", data)
                archive.writestr("../unrelated", b"unused")
        else:
            path.write_bytes(self.payload[path.name])

    def test_install_recheck_and_resume(self):
        installer.install(self.target)
        self.assertEqual(self.fetch.call_count, 3)
        self.assertEqual(set(p.name for p in self.target.iterdir()), set(self.payload))
        installer.check(self.target)
        self.fetch.reset_mock()
        installer.install(self.target)
        self.fetch.assert_not_called()
        (self.target / installer.WEIGHT).unlink()
        installer.install(self.target)
        self.fetch.assert_called_once()
        self.assertEqual(self.fetch.call_args.args[0].name, installer.WEIGHT)

    def test_never_overwrite_user_files(self):
        self.target.mkdir()
        file = self.target / "mikiri.json"
        file.write_bytes(b"local")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            installer.install(self.target)
        self.fetch.assert_not_called()
        self.assertEqual(file.read_bytes(), b"local")

    def test_failed_integrity_check_publishes_nothing(self):
        self.payload["libmikiri_c.dll"] = b"invalid"
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            installer.install(self.target)
        self.assertFalse(list(self.target.iterdir()))

    def test_interrupted_download_can_retry(self):
        self.fetch.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            installer.install(self.target)
        self.assertFalse(list(self.target.iterdir()))
        self.fetch.side_effect = self.fake_download
        installer.install(self.target)
        installer.check(self.target)

    def test_check_missing_files_remains_offline(self):
        with self.assertRaisesRegex(ValueError, "safetensors"):
            installer.check(self.target)
        self.fetch.assert_not_called()


class PublicSetup(unittest.TestCase):
    def test_cuda_package_selection(self):
        for version, ok in [("2.11.0+cu128", True), ("2.11.0+cpu", False),
                            ("2.11.0", False), ("2.12.0+cu128", False)]:
            with self.subTest(version=version), patch.object(setup.metadata, "version", return_value=version):
                self.assertEqual(setup.cuda_package(), ok)

    def test_shared_manifest_and_demo(self):
        self.assertEqual(miai_files.WEIGHT, "riichi-4p-2612.safetensors")
        self.assertEqual(set(miai_files.CHECKSUMS),
                         {miai_files.WEIGHT, "mikiri-cli.exe", "libmikiri_c.dll", "mikiri.json"})
        sample = json.loads((ROOT / "docs/examples/east-1-turn-9.json").read_bytes())
        self.assertTrue(sample["blind"])
        self.assertEqual(sample["requested_num_choices"], 4)
        self.assertEqual(sample["replay"]["game_mode"], "4p-red-half")
        self.assertNotIn("hidden_hands", sample)
        self.assertNotIn("mortal_options", sample)
