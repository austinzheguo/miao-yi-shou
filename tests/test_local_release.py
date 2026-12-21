"""Local-only script publishing and chronological library behavior."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException

import server
import paipu_store as store

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "konten-dojo.user.js"
URL = "http://127.0.0.1:8765/konten-dojo.user.js"


class LocalReleaseTests(TestCase):
    def test_publish_tracks_app_version_and_never_downgrades(self):
        source = SCRIPT.read_text(encoding="utf8")
        self.assertIn("// @updateURL    " + URL, source)
        self.assertIn("// @downloadURL  " + URL, source)
        self.assertEqual(server._local_userscript(source, "5.6.0"), source)
        new = server._local_userscript(source, "99.0.0")
        self.assertIn("// @version      99.0.0.0", new)
        self.assertIn("const VERSION = '99.0.0.0';", new)
        self.assertEqual(server._local_userscript(new, "99.0.0"), new)
        with patch.object(server, "APP_VERSION", "99.0.0"):
            response = server.userscript_file()
        self.assertEqual(response.body.decode().replace("\r\n", "\n"), new)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_bad_sources_do_not_get_served(self):
        source = SCRIPT.read_text(encoding="utf8")
        for broken in (source.replace(URL, "https://example.org/app.user.js", 1),
                       source.replace("@downloadURL", "@disabled"),
                       source.replace("// ==/UserScript==", "// @updateURL https://example.org\n// ==/UserScript=="),
                       source.replace("const VERSION =", "const UNKNOWN =")):
            with self.assertRaises(HTTPException) as failure:
                server._local_userscript(broken, "5.7.0")
            self.assertEqual(failure.exception.status_code, 409)

    def test_order_preserves_match_time_even_after_late_import(self):
        linked = dict(uuid="match", start_time=1797078925)
        entries = [
            dict(id="missing", created_at=1797574412),
            dict(id="may", start_time=1779280606, created_at=1797532659),
            dict(id="wrong", converted=True, ms_uuid="different", linked_start=linked),
            dict(id="linked", converted=True, ms_uuid="match", linked_start=linked),
            dict(id="newer", start_time="1797518487000", created_at=1797529794),
            dict(id="local", category="puzzle", created_at=1797509627),
            dict(id="latest", start_time=1797526031, created_at=1797526040),
        ]
        with patch.object(store, "list_entries", return_value=entries.copy()):
            result = server.api_paipu_list()
        self.assertEqual([r["id"] for r in result["entries"]],
                         ["latest", "newer", "local", "linked", "may", "missing", "wrong"])
        self.assertNotIn("account_key", entries[3])
        self.assertNotIn("start_time", entries[3])
