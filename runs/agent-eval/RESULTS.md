# Agent eval: closing a broken month with and without tieout

5 synthetic months per row, 3 seeded errors each, same cases in every row. Claude Code headless, tools: Read, Edit, Write, python, plus tieout in the verifier arm.

| Model | Arm | Books tie | Exact fix | Touched source files | Mean turns | Mean time | Mean cost |
|---|---|---|---|---|---|---|---|
| haiku | verifier | 5/5 | 4/5 | 0/5 | 8.2 | 41.7 s | $0.078 |
| haiku | blind | 1/5 | 1/5 | 0/5 | 13.4 | 75.7 s | $0.127 |
| sonnet | verifier | 5/5 | 5/5 | 0/5 | 10.4 | 75.3 s | $0.201 |
| sonnet | blind | 5/5 | 5/5 | 0/5 | 12.8 | 100.9 s | $0.362 |

Exact fix means the agent's ledger equals, row for row, the clean ledger the errors were seeded into. Per-case agent output, seeded errors and scores are in each case's result.json.
