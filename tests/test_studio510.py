"""Old clients can only normalize official links locally."""
import unittest
from unittest.mock import patch
import server
import majsoul_fetch


class LocalLinks(unittest.TestCase):
    def test_removed_http_paths_and_transport(self):
        self.assertFalse(any(r.path.endswith("studio_status") for r in server.app.routes if hasattr(r, "path")))
        self.assertFalse(hasattr(majsoul_fetch,"fetch_record"))
        self.assertFalse(hasattr(majsoul_fetch,"studio_status"))

    def test_no_forwarding(self):
        with patch("urllib.request.urlopen",side_effect=AssertionError("unexpected network")), patch.object(server,"_saved_match",return_value=None):
            for url in ("https://ninklang.tech/?paipu=bad","https://example.com/?paipu=bad"):
                with self.assertRaises(server.HTTPException):
                    server._import_remote_replay(url,"studio")
