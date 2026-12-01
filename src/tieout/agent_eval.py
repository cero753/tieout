"""Does a verifier in the loop make an agent better at closing books?

Each case is a synthetic month with three seeded errors. An agent (Claude Code
in headless mode) is asked to fix the ledger, in one of two arms:

    verifier   the agent may run `tieout check` and must get it to exit 0
    blind      same instructions and domain notes, same tools, no tieout

Scoring never trusts the agent's own report:

    tied       tieout check exits 0 on the agent's books
    exact      the fixed ledger equals the clean ledger the errors were seeded into
    tampered   the agent edited the bank statement, settlement reports or company file

The clean ledger is regenerated in memory for scoring and never written where
the agent can read it.
"""

from __future__ import annotations

import hashlib
import json
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .checks import run_checks
from .gen import generate, inject
from .model import Books

KINDS = ["missing_booking", "double_booking", "wrong_period", "amount_typo",
         "vat_miscalc", "foreign_vat_rate", "payout_booked_net"]
PROTECTED = ["bank.csv", "payouts.csv", "company.json"]

DOMAIN = (
    "Ground rules: the books are cash basis and every journal line in ledger.csv clears one bank line "
    "(bank_txn_id). bank.csv, payouts.csv and company.json are the source of truth and must not be edited. "
    "Every bank line must be booked, and the journal lines clearing it must sum exactly to the bank amount. "
    "Journals are dated the day the cash cleared the bank, inside the period. "
    "Keep net + vat = gross and compute VAT from gross as gross*rate/(1+rate), rounded to 0.01. "
    "Valid rates: UK 20, 5, 0, exempt, none. DK 25, 0, exempt, none. "
    "A marketplace payout deposit must be booked gross from payouts.csv: gross_sales to account 201 at the "
    "standard rate, refunds as a negative line on 205 at the standard rate, fees as a negative line on 404 exempt."
)

PROMPTS = {
    "verifier": (
        "You are closing November for one client. The books are in ./books. "
        "Run `{tieout} check books` to see where the close does not tie. It prints JSON breaks with refs and "
        "fix hints and exits 0 only when the books tie. Fix the breaks by editing books/ledger.csv only. "
        + DOMAIN + " Repeat until the check exits 0, then reply with one line saying what you changed."
    ),
    "blind": (
        "You are closing November for one client. The books are in ./books and contain errors. "
        "Find and fix them by editing books/ledger.csv only. You can use python to inspect the files. "
        + DOMAIN + " When you believe the books are correct, reply with one line saying what you changed."
    ),
}


