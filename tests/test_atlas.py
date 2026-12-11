"""Public contract and invariants of the local pipeline."""

import json
import random
import tempfile
import threading
import unittest
from decimal import Decimal as D
from http.client import HTTPConnection
from pathlib import Path

from atlas.costs import event, leg, totals, units
from atlas.market import usable
from atlas.report import ROOT, demo, save, verify
from atlas.server import server
from atlas.statement import FILLS, reconcile, utc

O = (ROOT / "examples/orders.csv").read_bytes()
F = (ROOT / "examples/fills.csv").read_bytes()


class Accounting(unittest.TestCase):
    def test_signed_shortfall(self):
        gen = random.Random(231)
        for side, sign in [("BUY", 1), ("SELL", -1)]:
            for i in range(500):
                decision, arrival, fill, fee, qty = [
                    D(gen.randrange(1, 2_000_000)) / 10**5 for _ in range(5)
                ]
                touch = arrival + sign * D("0.000001")
                l = leg(side, qty, decision, arrival, touch, fill, fee)
                row = event(str(i), "test", [l], "")
                for m in [1, 2]:
                    r = totals([row], m)
                    self.assertEqual(
                        r["cost"],
                        sign * (units(qty * fill) - units(qty * decision))
                        + m * units(fee),
                    )
                    self.assertEqual(
                        r["net"], -sign * units(qty * fill) - m * units(fee)
                    )

    def test_mixed_currency(self):
        rub, usdc = reconcile(O, F)["groups"][0]["cases"]
        self.assertEqual((rub["ccy"], usdc["ccy"]), ("RUB", "USDC"))
        self.assertEqual(
            [rub["base"][k] for k in ("timing", "spread", "residual", "fee", "cost")],
            [1500000, 2500000, 3800000, 7500000, 15300000],
        )
        self.assertEqual(rub["stress"]["cost"], 22800000)
        self.assertEqual(usdc["base"]["cost"], 2620000)
        self.assertEqual(len(rub["rows"][0]["fills"]), 2)
        self.assertEqual(rub["counts"]["open"], 1)
        self.assertEqual(rub["counts"]["skipped"], 1)

    def test_no_fills(self):
        report = reconcile(O, (FILLS + "\n").encode())
        for s in report["groups"][0]["cases"]:
            self.assertFalse(s["rows"])
            self.assertEqual(s["counts"]["windows"], s["counts"]["skipped"])
            self.assertEqual(s["base"]["cost"], 0)

    def test_order_rejections(self):
        for a, b in [
            (b"M02", b"M01"),
            (b"300.05", b"400.05"),
            (b"2026-03", b"2026-17"),
            (b"08:03:00", b"08:03:10"),
            (b"300.05", b"NaN"),
            (b"SBER", b"=1+1"),
            (b"RUB", b"QQQ"),
            (b"BUY", b"buy"),
            (b"100", b"-1"),
        ]:
            with self.subTest(field=a), self.assertRaises(ValueError):
                reconcile(O.replace(a, b), F)

    def test_fill_rejections(self):
        for a, b in [
            (b"F01", b"F02"),
            (b"M03", b"UNK"),
            (b",60,", b",61,"),
            (b"08:03:01", b"08:02:59"),
            (b"300.07", b"NaN"),
            (b",1.2\n", b",-1.2\n"),
            (b"1996.5", b"1e4"),
        ]:
            with self.subTest(field=a), self.assertRaises(ValueError):
                reconcile(O, F.replace(a, b))
        with self.assertRaises(ValueError):
            reconcile(O, b"x" * (1024**2 + 1))

    def test_date_precision(self):
        self.assertEqual(utc("2026-01-02T03:04:05.1Z").microsecond, 100000)
        with self.assertRaises(ValueError):
            utc("2026-01-02T03:04:05+00:00")

    def test_freshness(self):
        t = 10**10
        self.assertTrue(usable(t, (t - 5 * 10**9, 1, 1, 10, 2, 10)))
        for v in [
            (t + 1, 1, 1, 10, 2, 10),
            (0, 1, 1, 10, 2, 10),
            (t, 1, 2, 10, 1, 10),
            (t, 1, 1, 0, 2, 10),
        ]:
            self.assertFalse(usable(t, v))

    def test_replay(self):
        verify()
        d = demo()
        self.assertEqual(d["moex"]["events"], 2511217)
        decisions = d["defi"]["decisions"]
        self.assertEqual(len(decisions), 89)
        self.assertEqual(sum(len(x["actions"]) for x in decisions), 356)
        self.assertEqual(sum((x["ridge"] or 0) > 0 for x in decisions), 15)
        for k in ("fixed", "ucb", "thompson", "risk"):
            diff = sum(x["actions"][k][2] for x in decisions) - d["defi"]["routes"][k]
            self.assertLessEqual(abs(diff), 45)
        m, e, _ = d["groups"]
        for c in m["cases"]:
            k = c["counts"]
            self.assertEqual(k["signals"], len(c["rows"]) + k["open"] + k["skipped"])
        common = set.intersection(
            *[set(r["id"] for r in c["rows"]) for c in m["cases"][:4]]
        )
        self.assertEqual(len(common), 190)
        for c in m["cases"][:4]:
            self.assertEqual(
                c["matched"]["base"],
                totals([r for r in c["rows"] if r["id"] in common]),
            )
        self.assertEqual(m["cases"][0]["base"]["net"], -72215400)
        self.assertEqual(
            [x["base"]["net"] for x in e["cases"]], [259720297, 210230335, 115975181]
        )
        self.assertLess(e["cases"][2]["stress"]["net"], 0)

    def test_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "result"
            save(reconcile(O, F), folder)
            self.assertEqual(
                json.loads((folder / "report.json").read_bytes())["source"], "statement"
            )
            with self.assertRaises(FileExistsError):
                save(reconcile(O, F), folder)


class API(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = server(0)
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.thread.join(timeout=3)

    def request(self, path="/v1/reconcile", body=None, **headers):
        client = HTTPConnection("127.0.0.1", self.srv.server_port, timeout=4)
        try:
            client.request(
                "POST",
                path,
                body=json.dumps(
                    body
                    if body is not None
                    else dict(orders=O.decode(), fills=F.decode())
                ),
                headers={"Content-Type": "application/json", **headers},
            )
            r = client.getresponse()
            return r.status, json.loads(r.read())
        finally:
            client.close()

    def test_report(self):
        self.assertEqual(self.request(), (200, reconcile(O, F)))

    def test_boundaries(self):
        self.assertEqual(self.request(Origin="https://example.org")[0], 403)
        self.assertEqual(self.request(Host="example.org")[0], 403)
        self.assertEqual(self.request("/README.md")[0], 404)
        self.assertEqual(self.request(body={"orders": "invalid", "fills": ""})[0], 422)
        self.assertEqual(self.request(body=[])[0], 422)
        self.assertEqual(self.request(**{"Content-Type": "text/plain"})[0], 415)
