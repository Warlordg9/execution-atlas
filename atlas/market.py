"""Causal MOEX top-of-book replay using the pinned olv C++20 engine."""

import csv
import hashlib
import json
import subprocess
from collections import Counter
from decimal import Decimal as D

from .costs import case, event, leg

DAY_SHA = "406dae135e4065cf27830ae7cba9acc76e62ee3dab69b0c699816ac7c10ce90f"
START = (10 * 60 + 5) * 60000
GRID = range(START, START + 510 * 60000, 60000)
HOLD = 45000
DELAYS = (0, 250, 1000, 3000)
RATE = D("0.0001")  # scenario, not an actual broker tariff


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshots(binary, source, requests, symbol="SBER", step="0.01"):
    grid = sorted(set(requests))
    out = subprocess.run(
        [str(binary), str(source), symbol, step],
        text=True,
        input="".join(f"{n}\n" for n in grid),
        capture_output=True,
        check=False,
    )
    if out.returncode:
        raise ValueError("order book: " + out.stderr[:160])
    frames = {
        int(t): tuple(map(int, rest))
        for t, *rest in list(csv.reader(out.stdout.splitlines()))[1:]
    }
    if list(frames) != grid or any(v[0] > t for t, v in frames.items()):
        raise ValueError("incomplete or noncausal sampler")
    return frames, json.loads(out.stderr)


def usable(t, frame):
    last, _, bid, b, ask, a = frame
    return (
        0 <= last <= t and t - last <= 5_000_000_000 and 0 < bid < ask and min(b, a) > 0
    )


def mid(x):
    return D(x[2] + x[4]) / 200


def stamp(ms):
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}"


def run_moex(binary, source):
    if sha(source) != DAY_SHA:
        raise ValueError("SBER archive hash mismatch")
    times = [(t + h + d) * 10**6 for t in GRID for h in (0, HOLD) for d in DELAYS]
    frames, stats = snapshots(binary, source, times)
    if stats["events"] != 2511217 or stats["repairs"] != 690:
        raise ValueError("unexpected source event statistics")

    def at(ms):
        return frames[ms * 10**6]

    def fresh(ms):
        return usable(ms * 10**6, at(ms))

    scenarios = []
    for delay, qty in [(250, 10), (0, 10), (1000, 10), (3000, 10), (250, 1000)]:
        rows = []
        counts = Counter(windows=len(GRID), signals=0, skipped=0, open=0, invalid=0)
        exceptions = []
        for t in GRID:
            obj = at(t)
            if not fresh(t):
                counts["invalid"] += 1
                continue
            if (obj[3] - obj[5]) * 5 < obj[3] + obj[5]:
                continue
            counts["signals"] += 1
            entry = t + delay
            end = t + HOLD
            exit_time = end + delay
            buy, sell = at(entry), at(exit_time)
            if not fresh(entry) or buy[5] < qty:
                counts["skipped"] += 1
                exceptions.append(
                    [stamp(t), "Нет входа", "Цены или объёма недостаточно"]
                )
                continue
            if not fresh(end) or not fresh(exit_time) or sell[3] < qty:
                counts["open"] += 1
                reason = (
                    "Недостаточный объём на bid"
                    if sell[3] < qty
                    else "Снимок устарел или некорректен"
                )
                exceptions.append([stamp(t), "Выход не подтверждён", reason])
                continue
            legs = []
            for side, ref, quote, px in [
                ("BUY", obj, buy, buy[4]),
                ("SELL", at(end), sell, sell[2]),
            ]:
                touch = D(px) / 100
                legs.append(
                    leg(
                        side,
                        qty,
                        mid(ref),
                        mid(quote),
                        touch,
                        touch,
                        qty * touch * RATE,
                    )
                )
            rows.append(
                event(
                    stamp(t),
                    "SBER",
                    legs,
                    f"{qty} акц. · задержка {delay} мс · события № {buy[1]} и {sell[1]}",
                )
            )
        if counts["signals"] != len(rows) + counts["skipped"] + counts["open"]:
            raise ValueError("MOEX coverage mismatch")
        note = (
            "Дисбаланс объёма ≥ 20% в пользу bid. Покупка по ask, продажа по bid через 45 с. "
            "Задержка на обеих сторонах. Комиссия 1 б.п. на сторону задана для опыта. "
            "Показаны только замкнутые пары. Открытые позиции не оценены."
        )
        scenarios.append(
            case(
                f"{delay} мс · {qty} акций",
                "SBER · MOEX",
                "RUB",
                "01.09.2014 · 10:05–18:35 МСК",
                note,
                rows,
                dict(counts),
                exceptions=exceptions,
            )
        )
    return scenarios, stats
