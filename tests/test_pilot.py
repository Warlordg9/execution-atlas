import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from atlas.api import process
from atlas.batch import load, run
from atlas.gateway import Gateway, token_from
from atlas.imports import timestamp
from atlas.pilot import evaluate
from atlas.report import ROOT

SAMPLE = ROOT / "examples"
ONE = SAMPLE / "pilot/day-1"
TWO = SAMPLE / "pilot/day-2"


def with_changes(*pairs):
    files = load(SAMPLE)
    for a, b in pairs:
        files["control"] = files["control"].replace(a.encode(), b.encode())
    return evaluate(**files)["acceptance"]


class Pilot(unittest.TestCase):
    def test_two_days(self):
        for folder, cost in [(ONE, 15300000), (TWO, 2300000)]:
            data = evaluate(**load(folder))
            self.assertEqual(data["acceptance"]["verdict"], "PASS")
            self.assertEqual(data["groups"][0]["cases"][0]["base"]["cost"], cost)
        self.assertEqual(load(ONE)["mapping"], load(TWO)["mapping"])
        self.assertEqual(timestamp("2026-03-10T01:00:00+03:00"), "2026-03-09T22:00:00Z")
        self.assertRaises(ValueError, timestamp, "2026-03-10T08:03:00")
        self.assertRaises(ValueError, timestamp, "2026-03-10T08:03:00+15:00")

    def test_control_tolerance(self):
        self.assertEqual(with_changes(("11.8", "11.81"))["verdict"], "PASS")
        a = with_changes(("11.8", "11.810001"))
        self.assertEqual(a["verdict"], "REVIEW")
        self.assertEqual(
            [x[:3] for x in a["differences"]],
            [["order", "M01", "cost"], ["currency", "RUB", "cost"]],
        )
        a = with_changes(("11.8", "11.806"), (",3,12\n", ",3,12.006\n"))
        self.assertEqual(
            [x[:3] for x in a["differences"]], [["currency", "RUB", "cost"]]
        )

    def test_no_netting(self):
        a = with_changes(("11.8", "11.9"), (",3,12\n", ",3,11.9\n"))
        self.assertEqual([x[1] for x in a["differences"]], ["M01", "M02"])
        a = with_changes(("11.8", "11.9"), ("1.62", "1.52"))
        self.assertEqual(
            [x[1] for x in a["differences"]], ["E01", "M01", "RUB", "USDC"]
        )

    def test_scope_and_quantities(self):
        for item in [
            ("M01", "Other"),
            ("USDC", "USD"),
            ("FULL", "PARTIAL"),
            ("100,2", "99,2"),
            ("100,2", "100,1"),
            ("30008.8", "30009"),
        ]:
            with self.subTest(item=item):
                self.assertEqual(with_changes(item)["verdict"], "REVIEW")
        for item in [
            ("M01", "M02"),
            ("FULL", "WRONG"),
            ("11.8", "NaN"),
            ("11.8", "1e10"),
        ]:
            self.assertRaises(ValueError, with_changes, item)

    def test_strict_mapping(self):
        for field, a, b in [
            ("orders", "300,05", "300.05"),
            ("orders", "Инструмент", "Штук"),
            ("orders", "Покупка", "Buy"),
            ("mapping", '"Штук"', '"Заявка"'),
            ("mapping", '"delimiter":', '"delimiter":",","delimiter":'),
        ]:
            files = load(ONE)
            files[field] = files[field].replace(a.encode(), b.encode())
            self.assertRaises(ValueError, evaluate, **files)

    def test_replay_and_privacy(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name) / "out"
            a = run(ONE, folder)
            self.assertEqual(a, run(ONE, folder, True, a["manifest_sha256"]))
            self.assertRaises(ValueError, run, ONE, folder, True, "0" * 64)
            with self.assertRaises(FileExistsError):
                run(TWO, folder)
            self.assertRaises(ValueError, run, TWO, folder, True)
            if os.name == "posix":
                for path in [folder, *folder.iterdir()]:
                    self.assertEqual(path.stat().st_mode & 0o077, 0)
            for path in folder.iterdir():
                old = path.read_bytes()
                path.write_bytes(old[:-1] + b"!")
                self.assertRaises(ValueError, run, ONE, folder, True)
                path.write_bytes(old)
            (folder / "manifest.json").unlink()
            self.assertRaises(ValueError, run, ONE, folder, True)

    def test_crash_and_retry(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "day"
            with patch("atlas.batch.os.replace", side_effect=OSError("disk full")):
                self.assertRaises(OSError, run, ONE, path)
            self.assertFalse((path / "manifest.json").exists())
            self.assertRaises(ValueError, run, ONE, path, True)
            self.assertEqual(run(ONE, path.parent / "retry")["verdict"], "PASS")

    def test_two_writers(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "day"

            def write(_):
                try:
                    return run(ONE, path)["verdict"]
                except FileExistsError:
                    return "refused"

            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sorted(pool.map(write, range(2))), ["PASS", "refused"])
            self.assertEqual(run(ONE, path, True)["verdict"], "PASS")

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            folder = shutil.copytree(TWO, root / "src")
            cmd = [
                sys.executable,
                "-m",
                "atlas",
                "pilot",
                "--input",
                str(folder),
                "--out",
            ]
            f = folder / "fills.csv"
            f.write_bytes(f.read_bytes().replace(b"1,5\n", b"1,7\n"))
            result = subprocess.run([*cmd, str(root / "review")], capture_output=True)
            self.assertEqual(result.returncode, 3)
            self.assertEqual(json.loads(result.stdout)["differences"], 4)
            self.assertIn(
                b"order,A01,fee", (root / "review" / "differences.csv").read_bytes()
            )
            f.write_bytes(b"invalid")
            result = subprocess.run([*cmd, str(root / "error")], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse((root / "error").exists())
            self.assertNotIn(name.encode(), result.stderr)


class PrivateAPI(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.token_file = Path(t.name) / "test-token"
        self.token_file.write_bytes(os.urandom(32).hex().encode())
        self.app = Gateway(self.token_file)
        self.data = json.dumps({k: v.decode() for k, v in load(ONE).items()}).encode()

    def request(self, body=None, **extra):
        data = body if body is not None else self.data
        env = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/v1/pilot",
            "CONTENT_LENGTH": str(len(data)),
            "CONTENT_TYPE": "application/json",
            "wsgi.input": io.BytesIO(data),
            "HTTP_AUTHORIZATION": "Bearer " + self.token_file.read_text(),
        }
        env.update(extra)
        result = []
        logs = io.StringIO()
        with redirect_stderr(logs):
            out = self.app(
                env,
                lambda status, headers: result.extend([int(status[:3]), dict(headers)]),
            )
        for forbidden in (
            "M01",
            "SBER",
            "secret",
            self.token_file.read_text(),
            "Authorization",
        ):
            self.assertNotIn(forbidden, logs.getvalue())
        self.assertEqual(result[1]["Cache-Control"], "no-store")
        self.assertEqual(len(result[1]["X-Request-ID"]), 32)
        return result[0], out[0]

    def test_fail_closed(self):
        self.assertEqual(self.request(HTTP_AUTHORIZATION="")[0], 401)
        self.assertEqual(self.request(HTTP_ORIGIN="https://invalid")[0], 403)
        self.assertEqual(self.request(QUERY_STRING="secret")[0], 403)
        self.assertEqual(self.request(PATH_INFO="/secret")[0], 404)
        self.assertEqual(self.request(REQUEST_METHOD="GET")[0], 405)
        self.assertEqual(self.request(CONTENT_LENGTH="")[0], 411)
        self.assertEqual(self.request(CONTENT_LENGTH="9999999")[0], 413)
        self.assertEqual(self.request(CONTENT_LENGTH="1000000")[0], 400)
        self.assertEqual(self.request(CONTENT_TYPE="text/plain")[0], 415)
        self.assertEqual(
            self.request(body=b'{"orders":"","orders":"secret","fills":""}')[0], 422
        )
        self.assertEqual(
            self.request(body=b'{"orders":"\\ud800","fills":"","control":""}')[0], 422
        )
        self.token_file.write_text("invalid")
        self.assertRaises(ValueError, token_from, self.token_file)

    def test_get_and_review(self):
        self.assertEqual(self.request()[0], 200)
        result = self.request(self.data.replace(b"11.8", b"12.5"))
        self.assertEqual(result[0], 409)
        self.assertEqual(json.loads(result[1])["acceptance"]["verdict"], "REVIEW")
        for path in ("/livez", "/readyz", "/metrics"):
            self.assertEqual(self.request(PATH_INFO=path, REQUEST_METHOD="GET")[0], 200)
        self.assertEqual(
            self.request(
                PATH_INFO="/metrics", REQUEST_METHOD="GET", HTTP_AUTHORIZATION=""
            )[0],
            401,
        )
        self.assertIn(
            b'atlas_requests_total{status="409"} 1',
            self.request(PATH_INFO="/metrics", REQUEST_METHOD="GET")[1],
        )
        with patch("atlas.gateway.self_test", return_value=False):
            self.assertEqual(
                self.request(PATH_INFO="/readyz", REQUEST_METHOD="GET")[0], 503
            )
            self.assertRaises(RuntimeError, Gateway, self.token_file)
        with patch("atlas.gateway.process", side_effect=RuntimeError("secret")):
            code, body = self.request()
            self.assertEqual(code, 500)
            self.assertNotIn(b"secret", body)

    def test_require_control_on_pilot(self):
        self.assertEqual(process("/v1/pilot", b'{"orders":"","fills":""}')[0], 422)
        self.assertEqual(process("/v1/reconcile", self.data)[0], 422)
