"""Data-only column mapping. No formulas, filesystem paths or inferred time zones."""

import csv
import io
import json
import re
from datetime import timedelta

from .statement import FILLS, LIMIT, ORDERS, utc

PROFILE_LIMIT = 16384
NUMERIC = {"quantity", "price", "fee", "decision_mid", "arrival_bid", "arrival_ask"}


def strict_json(data):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate JSON field")
        return obj

    try:
        return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise ValueError("invalid JSON or duplicate field") from None


def profile(data):
    if len(data) > PROFILE_LIMIT:
        raise ValueError("mapping exceeds 16 KiB")
    obj = strict_json(data)
    if not isinstance(obj, dict) or set(obj) != {
        "orders",
        "fills",
        "side",
        "delimiter",
        "decimal",
    }:
        raise ValueError("mapping requires orders, fills, side, delimiter, decimal")
    if obj["delimiter"] not in (",", ";", "\t") or obj["decimal"] not in (",", "."):
        raise ValueError("unsupported delimiter or decimal")
    for name in ("orders", "fills", "side"):
        fields = obj[name]
        if (
            not isinstance(fields, dict)
            or not all(
                isinstance(s, str) and 0 < len(s) <= 100 and s.isprintable()
                for s in (*fields, *fields.values())
            )
            or len(set(fields.values())) != len(fields)
        ):
            raise ValueError("mapping must be one-to-one")
        if name == "side":
            if set(fields.values()) != {"BUY", "SELL"}:
                raise ValueError("expected BUY and SELL side map")
        elif set(fields) != set((ORDERS if name == "orders" else FILLS).split(",")):
            raise ValueError("incomplete column map")
    return obj


def timestamp(raw):
    if raw.endswith("Z"):
        utc(raw)
        return raw
    m = re.fullmatch(r"(.+)([+-])([0-9]{2}):([0-9]{2})", raw)
    if m:
        dt, sign, h, minute = m.groups()
        offset = int(h) * 60 + int(minute)
        if int(minute) < 60 and offset <= 840 and (sign == "+" or offset):
            converted = utc(dt + "Z") - timedelta(
                minutes=offset if sign == "+" else -offset
            )
            return converted.isoformat().replace("+00:00", "Z")
    raise ValueError("explicit UTC offset required")


def normalize(data, name, cfg):
    if len(data) > LIMIT:
        raise ValueError("CSV exceeds 1 MiB")
    reader = csv.reader(
        io.StringIO(data.decode("utf-8-sig"), newline=""),
        delimiter=cfg["delimiter"],
        strict=True,
    )
    head = next(reader, [])
    fields = cfg[name]
    if len(set(head)) != len(head) or set(head) != set(fields.values()):
        raise ValueError(name + ": columns differ from approved mapping")
    keys = (ORDERS if name == "orders" else FILLS).split(",")
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(keys)
    for i, rec in enumerate(reader, 2):
        if i > 5001 or len(rec) != len(head):
            raise ValueError(f"{name} record {i}: invalid size")
        raw = dict(zip(head, rec))
        row = []
        for k in keys:
            v = raw[fields[k]]
            try:
                if k in NUMERIC and cfg["decimal"] == ",":
                    if "." in v:
                        raise ValueError
                    v = v.replace(",", ".")
                elif k.endswith("_utc"):
                    v = timestamp(v)
                elif k == "side":
                    v = cfg["side"][v]
            except (KeyError, ValueError, OverflowError):
                raise ValueError(f"{name} record {i}: invalid {k}") from None
            if "\r" in v or "\n" in v:
                raise ValueError(f"{name} record {i}: multiline field")
            row.append(v)
        writer.writerow(row)
    return buf.getvalue().encode()
