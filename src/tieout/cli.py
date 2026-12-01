"""tieout: recompute a month close and say exactly where it does not tie.

Built to be called by an agent from a terminal. `check` prints JSON on stdout
and exits 0 when the close ties, 1 when there are breaks, 2 on bad input.
Every break names the rows it is about and carries a fix hint.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from . import rules as rules_mod
from .bench import bench, to_markdown
from .checks import EXPLAIN, report, run_checks
from .gen import DK_NAMES, INJECTORS, UK_NAMES, generate, inject
from .model import Books

EPILOG = """\
agent loop:
  tieout check BOOKS            # exit 1 + JSON breaks
  edit ledger.csv using each break's refs and fix
  tieout check BOOKS            # repeat until exit 0, then hand to the accountant

examples:
  tieout demo demo && cd demo
  tieout check fleet/client-07 --format text
  tieout fleet fleet
  tieout learn corrections/aws-is-software.toml --fleet fleet
  tieout bench --clients 100
"""


def _rules_dir(arg: str | None) -> str | None:
    if arg:
        return arg
    if os.environ.get("TIEOUT_RULES"):
        return os.environ["TIEOUT_RULES"]
    return "rules" if Path("rules").is_dir() else None


def _clients(fleet: str) -> list[Path]:
    return sorted(p for p in Path(fleet).iterdir() if (p / "company.json").exists())


def _text(rep: dict) -> str:
    s = rep["summary"]
    head = f"{rep['company']} | {rep['country']} | {rep['period']} | "
    if rep["status"] == "tied":
        head += f"TIED ({s['bank_lines']} bank lines, {s['journal_lines']} journal lines, {s['payouts']} payouts)"
        return head
    head += f"BREAKS: {s['breaks']} line level, {s['rollups']} rollup"
    lines = [head, ""]
    for br in rep["breaks"]:
        tag = "rollup" if br.get("rollup") else br["severity"]
        lines.append(f"[{tag}] {br['check']}: {br['message']}")
        lines.append(f"    refs: {', '.join(br['refs'])}")
        lines.append(f"    fix:  {br['fix']}")
    return "\n".join(lines)


def cmd_check(a) -> int:
    rules = rules_mod.load_rules(_rules_dir(a.rules))
    b = Books.load(a.books)
    rep = report(b, run_checks(b, rules), rules)
    print(_text(rep) if a.format == "text" else json.dumps(rep, indent=2, ensure_ascii=False))
    return 0 if rep["status"] == "tied" else 1


def cmd_fleet(a) -> int:
    rules = rules_mod.load_rules(_rules_dir(a.rules))
    rows = []
    for p in _clients(a.fleet):
        b = Books.load(p)
        breaks = [br for br in run_checks(b, rules) if not br.rollup]
        top = Counter(br.check for br in breaks).most_common(3)
        rows.append((p.name, b.company.name, b.company.country, len(breaks), ", ".join(f"{c} x{n}" for c, n in top)))
    tied = sum(1 for r in rows if r[3] == 0)
    if a.format == "json":
        print(json.dumps({"clients": len(rows), "tied": tied, "rules": [r.id for r in rules],
                          "rows": [dict(zip(("dir", "company", "country", "breaks", "top"), r)) for r in rows]},
                         indent=2, ensure_ascii=False))
    else:
        print(f"{len(rows)} clients, {tied} tied, {len(rows) - tied} with breaks. "
              f"Rules: {', '.join(r.id for r in rules) or 'none'}")
        for d, name, c, n, top in rows:
            if n or a.all:
                print(f"  {d:<11} {name:<24} {c}  {'TIED' if not n else f'{n} breaks'}  {top}")
    return 0 if tied == len(rows) else 1


def cmd_learn(a) -> int:
    rules_dir = _rules_dir(a.rules) or "rules"
    rule = rules_mod.install(a.correction, rules_dir)
    hits = []
    totals: dict[str, Decimal] = {}
    for p in _clients(a.fleet):
        b = Books.load(p)
        found = rules_mod.apply_rules(b, [rule])
        if found:
            amount = sum((abs(br.amount) for br in found), Decimal("0"))
            hits.append((p.name, b.company.name, len(found), b.company.currency, amount))
            totals[b.company.currency] = totals.get(b.company.currency, Decimal("0")) + amount
    n = len(_clients(a.fleet))
    if a.format == "json":
        print(json.dumps({"rule": rule.id, "installed": str(rule.source), "clients_swept": n,
                          "clients_affected": len(hits),
                          "hits": [dict(zip(("dir", "company", "journals", "currency", "amount"), (h[0], h[1], h[2], h[3], str(h[4])))) for h in hits]},
                         indent=2, ensure_ascii=False))
    else:
        print(f"Installed rule {rule.id} ({rule.author}) into {rule.source}")
        print(f"  {rule.reason}")
        print(f"Swept {n} clients: {len(hits)} have the same mis-booking "
              f"({', '.join(f'{c} {v:,.2f}' for c, v in sorted(totals.items())) or 'nothing'} to recode)")
        for d, name, k, cur, amt in hits:
            print(f"  {d:<11} {name:<24} {k} journal(s), {cur} {amt:,.2f}")
        print("Every future `tieout check` runs this rule on every close.")
    return 0


def cmd_explain(a) -> int:
    key = "rule" if a.check.startswith("rule") else a.check
    if key not in EXPLAIN:
        print(f"unknown check {a.check!r}. Known: {', '.join(EXPLAIN)}", file=sys.stderr)
        return 2
    print(f"{a.check}: {EXPLAIN[key]}")
    return 0


def cmd_gen(a) -> int:
    b = generate(a.seed, a.country)
    rng = random.Random(a.seed)
    manifest = []
    for k in a.inject:
        m = inject(b, k, rng)
        if m is None:
            print(f"tieout: these books have nothing for {k} to target, skipped", file=sys.stderr)
        else:
            manifest.append(m)
    b.save(a.out)
    if manifest:
        (Path(a.out) / "_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {b.company.name} ({b.company.country}) to {a.out}"
          + (f" with {len(manifest)} seeded error(s), see _manifest.json" if manifest else ""))
    return 0


def cmd_demo(a) -> int:
    root = Path(a.out)
    fleet = root / "fleet"
    quirky = []
    used: set[str] = set()
    for i in range(a.clients):
        quirks = ("aws_to_general",) if i % 5 == 2 else ()
        b = generate(100 + i, quirks=quirks)
        if b.company.name in used:  # keep demo names unique; names never touch the rng
            pool = UK_NAMES if b.company.country == "UK" else DK_NAMES
            suffix = " Ltd" if b.company.country == "UK" else " ApS"
            b.company.name = next(n + suffix for n in pool if n + suffix not in used)
        used.add(b.company.name)
        d = fleet / f"client-{i + 1:02d}"
        if i == 6:
            rng = random.Random(7)
            manifest = [inject(b, k, rng) for k in ("payout_booked_net", "double_booking", "wrong_period")]
            b.save(d)
            (d / "_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        else:
            b.save(d)
        if quirks:
            quirky.append(d.name)
    (root / "corrections").mkdir(parents=True, exist_ok=True)
    (root / "corrections" / "aws-is-software.toml").write_text(rules_mod.AWS_CORRECTION, encoding="utf-8")
    (root / "rules").mkdir(exist_ok=True)
    print(f"Demo fleet of {a.clients} clients in {fleet}")
    print("  client-07 has a broken November: a net-booked payout, a double booking and a December date.")
    print(f"  {len(quirky)} clients have AWS booked to general expenses. Their books still tie.")
    print(f"Next: cd {root} and run `tieout check fleet/client-07 --format text`")
    return 0


def cmd_bench(a) -> int:
    rules = rules_mod.load_rules(a.rules) if a.rules else [rules_mod.parse_rule(rules_mod.AWS_CORRECTION)]
    r = bench(a.clients, a.seed, rules)
    print(json.dumps(r, indent=2) if a.format == "json" else to_markdown(r))
    return 0


def cmd_agent_eval(a) -> int:
    from .agent_eval import run, to_markdown
    summary = run(a.models, a.arms, a.cases, a.seed, Path(a.out))
    print(to_markdown(summary, a.cases))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tieout", description=__doc__,
                                epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("check", help="tie out one company's month; JSON breaks, exit 1 if any")
    s.add_argument("books", help="books directory: company.json, bank.csv, ledger.csv, payouts.csv")
    s.add_argument("--rules", help="accountant rules dir (default $TIEOUT_RULES or ./rules)")
    s.add_argument("--format", choices=["json", "text"], default="json")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("fleet", help="check every client in a directory")
    s.add_argument("fleet")
    s.add_argument("--rules")
    s.add_argument("--all", action="store_true", help="also list tied clients")
    s.add_argument("--format", choices=["json", "text"], default="text")
    s.set_defaults(fn=cmd_fleet)

    s = sub.add_parser("learn", help="install an accountant correction as a rule and sweep the fleet for the same mistake")
    s.add_argument("correction", help="correction TOML (see `tieout explain rule`)")
    s.add_argument("--fleet", required=True)
    s.add_argument("--rules")
    s.add_argument("--format", choices=["json", "text"], default="text")
    s.set_defaults(fn=cmd_learn)

    s = sub.add_parser("explain", help="what a check verifies")
    s.add_argument("check", help=", ".join(EXPLAIN))
    s.set_defaults(fn=cmd_explain)

    s = sub.add_parser("gen", help="write synthetic books, optionally with seeded errors")
    s.add_argument("out")
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--country", choices=["UK", "DK"])
    s.add_argument("--inject", nargs="*", default=[], choices=sorted(INJECTORS))
    s.set_defaults(fn=cmd_gen)

    s = sub.add_parser("demo", help="write a demo fleet, a broken client and a sample correction")
    s.add_argument("out")
    s.add_argument("--clients", type=int, default=40)
    s.set_defaults(fn=cmd_demo)

    s = sub.add_parser("bench", help="seed known errors into synthetic books and score the checker")
    s.add_argument("--clients", type=int, default=50)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--rules", help="rules dir (default: the bundled AWS correction)")
    s.add_argument("--format", choices=["json", "markdown"], default="markdown")
    s.set_defaults(fn=cmd_bench)

    s = sub.add_parser("agent-eval", help="run Claude Code on seeded months, with and without tieout, and score it")
    s.add_argument("--models", nargs="+", default=["haiku", "sonnet"])
    s.add_argument("--arms", nargs="+", default=["verifier", "blind"], choices=["verifier", "blind"])
    s.add_argument("--cases", type=int, default=5)
    s.add_argument("--seed", type=int, default=900)
    s.add_argument("--out", default="runs/agent-eval")
    s.set_defaults(fn=cmd_agent_eval)
    return p


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a)
    except (OSError, ValueError, KeyError) as e:
        print(f"tieout: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
