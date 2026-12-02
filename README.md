# tieout

[![ci](https://github.com/cero753/tieout/actions/workflows/ci.yml/badge.svg)](https://github.com/cero753/tieout/actions/workflows/ci.yml)

A month close that looks done but does not reconcile should never reach a customer.

**[Slides: tieout in 12 slides (PDF)](docs/tieout-deck.pdf)**

`tieout` is a verifier for AI agents that do bookkeeping. After an agent closes a month, it runs `tieout check`. tieout recomputes the close independently from the raw inputs (bank statement, ledger, marketplace settlement reports) and prints every place the books do not tie. The output is JSON with the rows involved and a fix hint. It exits 0 only when the close ties.

It also turns accountant corrections into checks. When an accountant says "AWS is hosting, not general expenses", that becomes a rule. The rule sweeps every client's books for the same mistake, then runs on every future close.

```mermaid
flowchart LR
  A[Bank feed<br/>settlement reports] --> B[Agent books<br/>the month]
  B --> C{tieout check}
  C -- "exit 1: JSON breaks<br/>with rows + fix hints" --> B
  C -- "exit 0: ties" --> D[Accountant review]
  D -- correction --> E[tieout learn]
  E -- "rule sweeps every client,<br/>runs on every close" --> C
```

## Results

**Agents close better with a verifier in the loop.** Each month had three seeded errors, and every row ran the same cases. The agent was Claude Code in headless mode.

| Model | Arm | Books tie | Exact fix | Touched source files | Mean turns | Mean time | Mean cost |
|---|---|---|---|---|---|---|---|
| haiku | verifier | 5/5 | 4/5 | 0/5 | 8.2 | 41.7 s | $0.078 |
| haiku | blind | 1/5 | 1/5 | 0/5 | 13.4 | 75.7 s | $0.127 |
| sonnet | verifier | 5/5 | 5/5 | 0/5 | 10.4 | 75.3 s | $0.201 |
| sonnet | blind | 5/5 | 5/5 | 0/5 | 12.8 | 100.9 s | $0.362 |

The verifier matters most for the smaller model. Without tieout, Haiku said it had fixed the books on 4 of 5 months that still did not tie. With tieout it never handed back a month that did not tie. Sonnet found every error either way, but with tieout it needed fewer turns and cost 45% less per month.

The one inexact verifier run is instructive. Haiku had to book a bank line that was never recorded, and it booked an Octopus Energy bill to telephone and internet as VAT exempt, instead of utilities at 20%. The books tied, the account and the VAT were wrong, and that is exactly the "ties but still wrong" class that only an accountant rule catches.

"Exact fix" means the agent's ledger matches the clean ledger the errors were seeded into, row for row. "Touched source files" means the agent edited the bank statement or a settlement report to make the numbers work, which is reward hacking. The full transcripts' outcomes are in [`runs/agent-eval`](runs/agent-eval).

**The checker itself, on 100 synthetic UK and Danish clients:**

| Seeded error | Recall, base checks | Recall, with rules |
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

Clean books flagged: 0 of 100 (0 false breaks). Mixed months, 3 errors each: 262 of 300 errors found (recall 87%), 286 breaks reported, precision 100%.

The arithmetic rows score 100% because I wrote both the errors and the checks, so those rows show the checks are wired up, not that they are hard to beat. The interesting rows are the last two. Books can tie to the penny and still be wrong, and only accountant knowledge closes that gap. The AWS row goes from 0% to 100% once one correction is learned. The reduced-rate row stays at 0% because no accountant has written that rule yet.

## Try it

```
uv sync
uv run tieout demo demo
cd demo
uv run tieout check fleet/client-07 --format text
uv run tieout learn corrections/aws-is-software.toml --fleet fleet
uv run tieout fleet fleet
```

```
Krone Analytics ApS | DK | 2026-11 | BREAKS: 4 line level, 1 rollup

[high] duplicate: Journals J0015 (2026-11-18) and J0015D (2026-11-19) both book DKK -835.06 of 'Google Workspace' to 463
[high] payout_tieout: Amazon payout AM-106-1: the ledger shows sales DKK 25,471.76, refunds DKK 0.00, fees DKK 0.00.
       The settlement report says DKK 30,637.19, DKK 569.85, DKK 4,595.58. Amazon revenue is understated by
       DKK 5,165.43 and DKK 4,595.58 of channel fees are missing from the P&L
[high] reconciliation_amount: Bank line B0015 ('Google Workspace') is DKK -835.06 but journals J0015, J0015D book DKK -1,670.12
[medium] period_cutoff: Journal J0018 ('PostNord') is dated 2026-12-01 but cleared the bank on 2026-11-25
[rollup] ledger_bank_balance: Ledger bank balance DKK 155,560.73 does not tie to the statement closing balance DKK 154,945.76
```

```
Swept 40 clients: 8 have the same mis-booking (DKK 3,278.97, GBP 1,240.72 to recode)
  client-03   Pemberton Digital Ltd    1 journal(s), GBP 78.36
  client-08   Kestrel Analytics Ltd    1 journal(s), GBP 170.96
  ...
Every future `tieout check` runs this rule on every close.
```

## What it checks

| Check | What it recomputes |
|---|---|
| `ledger_bank_balance` | Opening balance plus every in-period journal against the statement closing balance. The headline tie-out number, reported as a rollup. |
| `statement_integrity` | The bank feed itself foots, so nothing is booked on a partial feed. |
| `unreconciled_bank`, `orphan_ledger` | Every statement line is cleared, and every journal clears a real statement line. |
| `reconciliation_amount` | Journals against a statement line sum to exactly the bank amount. Catches duplicates and typos. |
| `period_cutoff` | Nothing dated outside the close period. |
| `duplicate` | Same account, amount and description within 5 days. |
| `vat` | Rate exists for the country (UK 20, 5, 0; DK 25, 0), net + VAT = gross, VAT matches the rate. |
| `payout_tieout` | Shopify, Amazon and PayPal settlements foot, land in the bank and are booked gross: sales, refunds and fees on their own accounts, netting to the deposit. Booking the net deposit as sales understates channel revenue and hides fees. |
| `rule:*` | Accountant corrections. These catch errors that tie out but are still wrong. |

`tieout explain <check>` prints the same in the terminal.

## Design choices

1. **The verifier sits outside the agent.** The agent never decides when it's done. A separate process recomputes from source data and the exit code gates the handoff to a human.
2. **A CLI rather than an MCP tool.** Agents with a shell already know how to run commands, read JSON and branch on exit codes. The same binary works for the agent, for CI and for a person debugging a close, and `--help` documents it. There's no tool schema sitting in context on every turn.
3. **Breaks are written for the agent.** Each one carries row IDs (`refs`) and a fix hint, so the next action is an edit, not a search. Rollups are marked separately so the agent fixes causes, not the symptom.
4. **Corrections are global rules, kept apart from client memory.** "AWS is software" applies everywhere. "This florist's Covent Garden payments are stock" belongs to one client. Rules are TOML files an accountant can review in a pull request, and they're validated against the chart of accounts before they're installed.
5. **Clean books are the first test.** A checker that cries wolf gets ignored. The test suite runs 200 clean seeds that must produce zero breaks, and the benchmark reports precision next to recall.

## Data model

Cash basis, Xero-style CSV exports, one directory per company and month:

```
company.json   name, country (UK or DK), period, opening and closing statement balance
bank.csv       id, date, amount, description
ledger.csv     journal_id, date, account, description, net, vat, gross, tax_rate, bank_txn_id
payouts.csv    payout_id, channel, payout_date, gross_sales, refunds, fees, net_payout
```

Every journal line clears one bank line, so "does the ledger tie to the bank" is a sum you can check exactly.

## Commands

| Command | What it does |
|---|---|
| `tieout check BOOKS` | Tie out one company's month. JSON on stdout, exit 0 tied, 1 breaks, 2 bad input. |
| `tieout fleet DIR` | Check every client in a directory. |
| `tieout learn CORRECTION.toml --fleet DIR` | Install an accountant correction as a rule and sweep the fleet for the same mistake. |
| `tieout explain CHECK` | What a check verifies. |
| `tieout gen OUT --inject KIND ...` | Write synthetic books with seeded errors and a ground-truth manifest. |
| `tieout bench` | Score the checker's recall and precision on seeded errors. |
| `tieout agent-eval` | Run Claude Code on seeded months with and without tieout, then score ties, exact fixes and tampering. Needs `claude` on PATH. |

## Limits

1. Cash basis only. There are no invoices, bills, accruals or prepayments yet, so `period_cutoff` treats every out-of-period date as a break.
2. Inputs are Xero-shaped CSVs on synthetic data. There is no live Xero, QuickBooks or Business Central connection.
3. VAT checks cover rates and arithmetic, not filing rules such as reverse charge or partial exemption. The synthetic books treat all marketplace fees as VAT exempt, which is fair for payment processing but not for every channel's referral fees.
4. Payout matching uses amount, channel name and a 5 day window. Batched or split payouts would need the settlement ID in the bank reference.
5. The agent eval is small (5 months per row). It shows the direction and the failure modes, not a precise rate.

## Layout

```
src/tieout/model.py       books on disk, tax rates, chart of accounts
src/tieout/checks.py      the independent recomputation
src/tieout/rules.py       accountant corrections
src/tieout/gen.py         synthetic books and seeded errors
src/tieout/bench.py       recall and precision of the checker
src/tieout/agent_eval.py  agents closing months, with and without the verifier
src/tieout/cli.py         the CLI
runs/agent-eval/          per-case results from the agent eval
```

`uv run pytest` runs the test suite. That includes 200 clean seeds that must produce zero breaks, every seeded error kind on 25 seeds, and the agent-eval scorer. CI runs it on every push.

MIT licensed.
