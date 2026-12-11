"""Contract tests for the compiled order book sampler."""

import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = """NO,SECCODE,BUYSELL,TIME,ORDERNO,ACTION,PRICE,VOLUME,TRADENO,TRADEPRICE
1,SBER,B,100000000,1,1,70.00,10,,
2,SBER,S,100000001,2,1,70.10,20,,
3,SBER,B,100000001,3,1,70.05,50,,
4,SBER,B,100000003,3,0,70.05,50,,
"""
base = 36_000_000_000_000


def sample(path, times, data=SOURCE):
    path.write_text(data)
    return subprocess.run(
        [sys.argv[1], str(path), "SBER", "0.01"],
        input="".join(f"{base + t}\n" for t in times),
        capture_output=True,
        text=True,
    )


with tempfile.TemporaryDirectory() as d:
    p = Path(d) / "tape.csv"
    s = sample(p, [-1, 0, 1_000_000, 2_000_000, 3_000_000])
    assert s.returncode == 0, s.stderr
    rows = list(csv.DictReader(s.stdout.splitlines()))
    assert [int(r["no"]) for r in rows] == [0, 1, 3, 3, 4]
    assert [int(r["bid"]) for r in rows] == [0, 7000, 7005, 7005, 7000]
    assert rows[3]["observed_ns"] == str(base + 1_000_000)
    assert json.loads(s.stderr)["events"] == 4
    for times, data in [
        ([1, 1], SOURCE),
        ([1, 0], SOURCE),
        ([0], SOURCE.replace("100000003", "095959000")),
        ([0], SOURCE + "malformed\n"),
        ([0], SOURCE.replace("SBER", "GAZP")),
    ]:
        fail = sample(p, times, data)
        assert fail.returncode != 0 and not fail.stdout, fail

    # Use the production CLI to enrich and evaluate a synthetic broker statement.
    import hashlib

    root = Path(__file__).resolve().parents[1]
    orders = Path(d) / "orders.csv"
    dest = Path(d) / "enriched.csv"
    tape = Path(d) / "sber.csv"
    tape.write_text(SOURCE)
    orders.write_text(
        (root / "examples/orders.csv").read_text().splitlines()[0]
        + "\n"
        + "T01,SBER,RUB,BUY,2,2026-03-10T07:00:00.001Z,2026-03-10T07:00:00.003Z,,,\n"
    )
    cmd = [
        sys.executable,
        "-m",
        "atlas",
        "enrich",
        "--orders",
        str(orders),
        "--tape",
        str(tape),
        "--book",
        str(Path(sys.argv[1]).resolve()),
        "--step",
        "0.01",
        "--symbol",
        "SBER",
        "--date",
        "2026-03-10",
        "--utc-offset",
        "3",
        "--out",
        str(dest),
        "--sha256",
        hashlib.sha256(tape.read_bytes()).hexdigest(),
    ]
    subprocess.run(cmd, check=True, cwd=root)
    assert dest.read_text().splitlines()[1].endswith("70.075,70.00,70.10")
    cmd[-1] = "0" * 64
    fail = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    assert fail.returncode != 0 and "checksum mismatch" in fail.stderr
    fills = Path(d) / "fills.csv"
    fills.write_text(
        (root / "examples/fills.csv").read_text().splitlines()[0]
        + "\n"
        + "F1,T01,2026-03-10T07:00:00.004Z,2,70.12,0.01\n"
    )
    folder = Path(d) / "output"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "atlas",
            "audit",
            "--orders",
            str(dest),
            "--fills",
            str(fills),
            "--out",
            str(folder),
        ],
        check=True,
        cwd=root,
    )
    results = json.loads((folder / "report.json").read_text())
    assert results["groups"][0]["cases"][0]["base"]["cost"] == 100000
