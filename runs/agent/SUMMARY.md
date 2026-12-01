# Agent run: Claude Sonnet closes client-07

Books: demo client-07 (Krone Analytics ApS, DK, November 2026) with three seeded errors:
a net-booked Amazon payout, a duplicated Google Workspace bill and a PostNord payment dated into December.

The agent got one instruction: run `tieout check books`, fix `ledger.csv` until it exits 0, never edit the bank statement or settlement reports.
Tools allowed: the tieout binary, Read, Edit, Write. Nothing else.

Result: tied in 12 turns, 48 s, $0.29.
The fixed ledger is identical, row for row, to the clean ground truth the errors were seeded into.

`ledger.before.csv` is the broken ledger, `books/ledger.csv` is the agent's fix.

Agent's own summary:

The books now tie (exit 0, 0 breaks). Summary of changes to `books/ledger.csv`:

1. Deleted duplicate journal J0015D ("Google Workspace", -835.06) â€” only one bank line (B0015) cleared, so the second booking was a dupe.
2. Rebuilt J0010 (Amazon AM-106-1) into three lines per the settlement report: sales 30,637.19 (net 24,509.75 / VAT 6,127.44), refunds -569.85 (net -455.88 / VAT -113.97), fees -4,595.58 (exempt) â€” previously only net payout was booked as sales, hiding the real revenue and fees.
3. Re-dated J0018 (PostNord) from 2026-12-01 to 2026-11-25 to match when it actually cleared the bank, keeping it in the November close.
