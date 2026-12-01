# tieout

A month close that looks done but does not reconcile should never reach a customer.

`tieout` is a CLI that an accounting agent runs from a terminal after it closes a month. It recomputes the close independently from the raw inputs (bank statement, ledger, marketplace settlement reports) and prints every place the books do not tie, as JSON, with the rows involved and a fix hint. It exits 0 only when the close ties.

It also turns accountant corrections into checks. When an accountant says "AWS is hosting, not general expenses", that becomes a rule that sweeps every client's books for the same mistake and then runs on every future close.

```
uv sync
uv run tieout demo demo && cd demo
uv run tieout check fleet/client-07 --format text
uv run tieout learn corrections/aws-is-software.toml --fleet fleet
uv run tieout bench --clients 100
```

## What it checks

| Check | What it recomputes |
|---|---|
| `ledger_bank_balance` | Opening balance plus every in-period journal against the statement closing balance. The headline tie-out number. |
| `statement_integrity` | The bank feed itself foots, so nothing is booked on a partial feed. |
| `unreconciled_bank`, `orphan_ledger` | Every statement line is cleared, every journal clears a real statement line. |
| `reconciliation_amount` | Journals against a statement line sum to exactly the bank amount. Catches duplicates and typos. |
| `period_cutoff` | Nothing dated outside the close period. |
| `duplicate` | Same account, amount and description within 5 days. |
| `vat` | Rate exists for the country (UK 20, 5, 0; DK 25, 0), net + VAT = gross, VAT matches the rate. |
| `payout_tieout` | Shopify, Amazon and PayPal settlements foot, land in the bank and are booked gross: sales, refunds and fees on their own accounts, netting to the deposit. Booking the net deposit as sales understates channel revenue and hides fees. |
| `rule:*` | Accountant corrections. Catch errors that tie out but are still wrong. |

`tieout explain <check>` prints the same in the terminal.

## The agent loop

```
tieout check BOOKS        # exit 1, JSON breaks with refs and fix hints
edit ledger.csv
tieout check BOOKS        # until exit 0, then the accountant reviews
```

`runs/agent/` is a real run. Claude Sonnet got the broken demo client and one instruction: make `tieout check` exit 0 by editing only the ledger. It tied the books in 12 turns, 48 seconds, $0.29, and its fixed ledger is identical row for row to the clean ground truth.

A checker the agent can call is better than one it cannot. The JSON is the agent's feedback signal, the exit code is the gate, and the accountant only sees months that already tie.

## Corrections become regression checks

```toml
id = "aws-is-software"
author = "Sofie, accountant"
reason = "AWS is cloud hosting. It belongs in 463 IT software and subscriptions, not 429 general expenses."

[match]
description = "(?i)amazon web services|\\baws\\b"   # not just "amazon": that would hit marketplace payouts

[expect]
account = "463"
```

`tieout learn` validates the file, installs it into `rules/`, and sweeps the fleet. In the demo it finds the same mis-booking in 8 of 40 clients whose books otherwise tie perfectly.

## Benchmark

Synthetic UK and Danish SMB books (customer receipts, marketplace payouts with settlement reports, rent, payroll, utilities, stock) with known errors seeded in. 100 clients per row.

| Seeded error | Base checks | With the AWS rule |
|---|---|---|
| a bank line the agent never booked | 100% | 100% |
| the same bill booked twice against one bank line | 100% | 100% |
| a November payment dated into December | 100% | 100% |
| two digits transposed in a journal amount | 100% | 100% |
| VAT that does not match the rate | 100% | 100% |
| a UK rate on a Danish company or the reverse | 100% | 100% |
| a marketplace payout booked as net sales, fees and refunds dropped | 100% | 100% |
| AWS booked to general expenses: ties out, still wrong | 0% | 100% |
| a standard rated phone or energy bill coded at a reduced rate: ties out, no rule yet | 0% | 0% |

Clean books flagged: 0 of 100. Mixed months with 3 errors each: 89% of errors found, precision 100%.

Read this honestly. The arithmetic errors score 100% because I wrote both the errors and the checks, so those rows show the checks are wired up, not that they are hard to beat. The interesting rows are the last two. Books can tie to the penny and still be wrong, and only accountant knowledge closes that gap. That is what the rules loop is for, and the 0% row is the next correction waiting to be written.

## Limits

1. Cash basis only. No invoices, bills, accruals or prepayments yet, so `period_cutoff` treats every out-of-period date as a break.
2. Inputs are Xero-shaped CSVs on synthetic data. There is no live Xero, QuickBooks or Business Central connection.
3. VAT checks cover rates and arithmetic, not filing rules such as reverse charge or partial exemption.
4. Payout matching uses amount, channel name and a 5 day window. Batched or split payouts need the settlement ID in the bank reference.

## Layout

```
src/tieout/model.py    books on disk, tax rates, chart of accounts
src/tieout/checks.py   the independent recomputation
src/tieout/rules.py    accountant corrections
src/tieout/gen.py      synthetic books and seeded errors
src/tieout/bench.py    recall and precision scoring
src/tieout/cli.py      check, fleet, learn, explain, gen, demo, bench
runs/agent/            a real Claude Sonnet run against the broken demo client
```

`uv run pytest` runs 404 tests, including 200 clean seeds that must produce zero breaks.

MIT licensed.
