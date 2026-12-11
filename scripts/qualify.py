"""Exercise real local HTTP and disk recovery with synthetic records only."""

import argparse
import hashlib
import json
import math
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atlas import __version__
from atlas.batch import load, run
from atlas.report import encode


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def stats(times):
    return {
        k: round(v * 1000, 2)
        for k, v in {
            "median_ms": median(times),
            "p95_ms": sorted(times)[math.ceil(0.95 * len(times)) - 1],
            "max_ms": max(times),
        }.items()
    }


def generate(target, n=5000):
    target.mkdir()
    raw = {k: [v.decode().splitlines()[0]] for k, v in load(ROOT / "examples").items()}
    stamp = "2026-03-10T08:03:00Z"
    for i in range(n):
        raw["orders"].append(f"Q{i},SBER,RUB,BUY,10,{stamp},{stamp},300,299.99,300.01")
        raw["fills"].append(f"X{i},Q{i},{stamp},10,300.02,0.30")
        raw["control"].append(f"Q{i},RUB,FULL,10,1,3000.20,0.30,0.50")
    for k, lines in raw.items():
        (target / (k + ".csv")).write_bytes(("\n".join(lines) + "\n").encode())


def payload(source):
    return encode({k: v.decode() for k, v in load(source).items()}).encode()


def disk(root, large):
    times = []
    for i in range(3):
        t = time.perf_counter()
        out = root / f"pass-{i}"
        receipt = run(large, out)
        times.append(time.perf_counter() - t)
        require(
            receipt["verdict"] == "PASS" and receipt["orders"] == 5000, "batch failed"
        )
        if i == 0:
            baseline = receipt
        require(baseline == receipt, "unstable receipt")
    t = time.perf_counter()
    backup = shutil.copytree(out, root / "restore")
    require(run(large, backup, True) == baseline, "restored run differs")
    recovery = time.perf_counter() - t
    (backup / "report.json").write_bytes(b"{}")
    try:
        run(large, backup, True)
    except ValueError:
        pass
    else:
        raise RuntimeError("tamper check did not stop the run")
    return {
        "runs": len(times),
        "orders": 5000,
        "fills": 5000,
        "median_ms": stats(times)["median_ms"],
        "restore_and_check_ms": round(recovery * 1000, 2),
        "tamper_detected": True,
        "source_sha256": hashlib.sha256(payload(large)).hexdigest(),
    }


def http(root, large, count):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    token = os.urandom(32).hex()
    path = root / "test-key"
    path.write_text(token, encoding="ascii")
    path.chmod(0o600)
    log = root / "service.log"
    day = payload(ROOT / "examples/pilot/day-1")

    def request(data=None, path="/v1/pilot", expected=200, auth=True):
        client = HTTPConnection("127.0.0.1", port, timeout=30)
        t = time.perf_counter()
        try:
            headers = {"Content-Type": "application/json"}
            if auth:
                headers["Authorization"] = "Bearer " + token
            client.request("GET" if data is None else "POST", path, data, headers)
            res = client.getresponse()
            body = res.read()
            require(res.status == expected, f"HTTP {res.status}, expected {expected}")
            if data is not None and expected == 200:
                gate = json.loads(body)["acceptance"]
                require(
                    gate["verdict"] == "PASS"
                    and gate["order_count"] == (4 if data == day else 5000),
                    "unexpected report",
                )
            return time.perf_counter() - t
        finally:
            client.close()

    with log.open("wb") as stream:
        app = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "atlas.gateway",
                "--token-file",
                str(path),
                "--port",
                str(port),
            ],
            cwd=ROOT,
            stdout=stream,
            stderr=stream,
        )
        try:
            for _ in range(100):
                require(
                    app.poll() is None,
                    "gateway startup failed, check deployment requirements",
                )
                try:
                    request(path="/readyz", auth=False)
                    break
                except ConnectionRefusedError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("readiness timeout")
            request(day, expected=401, auth=False)
            request(day.replace(b"11.8", b"11.9"), expected=409)
            request(b"invalid", expected=422)
            start = time.perf_counter()
            with ThreadPoolExecutor(4) as threads:
                times = list(threads.map(request, [day] * count))
            elapsed = time.perf_counter() - start
            big = request(payload(large))
            request(path="/metrics")
        finally:
            app.terminate()
            app.wait(timeout=10)
    logs = log.read_bytes()
    require(
        all(x not in logs for x in (b"M01", b"SBER", token.encode())), "unsafe logs"
    )
    return {
        "requests": count,
        "concurrency": 4,
        "orders_per_request": 4,
        **stats(times),
        "requests_per_second": round(count / elapsed, 2),
        "single_5000_ms": round(big * 1000, 2),
        "expected_rejections": [401, 409, 422],
        "sensitive_log_check": True,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--batch-only", action="store_true")
    args = parser.parse_args()
    require(1 <= args.requests <= 10000, "invalid number of requests")
    with tempfile.TemporaryDirectory() as name:
        root = Path(name)
        large = root / "large"
        generate(large)
        result = {
            "python": platform.python_version(),
            "os": platform.system(),
            "architecture": platform.machine(),
            "version": __version__,
            "source": "synthetic",
            "batch": disk(root, large),
        }
        if not args.batch_only:
            result["http"] = http(root, large, args.requests)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
