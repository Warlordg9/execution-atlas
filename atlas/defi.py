"""Reconcile the frozen factory against hourly spot and pool observations."""

import csv
import json
import runpy
from decimal import Decimal as D

from .costs import case, event, leg, units
from .market import sha

PINS = {
    "review/core.py": "caf2d818c288af4322072930a20a9b02db05fd1de2d885a8ccd9cbb323416a3d",
    "docs/v4/manifest.json": "353d3ff134bf38965e4d6da0a02c4383bdfa2ae2010065934b8d2c7db4b310a1",
    "examples/review/checksums.json": "7af4517639956facc0412f9d9db54acfa510e6a10247fe43e9bc0fcd7ef24cbc",
}


def load_factory(root):
    for path, expected in PINS.items():
        if sha(root / path) != expected:
            raise ValueError(f"unrecognised factory input: {path}")
    core = runpy.run_path(str(root / "review/core.py"))
    core["verify"]()
    return core["replay"]()[1], core["utc"]


def run_defi(root, pools):
    history, utc = load_factory(root)
    manifest = json.loads((root / "docs/v4/manifest.json").read_text())
    marks = {}
    for month in sorted({r["month"] for r in history}):
        path = pools / ("active-" + month) / "history.csv"
        if sha(path) != manifest[f"pools/active-{month}/history.csv"]:
            raise ValueError(f"history changed for {month}")
        with path.open() as f:
            for x in csv.DictReader(f):
                t = int(x["timestamp"])
                if t in marks:
                    raise ValueError("duplicate price mark")
                marks[t] = (D(x["reference"]), D(x["pool"]))
    stats = {"windows": len(history), "agents": len(history) * 4, "inputs": len(marks)}
    stats["routes"] = {
        k: units(sum(r["excess"]["base"][k] for r in history))
        for k in ("ridge", "delay", "lp_signal", "risk", "fixed", "ucb", "thompson")
    }
    stats["decisions"] = [
        dict(
            day=utc(r["signal"])[:10],
            ridge=None if r["score"] is None else round(r["score"], 6),
            actions={
                k: [winner, round(scores[winner], 6), units(r["excess"]["base"][k])]
                for k, (winner, scores) in r["decisions"].items()
            },
        )
        for r in history
    ]
    cases = []
    for hours, pool in [(1, False), (3, False), (1, True)]:
        rows = []
        for r in history:
            if not r["flags"]["ridge"]:
                continue
            t = r["signal"]
            begin = t + hours * 3600
            end = r["end"]
            if marks[r["entry"]][0] != D(str(r["entry_price"])) or marks[end][0] != D(
                str(r["exit_price"])
            ):
                raise ValueError("execution reference mismatch")
            qty = D(500) / marks[begin][int(pool)]
            legs = []
            for side, decision, arrival in [("BUY", t, begin), ("SELL", end, end)]:
                reference = marks[decision][0]
                spot, curve = marks[arrival]
                px = curve if pool else spot
                charge = qty * px * (D("0.003") if pool else D("0.00125"))
                legs.append(
                    leg(
                        side,
                        qty,
                        reference,
                        spot,
                        spot,
                        px,
                        charge + (4 if pool else 0),
                    )
                )
            proof = f"Ridge {r['score']:+.2f} · вход {utc(begin)} · выход {utc(end)}"
            row = event(utc(t)[:10], "ETH", legs, proof)
            if not pool:
                for mode, factor in [("base", 1), ("stress", 2)]:
                    result = row["ideal"] - row["timing"] - factor * row["fee"]
                    target = (
                        r["excess"][mode]["delay" if hours == 3 else "ridge"]
                        + r["benchmark"] / 10
                    )
                    if abs(result - units(target)) > 4:
                        raise ValueError("inconsistent attribution")
            rows.append(row)
        counts = dict(
            windows=len(history), signals=len(rows), open=0, skipped=0, invalid=0
        )
        note = (
            "Знак сигнала Ridge для LP определяет вход на 500 USDC. Выход через 120 ч от сигнала. "
            "Проценты на резерв исключены. "
        )
        note += (
            "Часовая цена пула Uniswap V3 вместо исполнимой котировки. Задано 30 б.п. и 4 USDC газа на каждую сторону. Разница площадок входит в отклонение. Глубина и MEV не учтены."
            if pool
            else "Часовые цены ETH/USDC. Расходы 12,5 б.п. на каждую сторону. Спред отдельно не наблюдается."
        )
        cases.append(
            case(
                "Uniswap · 1 ч" if pool else f"Спот · {hours} ч",
                "ETH · DeFi",
                "USDC",
                "06.2025–11.2026 · UTC",
                note,
                rows,
                counts,
            )
        )
    return cases, stats
