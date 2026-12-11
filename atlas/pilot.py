"""Independent acceptance checks on every order and on currency totals."""

import csv
import hashlib
import io
import re
from collections import defaultdict
from decimal import Decimal as D

from . import __version__
from .costs import MICRO
from .imports import normalize, profile
from .statement import ORDERS, ident, number, reconcile, records

CONTROL = "order_id,currency,status,filled,fill_count,turnover,fee,cost"
MONEY = ("turnover", "fee", "cost")
TOLERANCE = D("0.01")
FIELDS = CONTROL.split(",")[1:]
CURRENCIES = ("RUB", "USD", "USDC", "USDT", "EUR")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def money(raw, signed=False):
    if not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,6})?", raw) or (
        not signed and raw.startswith("-")
    ):
        raise ValueError("invalid control amount")
    return D(raw)


def controls(data):
    expected = {}
    for i, (oid, ccy, status, qty, count, turnover, fee, cost) in records(
        data, CONTROL
    ):
        try:
            if ident(oid) in expected or ccy not in CURRENCIES:
                raise ValueError("duplicate order or currency unsupported")
            if status not in ("FULL", "PARTIAL", "UNFILLED") or not re.fullmatch(
                r"0|[1-9][0-9]{0,3}", count
            ):
                raise ValueError("invalid status or fill count")
            expected[oid] = dict(
                currency=ccy,
                status=status,
                filled=number(qty, True),
                fill_count=int(count),
                turnover=money(turnover),
                fee=money(fee),
                cost=money(cost, True),
            )
        except ValueError as exc:
            raise ValueError(f"control record {i}: {exc}") from None
    if not expected:
        raise ValueError("empty control")
    return expected


def observed(report, orders):
    executions = {r["id"]: r for c in report["groups"][0]["cases"] for r in c["rows"]}
    actual = {}
    for _, (oid, _, ccy, _, qty, *_) in records(orders, ORDERS):
        r = executions.get(oid)
        filled = D(r["filled"]) if r else D(0)
        cost = sum(r[k] for k in ("timing", "spread", "residual", "fee")) if r else 0
        actual[oid] = dict(
            currency=ccy,
            status="UNFILLED" if not r else "FULL" if filled == D(qty) else "PARTIAL",
            filled=filled,
            fill_count=len(r["fills"]) if r else 0,
            turnover=D(r["turnover"] if r else 0) / MICRO,
            fee=D(r["fee"] if r else 0) / MICRO,
            cost=D(cost) / MICRO,
        )
    return actual


def aggregates(rows):
    totals = defaultdict(lambda: dict.fromkeys(("orders", "fill_count", *MONEY), 0))
    for row in rows.values():
        group = totals[row["currency"]]
        group["orders"] += 1
        for field in ("fill_count", *MONEY):
            group[field] += row[field]
    return totals


def fmt(value):
    return format(value, "f") if isinstance(value, D) else str(value)


def compare(expected, actual):
    """No netting across currencies, missing orders or per-order discrepancies."""
    differences = []
    for scope, left, right in [
        ("order", expected, actual),
        ("currency", aggregates(expected), aggregates(actual)),
    ]:
        for key in sorted(left.keys() | right.keys()):
            if key not in left or key not in right:
                differences.append(
                    [
                        scope,
                        key,
                        "present",
                        str(int(key in left)),
                        str(int(key in right)),
                    ]
                )
                continue
            for field, value in left[key].items():
                result = right[key][field]
                if (
                    abs(value - result) > TOLERANCE
                    if field in MONEY
                    else value != result
                ):
                    differences.append([scope, key, field, fmt(value), fmt(result)])
    return differences


def evaluate(orders, fills, control=None, mapping=None):
    original = {"orders": digest(orders), "fills": digest(fills)}
    if mapping is not None:
        cfg = profile(mapping)
        orders = normalize(orders, "orders", cfg)
        fills = normalize(fills, "fills", cfg)
        original["mapping"] = digest(mapping)
    report = reconcile(orders, fills)
    if mapping is not None:
        report["input_hashes"] = original
    if control is None:
        return report
    original["control"] = digest(control)
    actual = observed(report, orders)
    differences = compare(controls(control), actual)
    # The receipt binds the input bytes and format version, not wall time.
    key = "|".join([__version__, *(k + "=" + v for k, v in sorted(original.items()))])
    report["input_hashes"] = original
    report["acceptance"] = dict(
        run_id=digest(key.encode()),
        version=__version__,
        verdict="REVIEW" if differences else "PASS",
        tolerance=fmt(TOLERANCE),
        order_count=len(actual),
        fill_count=sum(r["fill_count"] for r in actual.values()),
        differences=differences,
        orders={
            k: {field: fmt(v) for field, v in row.items()} for k, row in actual.items()
        },
    )
    return report


def export_csv(header, rows):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header.split(","))
    writer.writerows(rows)
    return buf.getvalue().encode()


def sheets(report):
    acceptance = report["acceptance"]
    yield (
        "observed.csv",
        export_csv(
            CONTROL,
            (
                [oid, *(rec[k] for k in FIELDS)]
                for oid, rec in acceptance["orders"].items()
            ),
        ),
    )
    yield (
        "differences.csv",
        export_csv("scope,key,field,expected,actual", acceptance["differences"]),
    )
