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
