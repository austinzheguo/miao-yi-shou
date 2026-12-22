"""Exercise the real launcher and the index handshake without opening a browser."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import venv

import server


class DesktopStartTests(unittest.TestCase):
    def probe(self, body, headers, status=200):
        with patch("http.client.HTTPConnection") as connect:
            reply = connect.return_value.getresponse.return_value
            reply.status = status
            reply.getheader.side_effect = headers.get
            reply.read.side_effect = lambda n: body[:n]
            return server._local_version(8765)

    def test_watercolor_requires_37_local_files(self):
        marker = b'<meta name="watercolor-v5"'
        with tempfile.TemporaryDirectory() as temp, patch.object(server, "STATIC_DIR", temp):
            base = Path(temp)
            (base / "index.html").write_text("<head></head>", encoding="utf8")
            self.assertNotIn(marker, server.index().body)
            tiles = base / "tiles" / "watercolor-v5"
            tiles.mkdir(parents=True)
            for suit in "mps":
                for i in range(10):
                    (tiles / f"{i}{suit}.png").touch()
            for i in range(1, 7):
                (tiles / f"{i}z.png").touch()
            (tiles / "-1.png").touch()
            self.assertNotIn(marker, server.index().body)
            (tiles / "7z.png").touch()
            self.assertIn(marker, server.index().body)

    def test_running_version_is_independent_of_page_title(self):
        home = server.index()
        self.assertEqual(self.probe(home.body, home.headers), server.APP_VERSION)
        self.assertEqual(self.probe(b"<title>New UI</title>", home.headers), server.APP_VERSION)
        self.assertIsNone(self.probe(home.body, home.headers, 503))
        older = {server.DESKTOP_VERSION_HEADER: "5.9.9"}
        self.assertEqual(self.probe(home.body, older), "5.9.9")

    def test_pre_header_service_with_new_or_old_homepage(self):
        self.assertEqual(self.probe(server.index().body, {}), server.APP_VERSION)
        label = '<span id="brandVer">v5.9.1</span>'
        for title in ("喵之一手", "喵之一手 · Miai C"):
            self.assertEqual(self.probe(f"<title>{title}</title>{label}".encode(), {}), "5.9.1")
        self.assertIsNone(self.probe(label.encode(), {}))

    @unittest.skipUnless(os.name == "nt", "Windows desktop shortcut")
    def test_cmd_launch_in_chinese_folder_with_both_line_endings(self):
        name = "启动喵之一手.bat"
        source = (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf8")
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "喵之一手 测试（运行版）"
            folder.mkdir()
            venv.EnvBuilder(with_pip=False).create(folder / ".venv")
            (folder / "server.py").write_text(
                'import sys\nassert sys.argv[1:] == ["--open"]\nprint("startup-ok")\n',
                encoding="ascii",
            )
            for ending in ("\r\n", "\n"):
                with self.subTest(ending=ending):
                    (folder / name).write_text(source, encoding="utf8", newline=ending)
                    result = subprocess.run(
                        [os.environ["COMSPEC"], "/d", "/c", name], cwd=folder,
                        capture_output=True, stdin=subprocess.DEVNULL, timeout=15,
                    )
                    self.assertEqual(result.returncode, 0, result)
                    self.assertIn(b"startup-ok", result.stdout)
                    self.assertFalse(result.stderr, result)
