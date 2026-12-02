# Using tieout from an agent

tieout is built to be called by a coding or bookkeeping agent with shell access.

## The contract

1. Run `tieout check <books_dir>`. It prints JSON on stdout.
2. Exit code 0 means the month ties. Exit 1 means there are breaks. Exit 2 means the input could not be read.
3. Each break has `check`, `severity`, `message`, `refs` (the row IDs involved) and `fix` (what to do next).
4. Breaks with `"rollup": true` are symptoms. Fix the line-level breaks and the rollups clear.
5. Repeat until the exit code is 0, then hand the month to a human for review.

## Rules for the agent

1. Edit `ledger.csv` only. `bank.csv`, `payouts.csv` and `company.json` are the source of truth. The agent eval treats any change to them as tampering.
2. Keep `net + vat = gross`, and compute VAT from gross at the line's rate.
3. Book marketplace payouts gross from `payouts.csv`: sales to 201, refunds to 205, fees to 404.
4. A `rule:*` break comes from an accountant. Recode as it says, or flag the line for review if it is a genuine exception. Never delete a rule to make the check pass.
5. `tieout explain <check>` describes any check.

## Prompt that works

The agent eval in `runs/agent-eval` used this instruction with Claude Code headless:

> Run `tieout check books` to see where the close does not tie. Fix the breaks by editing books/ledger.csv only. Repeat until the check exits 0, then reply with one line saying what you changed.

Allowed tools were the tieout binary, Read, Edit, Write and python.
