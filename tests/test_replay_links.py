"""Exercise the legacy bookmark shim on temporary loopback ports only."""
import http.client
import socket
import unittest
from contextlib import closing

from replay_links import HOST, LEGACY, PRIMARY, TARGET, legacy_links, release_for_upgrade


def request(port, method="GET", path="/", headers=None):
    with closing(http.client.HTTPConnection(HOST, port, timeout=3)) as conn:
        conn.request(method, path, headers=headers or {})
        reply = conn.getresponse()
        return reply.status, reply.headers, reply.read()


class LegacyBookmarks(unittest.TestCase):
    def test_redirect_has_no_fragment_and_cannot_be_cached(self):
        with legacy_links(PRIMARY, listen=0) as srv:
            for method in ("GET", "HEAD"):
                code, headers, body = request(srv.server_port, method)
                self.assertEqual(code, 302)
                self.assertEqual(headers["Location"], "http://127.0.0.1:8765/")
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertEqual(body, b"")
        self.assertEqual(srv.fileno(), -1)

    def test_no_api_or_arbitrary_destination(self):
        with legacy_links(PRIMARY, listen=0) as srv:
            for method, path, headers in (
                ("GET", "/api/state", {}),
                ("GET", "/?next=https://example.org", {}),
                ("GET", "/", {"Host":"example.org"}),
                ("POST", "/", {}),
            ):
                status, fields, _ = request(srv.server_port, method, path, headers)
                self.assertGreaterEqual(status, 400)
                self.assertNotIn("Location", fields)

    def test_does_not_take_real_port_or_redirect_to_itself(self):
        for p in (8766, LEGACY):
            with legacy_links(p, listen=0) as srv:
                self.assertIsNone(srv)
        with socket.socket() as occupied:
            occupied.bind((HOST,0))
            occupied.listen()
            with legacy_links(PRIMARY, listen=occupied.getsockname()[1]) as srv:
                self.assertIsNone(srv)
            self.assertGreaterEqual(occupied.fileno(),0)

    def test_future_upgrade_can_reclaim_the_listener(self):
        with legacy_links(PRIMARY, listen=0) as srv:
            port = srv.server_port
            status, fields, _ = request(port, "HEAD", headers={
                "Origin":"https://example.org", "X-Miao-Claim-Port":"8767"})
            self.assertEqual((status, fields["Location"]), (302, TARGET))
            release_for_upgrade(port)
            self.assertEqual(srv.fileno(), -1)
            with socket.socket() as successor:
                successor.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                successor.bind((HOST,port))
                successor.listen()
