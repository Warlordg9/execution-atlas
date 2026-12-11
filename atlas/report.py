"""Portable report and reproducibility checks."""

import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .costs import totals
from .defi import run_defi
from .market import run_moex, sha
from .statement import LIMIT, reconcile

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/replay.json"
BUNDLE = ROOT / "docs/Execution_Atlas.zip"


def read(path):
    with path.open("rb") as f:
        return f.read(LIMIT + 1)


def example():
    return reconcile(
        read(ROOT / "examples/orders.csv"), read(ROOT / "examples/fills.csv"), True
    )


def study(binary, tape, factory, pools):
    m, s = run_moex(binary, tape)
    d, a = run_defi(factory, pools)
    common = set.intersection(*[{r["id"] for r in c["rows"]} for c in m[:4]])
    for c in m[:4]:
        match = [r for r in c["rows"] if r["id"] in common]
        c["matched"] = {
            "n": len(match),
            "base": totals(match),
            "stress": totals(match, 2),
        }
    return dict(
        schema="atlas.v1",
        source="historical",
        moex=s,
        defi=a,
        hashes={"tape": sha(tape), "ledger": sha(factory / "docs/v4/ledger.jsonl")},
        groups=[
            dict(name="MOEX", cases=m),
            dict(name="DeFi", cases=d),
            *example()["groups"],
        ],
    )


def encode(data):
    return (
        json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n"
    )


def demo():
    return json.loads(DEMO.read_text(encoding="utf-8"))


def html(data, server=False):
    def asset(name):
        return (ROOT / "web" / name).read_text(encoding="utf-8")

    page = (
        asset("index.html")
        .replace("/*STYLE*/", asset("style.css"))
        .replace("/*SCRIPT*/", asset("app.js"))
    )
    page = page.replace("/*LOCAL*/false", "true" if server else "false")
    if server:
        page = page.replace("connect-src 'none'", "connect-src 'self'")
    return page.replace("/*REPORT*/null", encode(data).replace("<", r"\u003c")).encode()


def save(data, out):
    from .batch import publish as store

    store(out, {"report.json": encode(data).encode(), "index.html": html(data)})


def files():
    paths = [
        "examples/control.csv",
        *[
            f"examples/pilot/day-{i}/{name}"
            for i in (1, 2)
            for name in ("orders.csv", "fills.csv", "control.csv", "mapping.json")
        ],
        "examples/orders.csv",
        "examples/fills.csv",
        "examples/replay.json",
        "web/index.html",
        "web/style.css",
        "web/app.js",
        "START.txt",
        "docs/Pilot.html",
        "docs/acceptance.md",
        "docs/runbook.md",
        "docs/pilot.md",
        *[
            f"atlas/{f}.py"
            for f in (
                "__init__",
                "__main__",
                "api",
                "batch",
                "imports",
                "pilot",
                "costs",
                "defi",
                "market",
                "report",
                "server",
                "statement",
            )
        ],
    ]
    f = {key: (ROOT / key).read_bytes() for key in paths}
    f["Execution_Atlas.html"] = html(demo())
    from .batch import artifacts, load, manifest
    from .pilot import evaluate

    for day in ("day-1", "day-2"):
        sample = load(ROOT / "examples" / "pilot" / day)
        report = evaluate(**sample)
        results = artifacts(report)
        if report["acceptance"]["verdict"] != "PASS":
            raise ValueError("pilot sample failed")
        receipt = manifest(report, results)
        results["manifest.json"] = (
            json.dumps(receipt, sort_keys=True, indent=2) + "\n"
        ).encode()
        for name, raw in results.items():
            f[f"demo/{day}/{name}"] = raw
    sample["fills"] = sample["fills"].replace(b"1,5\n", b"1,7\n")
    review = evaluate(**sample)
    if len(review["acceptance"]["differences"]) != 4:
        raise ValueError("demonstration must include four mismatches")
    f["demo/review.html"] = html(review)
    f["SHA256SUMS"] = "".join(
        hashlib.sha256(data).hexdigest() + "  " + name + "\n"
        for name, data in f.items()
    ).encode()
    return f


def publish():
    f = files()
    with ZipFile(BUNDLE, "w") as archive:
        for name, data in f.items():
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)


def verify():
    data = demo()
    if data["groups"][2] != example()["groups"][0]:
        raise ValueError("statement reference changed")
    for group in data["groups"]:
        for c in group["cases"]:
            if c["base"] != totals(c["rows"]) or c["stress"] != totals(c["rows"], 2):
                raise ValueError("cash flow mismatch")
    if BUNDLE.exists():
        with ZipFile(BUNDLE) as z:
            expected = files()
            if z.namelist() != list(expected) or any(
                z.read(k) != v for k, v in expected.items()
            ):
                raise ValueError("portable application is out of date")
    print("OK: sample, signed costs, scenario totals")
