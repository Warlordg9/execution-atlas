"""Single-tenant private WSGI endpoint. Never proxy untrusted users directly."""

import argparse
import hmac
import json
import re
import sys
import time
import uuid
from collections import Counter
from http import HTTPStatus
from pathlib import Path
from threading import Lock

from . import __version__
from .api import BODY_LIMIT, ROUTES, process
from .batch import load
from .pilot import evaluate
from .report import ROOT, encode

PATHS = (*ROUTES, "/livez", "/readyz", "/metrics")


def token_from(path):
    with path.open("rb") as f:
        token = f.read(67)
    if not re.fullmatch(rb"[0-9a-f]{64}(?:\r?\n)?", token):
        raise ValueError("token file must contain 64 lowercase hex characters")
    return token.rstrip()


def self_test():
    sample = evaluate(**load(ROOT / "examples"))
    return sample["acceptance"]["verdict"] == "PASS" and [
        c["base"]["cost"] for c in sample["groups"][0]["cases"]
    ] == [15300000, 2620000]


class Gateway:
    def __init__(self, token_path):
        self.auth = b"Bearer " + token_from(token_path)
        if not self_test():
            raise RuntimeError("accounting self-test failed")
        self.lock = Lock()
        self.statuses = Counter()
        self.elapsed = 0

    def metrics(self):
        with self.lock:
            lines = ["# TYPE atlas_requests_total counter"]
            for status, n in sorted(self.statuses.items()):
                lines.append(f'atlas_requests_total{{status="{status}"}} {n}')
            lines += [
                "# TYPE atlas_request_seconds_total counter",
                f"atlas_request_seconds_total {self.elapsed / 1e9:.6f}",
            ]
        return ("\n".join(lines) + "\n").encode()

    def route(self, env, path):
        method = env["REQUEST_METHOD"]
        if path == "/livez" and method == "GET":
            return 200, {"status": "ok"}
        if path == "/readyz" and method == "GET":
            return (
                (200, {"status": "ready"})
                if self_test()
                else (503, {"status": "unavailable"})
            )
        auth = env.get("HTTP_AUTHORIZATION", "").encode()
        if not hmac.compare_digest(self.auth, auth):
            return 401, {"error": "authorization required"}
        if env.get("HTTP_ORIGIN") or env.get("QUERY_STRING"):
            return 403, {"error": "service clients only, no query parameters"}
        if path == "/metrics" and method == "GET":
            return 200, self.metrics()
        if path not in ROUTES:
            return 404, {"error": "unknown route"}
        if method != "POST":
            return 405, {"error": "POST required"}
        if env.get("CONTENT_TYPE", "").split(";")[
            0
        ].strip().lower() != "application/json" or env.get("HTTP_CONTENT_ENCODING"):
            return 415, {"error": "expected uncompressed application/json"}
        size = env.get("CONTENT_LENGTH", "")
        if not re.fullmatch("[0-9]{1,9}", size):
            return 411, {"error": "size required"}
        size = int(size)
        if size < 1 or size > BODY_LIMIT:
            return 413, {"error": "invalid size"}
        raw = env["wsgi.input"].read(size)
        if len(raw) != size:
            return 400, {"error": "truncated request"}
        return process(path, raw)

    def __call__(self, env, start_response):
        begin = time.monotonic_ns()
        request_id = uuid.uuid4().hex
        path = env.get("PATH_INFO", "")
        mime = "application/json"
        try:
            code, data = self.route(env, path)
            if isinstance(data, bytes):
                body = data
                mime = "text/plain; version=0.0.4; charset=utf-8"
            else:
                body = encode(data).encode()
        except Exception:
            # Do not log exception text, URLs, credentials or customer rows.
            code, body = 500, b'{"error":"service failure"}\n'
        duration = time.monotonic_ns() - begin
        with self.lock:
            self.statuses[code] += 1
            self.elapsed += duration
        if path not in ("/livez", "/readyz", "/metrics") or code >= 400:
            print(
                json.dumps(
                    dict(
                        time_unix=int(time.time()),
                        version=__version__,
                        request_id=request_id,
                        route=path if path in PATHS else "unknown",
                        status=code,
                        elapsed_ms=round(duration / 1e6, 2),
                    )
                ),
                file=sys.stderr,
                flush=True,
            )
        headers = [
            ("Content-Type", mime),
            ("Content-Length", str(len(body))),
            ("X-Request-ID", request_id),
            ("X-Content-Type-Options", "nosniff"),
            ("Cache-Control", "no-store"),
        ]
        if code == 401:
            headers.append(("WWW-Authenticate", "Bearer"))
        if code == 405:
            headers.append(("Allow", "POST"))
        start_response(f"{code} {HTTPStatus(code).phrase}", headers)
        return [body]


def main():
    from waitress import serve

    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--host", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8092)
    args = parser.parse_args()
    serve(
        Gateway(args.token_file),
        host=args.host,
        port=args.port,
        threads=2,
        ident="Atlas",
        connection_limit=16,
        channel_timeout=30,
        cleanup_interval=5,
        max_request_header_size=16384,
        max_request_body_size=BODY_LIMIT + 1,
        inbuf_overflow=BODY_LIMIT + 1,
        outbuf_overflow=1024**2,
        expose_tracebacks=False,
        clear_untrusted_proxy_headers=True,
        log_socket_errors=False,
    )


if __name__ == "__main__":
    main()
