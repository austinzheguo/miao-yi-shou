"""Keep bookmarks made on the former upgrade port working on the primary build."""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
from threading import Thread

HOST = "127.0.0.1"
PRIMARY = 8765
LEGACY = 8767
TARGET = f"http://{HOST}:{PRIMARY}/"


class _Redirect(BaseHTTPRequestHandler):
    timeout = 3

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/" or self.headers.get("Host") not in (
            f"{HOST}:{self.server.server_port}", f"localhost:{self.server.server_port}"
        ):
            self.send_error(404)
            return
        # No fragment on Location: the browser carries over #intake/... unchanged.
        self.send_response(302)
        self.send_header("Location", TARGET)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self):
        # Only the desktop launcher needs to reclaim the port for a real upgrade.
        if (self.path == "/" and self.headers.get("Host") == f"{HOST}:{self.server.server_port}"
                and self.headers.get("X-Miao-Claim-Port") == "8767" and not self.headers.get("Origin")):
            self.server.shutdown()
            self.server.server_close()
            self.send_response(204)
            self.end_headers()
            return
        self.do_GET()


class _LoopbackServer(ThreadingHTTPServer):
    allow_reuse_address = False
    allow_reuse_port = False


@contextmanager
def legacy_links(port, *, listen=LEGACY):
    if port != PRIMARY:
        yield None
        return
    try:
        server = _LoopbackServer((HOST, listen), _Redirect)
    except OSError:
        # A real older app or another program may already own this port.
        logging.info("旧版链接端口 %s 不可用，继续使用主端口。", listen)
        yield None
        return
    thread = Thread(target=server.serve_forever, args=(0.1,), name="replay-links", daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def release_for_upgrade(port):
    """Only called when the launcher has chosen the last fallback port."""
    conn = HTTPConnection(HOST, port, timeout=1.5)
    try:
        conn.request("HEAD", "/", headers={"X-Miao-Claim-Port": "8767"})
        conn.getresponse().close()
    except (OSError, HTTPException):
        pass
    finally:
        conn.close()
