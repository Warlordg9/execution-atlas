# Execution Atlas

A local transaction cost analysis tool for research teams. Link each decision to its fills and attribute execution costs to timing, crossing the spread, deviation from the quoted price and explicit fees. Prices stay in their quote currency.

[Download the offline kit](https://github.com/Warlordg9/execution-atlas/raw/refs/heads/main/docs/Execution_Atlas.zip) · [Sample report](Execution_Atlas.pdf) · [Order schema](../examples/orders.csv) · [Fill schema](../examples/fills.csv)

## Try the product

Extract the ZIP and open Execution_Atlas.html. The interface is currently in Russian. MOEX shows an order-book replay. DeFi compares execution scenarios on historical ETH signals. Заявки shows synthetic orders and fills. Расходы ×2 doubles explicit costs at unchanged prices. Click a row to inspect the attribution.

For a new statement use Python 3.9+ from the extracted directory. The CSV workflow uses only the standard library.

```bash
python3 -m atlas audit --orders examples/orders.csv --fills examples/fills.csv --out runs/client
python3 -m atlas serve
```

The first command creates an HTML report and JSON in a new folder. The second runs a loopback-only service at http://127.0.0.1:8091. Click Сверить CSV to select two files. No trading credentials are required. Do not expose this service publicly or share raw statements in Issues.

## What is verified

- C++20 links against the pinned MOEX OrderLog Audit library. The sampler preserves source order for identical timestamps. An end-to-end test enriches a synthetic order with market references and reconciles the fill.
- A Python adapter calls a pinned DeFi Strategy Factory snapshot, checks 89 signals and 356 allocation decisions, and prices 15 entries across three scenarios.
- The same signed accounting kernel handles both simulations and external orders. Positive shortfall indicates cost. A partial fill contributes only its executed quantity. An order with no fills stays in the exceptions list.
- The published sample includes one SBER session from 2014 and 18 months of ETH history from 2025–26. These are separate studies. They cannot establish future profitability. The Uniswap scenario uses hourly proxy prices and assumed gas. It is not a historical executable quote.

## Private deployment and acceptance

Version 0.2 adds a batch workflow and a separate, authenticated single-tenant service. Run the following commands in the extracted ZIP. The first run writes a report and a manifest. The second reconstructs and byte-compares every output. Exit code 3 indicates discrepancies requiring analyst review. Code 2 indicates invalid data or a failed check.

```bash
python3 -m atlas pilot --input examples/pilot/day-1 --out runs/day-1
python3 -m atlas check-run --input examples/pilot/day-1 --out runs/day-1
```

Open demo/review.html to inspect a fee discrepancy. The two bundled sessions are synthetic. For deployment, see the [operations guide](operations.md), [Compose service](../deploy/compose.yaml) and [synthetic qualification results](qualification.json). The local browser service is intended for an individual workstation only.

## First pilot

The initial buyer is a trading team whose analysts manually reconcile broker statements with strategy logs. Scope one desk, one statement format, two sessions and a reproducible explanation of five cases, including partial and missing fills. Measure preparation time and reconcile the control totals before proposing a recurring service. No paying customers or measured time savings are claimed.
