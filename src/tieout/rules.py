"""Accountant corrections, compiled into checks that run on every close.

An accountant who spots a mis-booking writes a small TOML file:

    id = "aws-is-software"
    author = "Sofie, accountant"
    reason = "AWS is cloud hosting. It belongs in IT software, not general expenses."

    [match]
    description = "(?i)amazon web services|\\baws\\b"

    [expect]
    account = "463"

`tieout learn` validates it, installs it into the rules directory and sweeps
every client's books for the same mistake. From then on `tieout check` runs
it on every close, so the correction is a regression test, not a memo.
"""

from __future__ import annotations

import re
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .model import ACCOUNTS, TAX_RATES, Books


@dataclass
class Rule:
    id: str
    reason: str
    author: str
    pattern: re.Pattern
    expect_account: str | None
    expect_tax_rate: str | None
    source: Path | None = None


AWS_CORRECTION = '''id = "aws-is-software"
author = "Sofie, accountant"
reason = "AWS is cloud hosting. It belongs in 463 IT software and subscriptions, not 429 general expenses."

[match]
# Not just "amazon": that would also hit Amazon marketplace payouts.
description = "(?i)amazon web services|\\\\baws\\\\b"

[expect]
account = "463"
'''


def parse_rule(text: str, name: str = "<rule>", source: Path | None = None) -> Rule:
    data = tomllib.loads(text)
    for key in ("id", "reason", "match", "expect"):
        if key not in data:
            raise ValueError(f"{name}: missing {key!r}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", data["id"]):
        raise ValueError(f"{name}: id must be lowercase letters, digits and dashes")
    desc = data["match"].get("description")
    if not desc:
        raise ValueError(f"{name}: [match] needs a description regex")
    account = data["expect"].get("account")
    tax_rate = data["expect"].get("tax_rate")
    if account is None and tax_rate is None:
        raise ValueError(f"{name}: [expect] needs an account or a tax_rate")
    if account is not None and account not in ACCOUNTS:
        raise ValueError(f"{name}: unknown account {account!r}")
    if tax_rate is not None and not any(tax_rate in r for r in TAX_RATES.values()):
        raise ValueError(f"{name}: unknown tax rate {tax_rate!r}")
    return Rule(
        id=data["id"],
        reason=data["reason"],
        author=data.get("author", "unknown"),
        pattern=re.compile(desc),
        expect_account=account,
        expect_tax_rate=tax_rate,
        source=source,
    )


def load_rule(path: str | Path) -> Rule:
    p = Path(path)
    return parse_rule(p.read_text(encoding="utf-8"), p.name, p)


def load_rules(rules_dir: str | Path | None) -> list[Rule]:
    if not rules_dir or not Path(rules_dir).is_dir():
        return []
    return [load_rule(p) for p in sorted(Path(rules_dir).glob("*.toml"))]


def apply_rules(b: Books, rules) -> list:
    from .checks import Break

    out = []
    for r in rules:
        for l in b.ledger:
            if not r.pattern.search(l.description):
                continue
            wrong = []
            if r.expect_account and l.account != r.expect_account:
                wrong.append(f"account {l.account} {ACCOUNTS.get(l.account, '?')} should be "
                             f"{r.expect_account} {ACCOUNTS[r.expect_account]}")
            if r.expect_tax_rate and l.tax_rate != r.expect_tax_rate:
                wrong.append(f"tax rate {l.tax_rate} should be {r.expect_tax_rate}")
            if wrong:
                out.append(Break(
                    f"rule:{r.id}", "medium",
                    f"Journal {l.journal_id} ({l.description!r}, {l.gross}): {'; '.join(wrong)}. "
                    f"Rule from {r.author}: {r.reason}",
                    [l.journal_id], l.gross,
                    fix="Recode the journal as the rule says. If this case is a genuine exception, "
                        "flag it for the accountant instead of changing it.",
                ))
    return out


def install(correction: str | Path, rules_dir: str | Path) -> Rule:
    rule = load_rule(correction)
    dest = Path(rules_dir)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f"{rule.id}.toml"
    if Path(correction).resolve() != target.resolve():
        shutil.copyfile(correction, target)
    rule.source = target
    return rule
