"""Reconcile one-to-many executions. Never infer missing fills."""

import csv
import hashlib
import io
import re
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal as D

from .costs import case, event, leg
from .market import snapshots, usable

ORDERS = "order_id,symbol,currency,side,quantity,decision_utc,arrival_utc,decision_mid,arrival_bid,arrival_ask"
FILLS = "fill_id,order_id,fill_utc,quantity,price,fee"
LIMIT = 2**20


def records(data, header):
    if len(data) > LIMIT:
        raise ValueError("CSV exceeds 1 MiB")
    r = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(r, None) != header.split(","):
        raise ValueError("expected " + header)
    for i, rec in enumerate(r, 2):
        if i > 5001 or len(rec) != len(header.split(",")):
            raise ValueError(
                f"line {i}: expected at most 5,000 rows and exact column count"
            )
        yield i, rec


def ident(x):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,39}", x):
        raise ValueError("invalid identifier")
    return x


def number(x, zero=False):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,10})?", x) or (
        not zero and D(x) == 0
    ):
        raise ValueError("invalid amount")
    return D(x)


def utc(x):
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", x
    ):
        raise ValueError("expected UTC timestamp ending in Z")
    try:
        # Python 3.9/3.10 accept only 3 or 6 fractional digits in fromisoformat.
        base, _, fraction = x[:-1].partition(".")
        return datetime.fromisoformat(base + "." + fraction.ljust(6, "0") + "+00:00")
    except ValueError:
        raise ValueError("invalid calendar or time") from None


def reconcile(orders, fills, example=False):
    states = {}
    for i, (oid, symbol, ccy, side, q, t0, t1, ref, bid, ask) in records(
        orders, ORDERS
    ):
        try:
            if ident(oid) in states:
                raise ValueError("duplicate order_id")
            if ccy not in ("RUB", "USDC", "USD", "EUR", "USDT") or side not in (
                "BUY",
                "SELL",
            ):
                raise ValueError("invalid currency or side")
            a, b = utc(t0), utc(t1)
            bid, ask = number(bid), number(ask)
            if a > b or bid > ask:
                raise ValueError("reversed timestamps or crossed quote")
            states[oid] = dict(
                symbol=ident(symbol),
                ccy=ccy,
                side=side,
                q=number(q),
                decision=a,
                arrival=b,
                ref=number(ref),
                mid=(bid + ask) / 2,
                touch=ask if side == "BUY" else bid,
                filled=D(0),
                legs=[],
                fills=[],
            )
        except ValueError as e:
            raise ValueError(f"orders line {i}: {e}") from None
    if not states:
        raise ValueError("empty orders")
    seen = set()
    for i, (fid, oid, time, q, p, f) in records(fills, FILLS):
        try:
            if ident(fid) in seen or oid not in states:
                raise ValueError("duplicate fill_id or unknown order_id")
            seen.add(fid)
            s = states[oid]
            qty, price, fee = number(q), number(p), number(f, True)
            if utc(time) < s["arrival"] or s["filled"] + qty > s["q"]:
                raise ValueError("fill before arrival or overfill")
            s["filled"] += qty
            s["legs"].append(
                leg(s["side"], qty, s["ref"], s["mid"], s["touch"], price, fee)
            )
            s["fills"].append(dict(id=fid, utc=time, qty=q, price=p, fee=f))
        except ValueError as e:
            raise ValueError(f"fills line {i}: {e}") from None
    groups = defaultdict(list)
    for oid, s in sorted(states.items(), key=lambda x: (x[1]["decision"], x[0])):
        groups[s["ccy"]].append((oid, s))
    cases = []
    for ccy, items in sorted(groups.items()):
        counts = dict(
            windows=len(items), signals=len(items), skipped=0, open=0, invalid=0
        )
        rows = []
        exceptions = []
        for oid, s in items:
            if s["filled"] < s["q"]:
                counts["open" if s["filled"] else "skipped"] += 1
                exceptions.append(
                    [
                        oid,
                        "Частично" if s["filled"] else "Нет сделок",
                        f"{s['symbol']} · остаток {s['q'] - s['filled']}",
                    ]
                )
            if not s["filled"]:
                continue
            desc = f"{s['symbol']} · {s['side']} · {s['filled']} из {s['q']} · {len(s['legs'])} исп."
            row = event(oid, s["symbol"], s["legs"], desc, False)
            row.update(
                fills=s["fills"],
                side=s["side"],
                requested=str(s["q"]),
                filled=str(s["filled"]),
                decision=s["decision"].isoformat(),
                arrival=s["arrival"].isoformat(),
                reference=str(s["ref"]),
                mid=str(s["mid"]),
                touch=str(s["touch"]),
            )
            rows.append(row)
        name = "Учебный пример" if example else "Ваш журнал"
        period = (
            items[0][1]["decision"].strftime("%d.%m.%Y")
            + " – "
            + items[-1][1]["decision"].strftime("%d.%m.%Y")
            + " UTC"
        )
        cases.append(
            case(
                f"{ccy} · {len(items)} заявок",
                name,
                ccy,
                period,
                "Издержки относительно цены в момент решения. Учтён только исполненный объём. "
                "Положительное число означает расход, отрицательное — улучшение цены. Это не прибыль портфеля.",
                rows,
                counts,
                "orders",
                exceptions=exceptions,
            )
        )
    return dict(
        schema="atlas.v1",
        source="synthetic" if example else "statement",
        hashes={
            k: hashlib.sha256(v).hexdigest()
            for k, v in [("orders", orders), ("fills", fills)]
        },
        groups=[dict(name="Заявки", cases=cases)],
    )


def attach_book(orders, binary, tape, symbol, date, offset, step):
    """Enrich blank decision/arrival prices from a single exchange-local day."""
    if not -12 <= offset <= 14:
        raise ValueError("invalid offset")
    tick = number(step)

    def clock(value):
        dt = utc(value) + timedelta(hours=offset)
        if dt.date().isoformat() != date:
            raise ValueError("order outside exchange session date")
        return (
            dt.hour * 3600 + dt.minute * 60 + dt.second
        ) * 10**9 + 1000 * dt.microsecond

    requests = []
    for i, r in records(orders, ORDERS):
        if r[1] != symbol or r[2] != "RUB" or r[-3:] != ["", "", ""]:
            raise ValueError(
                f"orders line {i}: expect single RUB symbol and three empty quote fields"
            )
        requests.append((r, clock(r[5]), clock(r[6])))
    if not requests:
        raise ValueError("empty orders")
    book, stats = snapshots(
        binary, tape, [t for _, a, b in requests for t in (a, b)], symbol, step
    )
    buf = io.StringIO()
    buf.write(ORDERS + "\n")
    writer = csv.writer(buf, lineterminator="\n")
    for r, a, b in requests:
        if not usable(a, book[a]) or not usable(b, book[b]):
            raise ValueError("missing, stale or crossed reference")
        values = (
            (book[a][2] + book[a][4]) * tick / 2,
            book[b][2] * tick,
            book[b][4] * tick,
        )
        writer.writerow(r[:-3] + [format(x, "f") for x in values])
    data = buf.getvalue().encode()
    reconcile(data, (FILLS + "\n").encode())
    return data, stats
