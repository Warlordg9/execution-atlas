"""Identical report semantics for the local UI and the private service."""

import csv

from .imports import strict_json
from .pilot import evaluate
from .statement import LIMIT

BODY_LIMIT = 8 * LIMIT
ROUTES = ("/v1/reconcile", "/v1/pilot")


def process(path, body):
    if path not in ROUTES:
        return 404, {"error": "unknown route"}
    if len(body) > BODY_LIMIT:
        return 413, {"error": "payload too large"}
    try:
        values = strict_json(body)
        fields = {"orders", "fills"}
        if path == "/v1/pilot":
            fields.add("control")
        if (
            not isinstance(values, dict)
            or set(values) not in (fields, fields | {"mapping"})
            or not all(isinstance(v, str) for v in values.values())
        ):
            raise ValueError("expected CSV strings and optional mapping JSON string")
        report = evaluate(**{k: v.encode() for k, v in values.items()})
    except (UnicodeError, csv.Error, OverflowError):
        return 422, {"error": "invalid CSV, encoding or range"}
    except ValueError as exc:
        return 422, {"error": str(exc)[:160]}
    return (
        409 if report.get("acceptance", {}).get("verdict") == "REVIEW" else 200
    ), report
