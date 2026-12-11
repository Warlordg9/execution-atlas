"""Loopback-only analysis, same origin. Handles no credentials, routes no orders."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore

from .api import BODY_LIMIT, ROUTES, process
from .report import demo, encode, html


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def log_message(self, *args):
        pass

    def send(self, status, data):
        page = isinstance(data, bytes)
        out = data if page else encode(data).encode()
        self.send_response(status)
        self.send_header(
            "Content-Type", "text/html; charset=utf-8" if page else "application/json"
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def valid_host(self):
        return self.headers.get_all("Host") == [f"127.0.0.1:{self.server.server_port}"]

    def do_GET(self):
        if not self.valid_host():
            return self.send(403, {"error": "local clients only"})
        if self.path == "/":
            return self.send(200, self.server.page)
        if self.path == "/healthz":
            return self.send(200, {"status": "ok", "schema": "atlas.v1"})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if self.path not in ROUTES:
            return self.send(404, {"error": "not found"})
        if (
            not self.valid_host()
            or self.headers.get_all("Origin", [])
            not in ([], ["http://" + self.headers["Host"]])
            or "Transfer-Encoding" in self.headers
        ):
            return self.send(403, {"error": "origin blocked"})
        if (
            len(self.headers.get_all("Content-Type", [])) != 1
            or self.headers.get_content_type() != "application/json"
        ):
            return self.send(415, {"error": "expected application/json"})
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not lengths[0].isdecimal() or len(lengths[0]) > 9:
            return self.send(400, {"error": "expected size"})
        size = int(lengths[0])
        if not 0 < size <= BODY_LIMIT:
            return self.send(413, {"error": "file too large"})
        raw = self.rfile.read(size)
        if len(raw) != size:
            return self.send(400, {"error": "truncated request"})
        self.send(*process(self.path, raw))


class LocalServer(ThreadingHTTPServer):
    def __init__(self, *args):
        self.capacity = BoundedSemaphore(6)
        super().__init__(*args)

    def process_request(self, request, address):
        if not self.capacity.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.capacity.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.capacity.release()


def server(port):
    http = LocalServer(("127.0.0.1", port), Handler)
    http.page = html(demo(), True)
    return http
