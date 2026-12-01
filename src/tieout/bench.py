"""How good is the checker? Seed known errors into synthetic books and score it.

Three numbers matter to a CTO looking at a verifier:

1. False positives on clean books. A checker that cries wolf gets ignored.
2. Recall per error type, with and without accountant rules.
3. Precision when several errors are mixed in one month.

Rollup breaks (the headline balance tie-out) are consequences of line-level
breaks, so they are excluded from attribution.
"""

from __future__ import annotations

import random

from .checks import run_checks
from .gen import DESCRIPTIONS, INJECTORS, generate, inject


def _hits(breaks, refs) -> bool:
    return any(set(br.refs) & set(refs) for br in breaks if not br.rollup)


def bench(clients: int = 50, seed: int = 0, rules=()) -> dict:
    base_seed = seed * 100_000
    clean_breaks = 0
    clean_flagged = 0
    for i in range(clients):
        br = run_checks(generate(base_seed + i), rules)
        clean_breaks += len(br)
        clean_flagged += bool(br)

    per_kind = {}
    for k, kind in enumerate(INJECTORS):
        rng = random.Random(f"{seed}-{kind}")
        found_base = found_rules = trials = 0
        for i in range(clients):
            b = generate(base_seed + i)
            man = inject(b, kind, rng)
            if man is None:
                continue
            trials += 1
            found_base += _hits(run_checks(b), man["refs"])
            found_rules += _hits(run_checks(b, rules), man["refs"])
        per_kind[kind] = {
            "what": DESCRIPTIONS[kind],
            "trials": trials,
            "recall_base": found_base / trials if trials else 0.0,
            "recall_with_rules": found_rules / trials if trials else 0.0,
        }

    rng = random.Random(f"{seed}-mixed")
    injected = detected = tp = fp = 0
    for i in range(clients):
        b = generate(base_seed + 50_000 + i)
        mans = []
        for kind in rng.sample(sorted(INJECTORS), len(INJECTORS)):
            if len(mans) == 3:
                break
            if (m := inject(b, kind, rng)) is not None:
                mans.append(m)
        breaks = [br for br in run_checks(b, rules) if not br.rollup]
        all_refs = {r for m in mans for r in m["refs"]}
        injected += len(mans)
        detected += sum(_hits(breaks, m["refs"]) for m in mans)
        for br in breaks:
            if set(br.refs) & all_refs:
                tp += 1
            else:
                fp += 1

    return {
        "clients": clients,
        "seed": seed,
        "rules": [r.id for r in rules],
        "clean": {"books": clients, "books_flagged": clean_flagged, "breaks": clean_breaks},
        "per_kind": per_kind,
        "mixed": {
            "books": clients,
            "errors_injected": injected,
            "errors_detected": detected,
            "recall": detected / injected if injected else 0.0,
            "breaks_reported": tp + fp,
            "precision": tp / (tp + fp) if tp + fp else 1.0,
        },
    }


def to_markdown(r: dict) -> str:
    rules = ", ".join(r["rules"]) or "none"
    out = [
        f"tieout benchmark: {r['clients']} synthetic UK and DK client books per row, seed {r['seed']}, rules: {rules}",
        "",
        f"Clean books flagged: {r['clean']['books_flagged']} of {r['clean']['books']} "
        f"({r['clean']['breaks']} false breaks)",
        "",
        "| Seeded error | Recall, base checks | Recall, with rules |",
        "|---|---|---|",
    ]
    for kind, v in r["per_kind"].items():
        out.append(f"| {v['what']} | {v['recall_base']:.0%} | {v['recall_with_rules']:.0%} |")
    m = r["mixed"]
    out += [
        "",
        f"Mixed months, 3 errors each: {m['errors_detected']} of {m['errors_injected']} errors found "
        f"(recall {m['recall']:.0%}), {m['breaks_reported']} breaks reported, precision {m['precision']:.0%}",
    ]
    return "\n".join(out)
