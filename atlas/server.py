"""Loopback-only analysis, same origin. Handles no credentials, routes no orders."""

import csv
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .report import demo, encode, html
from .statement import LIMIT, reconcile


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
        if self.path != "/v1/reconcile":
            return self.send(404, {"error": "not found"})
        if (
            not self.valid_host()
            or self.headers.get("Origin")
            not in (None, "http://" + self.headers["Host"])
            or self.headers.get("Transfer-Encoding")
        ):
            return self.send(403, {"error": "origin blocked"})
        if self.headers.get_content_type() != "application/json":
            return self.send(415, {"error": "expected application/json"})
        try:
            if len(self.headers.get_all("Content-Length", [])) != 1:
                return self.send(400, {"error": "expected size"})
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 4 * LIMIT:
                return self.send(413, {"error": "file too large"})
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError("truncated request")
            files = json.loads(raw)
            if (
                not isinstance(files, dict)
                or set(files) != {"orders", "fills"}
                or not all(isinstance(s, str) for s in files.values())
            ):
                raise ValueError("expected orders and fills CSV strings")
            report = reconcile(files["orders"].encode(), files["fills"].encode())
        except (ValueError, csv.Error, RecursionError) as err:
            return self.send(422, {"error": str(err)[:180]})
        self.send(200, report)


def server(port):
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    http.page = html(demo(), True)
    return http
