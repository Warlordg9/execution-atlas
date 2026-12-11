"""Signed implementation shortfall. No FX conversions and no implicit zero fills."""

from decimal import ROUND_HALF_EVEN, localcontext
from decimal import Decimal as D

MICRO = 1_000_000
COLUMNS = ("ideal", "timing", "spread", "residual", "fee", "turnover")
CAP = 4_000_000_000_000_000  # Keep the exported integer totals exact in JS.


def units(v):
    return int((D(v) * MICRO).to_integral_value(rounding=ROUND_HALF_EVEN))


def leg(side, qty, decision, arrival, touch, fill, fee):
    """Prices in quote currency per unit. Positive attribution is a cost."""
    if (
        side not in ("BUY", "SELL")
        or min(qty, decision, arrival, touch, fill) <= 0
        or fee < 0
    ):
        raise ValueError("invalid direction, quantity, price or fee")
    direction = 1 if side == "BUY" else -1
    if direction * (touch - arrival) < 0:
        raise ValueError("inconsistent touch and mid")
    with localcontext() as ctx:
        ctx.prec = 55
        d, a, t, f = [
            direction * units(qty * p) for p in (decision, arrival, touch, fill)
        ]
        return dict(
            ideal=-d,
            timing=a - d,
            spread=t - a,
            residual=f - t,
            fee=units(fee),
            turnover=abs(f),
        )


def event(key, label, legs, detail, trading=True):
    vals = {k: sum(l[k] for l in legs) for k in COLUMNS}
    if not trading:
        vals["ideal"] = 0  # one-sided orders measure cost, never realised P&L
    return dict(id=key, label=label, detail=detail, **vals)


def totals(rows, factor=1):
    if factor not in (1, 2):
        raise ValueError("fee scenario")
    v = {k: sum(x[k] for x in rows) for k in COLUMNS}
    if sum(abs(x[k]) * (2 if k == "fee" else 1) for x in rows for k in COLUMNS) > CAP:
        raise ValueError("statement exceeds report precision limit")
    v["fee"] *= factor
    v["cost"] = v["timing"] + v["spread"] + v["residual"] + v["fee"]
    v["net"] = v["ideal"] - v["cost"]
    return v


def case(name, label, ccy, period, note, rows, counts, kind="simulation", **extra):
    if len(set(r["id"] for r in rows)) != len(rows):
        raise ValueError("duplicate observation")
    return dict(
        name=name,
        label=label,
        ccy=ccy,
        period=period,
        note=note,
        rows=rows,
        counts=counts,
        kind=kind,
        base=totals(rows),
        stress=totals(rows, 2),
        **extra,
    )