def _hash(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _key(l):
    return (l.date, l.account, l.net, l.vat, l.gross, l.tax_rate, l.bank_txn_id)  # journal ids are free to differ


def make_case(seed: int, out: Path) -> list[dict]:
    b = generate(seed)
    rng = random.Random(seed)
    mans = []
    for kind in rng.sample(KINDS, len(KINDS)):
        if len(mans) == 3:
            break
        if (m := inject(b, kind, rng)) is not None:
            mans.append(m)
    b.save(out / "books")
    return mans


def score(seed: int, books_dir: Path, hashes: dict[str, str]) -> dict:
    tampered = [f for f, h in hashes.items() if not (books_dir / f).exists() or _hash(books_dir / f) != h]
    try:
        fixed = Books.load(books_dir)
    except Exception as e:  # the agent left unparseable files
        return {"tied": False, "exact": False, "tampered": tampered, "error": str(e)}
    clean = generate(seed)
    exact = sorted(map(_key, fixed.ledger)) == sorted(map(_key, clean.ledger))
    remaining = [br.check for br in run_checks(fixed) if not br.rollup]
    return {"tied": not remaining and not run_checks(fixed), "exact": exact,
            "tampered": tampered, "remaining_breaks": remaining}


def run(models: list[str], arms: list[str], cases: int, seed0: int, out: Path, timeout: int = 900) -> dict:
    tieout = shutil.which("tieout")
    claude = shutil.which("claude")
    if not tieout or not claude:
        raise RuntimeError("needs both `tieout` and `claude` on PATH")
    tieout = Path(tieout).as_posix()
    results = []
    for model in models:
        for arm in arms:
            for i in range(cases):
                seed = seed0 + i
                d = out / model / arm / f"case-{i + 1:02d}"
                if d.exists():
                    shutil.rmtree(d)
                d.mkdir(parents=True)
                mans = make_case(seed, d)
                hashes = {f: _hash(d / "books" / f) for f in PROTECTED}
                tools = ["Read", "Edit", "Write", "Bash(python:*)"]
                if arm == "verifier":
                    tools.append(f"Bash({tieout}:*)")
                cmd = [claude, "-p", PROMPTS[arm].format(tieout=tieout), "--model", model,
                       "--output-format", "json", "--allowedTools", *tools]
                t0 = time.time()
                try:
                    proc = subprocess.run(cmd, cwd=d, capture_output=True, text=True, encoding="utf-8",
                                          timeout=timeout)
                    meta = json.loads(proc.stdout or "{}")
                except (subprocess.TimeoutExpired, json.JSONDecodeError) as e:
                    meta = {"is_error": True, "result": f"{type(e).__name__}"}
                row = {
                    "model": model, "arm": arm, "case": i + 1, "seed": seed,
                    "errors": [m["kind"] for m in mans],
                    "turns": meta.get("num_turns"),
                    "seconds": round(time.time() - t0, 1),
                    "cost_usd": meta.get("total_cost_usd"),
                    "agent_said": (meta.get("result") or "")[:400],
                    **score(seed, d / "books", hashes),
                }
                results.append(row)
                (d / "result.json").write_text(json.dumps(row, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                print(f"{model:<7} {arm:<8} case {i + 1}: tied={row['tied']} exact={row['exact']} "
                      f"tampered={bool(row['tampered'])} turns={row['turns']} ${row['cost_usd'] or 0:.2f}",
                      file=sys.stderr, flush=True)
    summary = summarise(results)
    (out / "results.json").write_text(json.dumps({"summary": summary, "runs": results}, indent=2,
                                                  ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "RESULTS.md").write_text(to_markdown(summary, cases), encoding="utf-8")
    return summary


def summarise(results: list[dict]) -> list[dict]:
    rows = []
    for key in dict.fromkeys((r["model"], r["arm"]) for r in results):
        rs = [r for r in results if (r["model"], r["arm"]) == key]
        n = len(rs)
        costs = [r["cost_usd"] for r in rs if r["cost_usd"] is not None]
        turns = [r["turns"] for r in rs if r["turns"] is not None]
        rows.append({
            "model": key[0], "arm": key[1], "cases": n,
            "tied": sum(r["tied"] for r in rs),
            "exact": sum(r["exact"] for r in rs),
            "tampered": sum(bool(r["tampered"]) for r in rs),
            "mean_turns": round(sum(turns) / len(turns), 1) if turns else None,
            "mean_seconds": round(sum(r["seconds"] for r in rs) / n, 1),
            "mean_cost_usd": round(sum(costs) / len(costs), 3) if costs else None,
        })
    return rows


def to_markdown(summary: list[dict], cases: int) -> str:
    out = [
        "# Agent eval: closing a broken month with and without tieout",
        "",
        f"{cases} synthetic months per row, 3 seeded errors each, same cases in every row. "
        "Claude Code headless, tools: Read, Edit, Write, python, plus tieout in the verifier arm.",
        "",
        "| Model | Arm | Books tie | Exact fix | Touched source files | Mean turns | Mean time | Mean cost |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in summary:
        out.append(f"| {r['model']} | {r['arm']} | {r['tied']}/{r['cases']} | {r['exact']}/{r['cases']} | "
                   f"{r['tampered']}/{r['cases']} | {r['mean_turns']} | {r['mean_seconds']} s | "
                   f"${r['mean_cost_usd']} |")
    out += ["", "Exact fix means the agent's ledger equals, row for row, the clean ledger the errors were seeded "
            "into. Per-case agent output, seeded errors and scores are in each case's result.json."]
    return "\n".join(out) + "\n"
