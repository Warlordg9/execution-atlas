"""Command line entry points for the local product."""

import argparse
import csv
import json
import sys
from pathlib import Path

from .batch import run
from .market import sha
from .report import demo, publish, read, save, study, verify
from .server import server
from .statement import attach_book, reconcile


def main():
    parser = argparse.ArgumentParser(prog="python3 -m atlas")
    cmd = parser.add_subparsers(dest="action", required=True)
    for name in ("pilot", "check-run"):
        c = cmd.add_parser(name)
        c.add_argument("--input", type=Path, required=True)
        c.add_argument("--out", type=Path, required=True)
        if name == "check-run":
            c.add_argument("--manifest-sha256")
    for name in ("verify", "pack"):
        cmd.add_parser(name)
    cmd.add_parser("serve").add_argument("--port", type=int, default=8091)
    for name, fields in [
        ("demo", []),
        ("audit", ["orders", "fills"]),
        ("study", ["book", "tape", "factory", "pools"]),
        ("enrich", ["orders", "book", "tape"]),
    ]:
        c = cmd.add_parser(name)
        for key in [*fields, "out"]:
            c.add_argument("--" + key, type=Path, required=True)
        if name == "enrich":
            for key in ["symbol", "date", "step", "sha256"]:
                c.add_argument("--" + key, required=True)
            c.add_argument("--utc-offset", type=int, required=True)
    a = parser.parse_args()
    try:
        if a.action in ("pilot", "check-run"):
            try:
                result = run(
                    a.input,
                    a.out,
                    verify=a.action == "check-run",
                    expected_hash=getattr(a, "manifest_sha256", None),
                )
            except (ValueError, OSError, csv.Error, OverflowError) as err:
                reason = (
                    type(err).__name__
                    if isinstance(err, (OSError, UnicodeError, csv.Error))
                    else str(err)
                )
                print(
                    json.dumps({"verdict": "ERROR", "reason": reason[:160]}),
                    file=sys.stderr,
                )
                return 2
            print(json.dumps(result, sort_keys=True))
            return 0 if result["verdict"] == "PASS" else 3
        if a.action == "serve":
            with server(a.port) as http:
                print(f"http://127.0.0.1:{http.server_port}", flush=True)
                http.serve_forever()
        elif a.action == "demo":
            save(demo(), a.out)
        elif a.action == "audit":
            save(reconcile(read(a.orders), read(a.fills)), a.out)
        elif a.action == "study":
            save(study(a.book.resolve(), a.tape, a.factory.resolve(), a.pools), a.out)
        elif a.action == "enrich":
            if sha(a.tape) != a.sha256:
                raise ValueError("tape checksum mismatch")
            data, stats = attach_book(
                read(a.orders),
                a.book.resolve(),
                a.tape,
                a.symbol,
                a.date,
                a.utc_offset,
                a.step,
            )
            with a.out.open("xb") as f:
                f.write(data)
            print(json.dumps(stats))
        elif a.action == "verify":
            verify()
        else:
            publish()
    except (ValueError, OSError, csv.Error, OverflowError) as err:
        parser.error(str(err))
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    sys.exit(main())
