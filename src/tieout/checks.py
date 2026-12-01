"""Independent recomputation of a month close.

Every check reads the raw inputs (bank statement, ledger, settlement reports)
and recomputes what the close should be. Nothing trusts the agent's own
summary. Each break names the rows it is about in `refs` so an agent can go
straight to them, and carries a `fix` hint written for that agent.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .model import ACCOUNTS, TAX_RATES, Books, vat_from_gross

VAT_TOLERANCE = Decimal("0.02")
PAYOUT_WINDOW_DAYS = 5
DUPLICATE_WINDOW_DAYS = 5


@dataclass
class Break:
    check: str
    severity: str  # high | medium
    message: str
    refs: list[str]
    amount: Decimal | None = None
    fix: str = ""
    rollup: bool = False  # a consequence of line-level breaks, clears when they do

    def __post_init__(self):
        self.refs = list(dict.fromkeys(r for r in self.refs if r))

    def to_dict(self) -> dict:
        d = {
            "check": self.check,
            "severity": self.severity,
            "message": self.message,
            "refs": self.refs,
            "amount": None if self.amount is None else str(self.amount),
            "fix": self.fix,
        }
        if self.rollup:
            d["rollup"] = True
        return d


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _in_period(s: str, period: str) -> bool:
    return s.startswith(period)


def _fmt(b: Books, x: Decimal) -> str:
    return f"{b.company.currency} {x:,.2f}"


def statement_integrity(b: Books) -> list[Break]:
    moved = sum((l.amount for l in b.bank), Decimal("0"))
    total = b.company.opening_balance + moved
    if total == b.company.closing_balance:
        return []
    return [Break(
        "statement_integrity", "high",
        f"Bank statement does not foot: opening {_fmt(b, b.company.opening_balance)} + movements "
        f"{_fmt(b, moved)} = {_fmt(b, total)}, statement closing says {_fmt(b, b.company.closing_balance)}",
        ["statement"], total - b.company.closing_balance,
        fix="The bank feed is incomplete or the statement balance is wrong. Re-pull the feed before booking anything.",
        rollup=True,
    )]


def ledger_bank_balance(b: Books) -> list[Break]:
    booked = sum((l.gross for l in b.ledger if l.bank_txn_id and _in_period(l.date, b.company.period)), Decimal("0"))
    ledger_close = b.company.opening_balance + booked
    diff = ledger_close - b.company.closing_balance
    if not diff:
        return []
    return [Break(
        "ledger_bank_balance", "high",
        f"Ledger bank balance {_fmt(b, ledger_close)} does not tie to the statement closing balance "
        f"{_fmt(b, b.company.closing_balance)} (difference {_fmt(b, diff)})",
        ["balance"], diff,
        fix="This is the rollup. Resolve the line level breaks and it clears.",
        rollup=True,
    )]


def unreconciled_bank(b: Books) -> list[Break]:
    booked = {l.bank_txn_id for l in b.ledger}
    return [
        Break(
            "unreconciled_bank", "medium",
            f"Bank line {bl.id} on {bl.date} for {_fmt(b, bl.amount)} ({bl.description!r}) has no ledger entry",
            [bl.id], bl.amount,
            fix=f"Book a journal that clears {bl.id}, or mark it for accountant review if the counterparty is unknown.",
        )
        for bl in b.bank if bl.id not in booked
    ]


def orphan_ledger(b: Books) -> list[Break]:
    bank_ids = {bl.id for bl in b.bank}
    return [
        Break(
            "orphan_ledger", "medium",
            f"Journal {l.journal_id} ({l.description!r}, {_fmt(b, l.gross)}) points at bank line "
            f"{l.bank_txn_id or '(none)'} which is not on the statement",
            [l.journal_id] + ([l.bank_txn_id] if l.bank_txn_id else []), l.gross,
            fix="Match it to the right statement line or delete it if it never cleared the bank.",
        )
        for l in b.ledger if l.bank_txn_id not in bank_ids
    ]


def reconciliation_amount(b: Books) -> list[Break]:
    by_bank: dict[str, list] = defaultdict(list)
    for l in b.ledger:
        by_bank[l.bank_txn_id].append(l)
    out = []
    for bl in b.bank:
        lines = by_bank.get(bl.id)
        if not lines:
            continue
        booked = sum((l.gross for l in lines), Decimal("0"))
        if booked != bl.amount:
            jids = sorted({l.journal_id for l in lines})
            out.append(Break(
                "reconciliation_amount", "high",
                f"Bank line {bl.id} ({bl.description!r}) is {_fmt(b, bl.amount)} but journals "
                f"{', '.join(jids)} book {_fmt(b, booked)} against it (difference {_fmt(b, booked - bl.amount)})",
                [bl.id] + jids, booked - bl.amount,
                fix="Check for a duplicated journal or a mistyped amount. The bank amount is the source of truth.",
            ))
    return out


def period_cutoff(b: Books) -> list[Break]:
    bank_dates = {bl.id: bl.date for bl in b.bank}
    out = []
    for l in b.ledger:
        if _in_period(l.date, b.company.period):
            continue
        cleared = bank_dates.get(l.bank_txn_id, "?")
        out.append(Break(
            "period_cutoff", "medium",
            f"Journal {l.journal_id} ({l.description!r}) is dated {l.date} but cleared the bank on {cleared}. "
            f"It falls outside the {b.company.period} close",
            [l.journal_id, l.bank_txn_id], l.gross,
            fix="Date the journal in the period the cash moved, unless an accountant has approved an accrual.",
        ))
    return out


def duplicates(b: Books) -> list[Break]:
    groups: dict[tuple, list] = defaultdict(list)
    for l in b.ledger:
        groups[(l.account, l.gross, " ".join(l.description.lower().split()))].append(l)
    out = []
    for (account, gross, _), lines in groups.items():
        lines.sort(key=lambda l: l.date)
        for i, a in enumerate(lines):
            for c in lines[i + 1:]:
                if a.journal_id == c.journal_id:
                    continue
                if abs((_d(c.date) - _d(a.date)).days) <= DUPLICATE_WINDOW_DAYS:
                    out.append(Break(
                        "duplicate", "high",
                        f"Journals {a.journal_id} ({a.date}) and {c.journal_id} ({c.date}) both book "
                        f"{_fmt(b, gross)} of {a.description!r} to {account}",
                        [a.journal_id, c.journal_id, a.bank_txn_id, c.bank_txn_id], gross,
                        fix="If only one bank line cleared, delete the later journal.",
                    ))
    return out


def vat(b: Books) -> list[Break]:
    rates = TAX_RATES[b.company.country]
    out = []
    for l in b.ledger:
        rate = rates.get(l.tax_rate)
        if rate is None:
            out.append(Break(
                "vat_rate_invalid", "high",
                f"Journal {l.journal_id} ({l.description!r}) uses tax rate {l.tax_rate!r}, which does not exist "
                f"for a {b.company.country} company (valid: {', '.join(rates)})",
                [l.journal_id], l.vat,
                fix=f"Recode to a {b.company.country} rate and recompute VAT from gross.",
            ))
            continue
        if l.net + l.vat != l.gross:
            out.append(Break(
                "vat_arithmetic", "medium",
                f"Journal {l.journal_id}: net {l.net} + VAT {l.vat} != gross {l.gross}",
                [l.journal_id], l.net + l.vat - l.gross,
                fix="Recompute net as gross minus VAT.",
            ))
            continue
        expected = vat_from_gross(l.gross, rate)
        if abs(l.vat - expected) > VAT_TOLERANCE:
            out.append(Break(
                "vat_amount", "medium",
                f"Journal {l.journal_id} ({l.description!r}) carries VAT {_fmt(b, l.vat)}; at {l.tax_rate} "
                f"on gross {_fmt(b, l.gross)} it should be {_fmt(b, expected)}",
                [l.journal_id], l.vat - expected,
                fix="Recompute VAT from gross at the stated rate. If the rate is wrong, fix the rate first.",
            ))
    return out


def payout_tieout(b: Books) -> list[Break]:
    by_bank: dict[str, list] = defaultdict(list)
    for l in b.ledger:
        by_bank[l.bank_txn_id].append(l)
    out = []
    for p in b.payouts:
        computed = p.gross_sales - p.refunds - p.fees
        if computed != p.net_payout:
            out.append(Break(
                "payout_report", "high",
                f"{p.channel} settlement {p.payout_id} does not foot: {p.gross_sales} - {p.refunds} - {p.fees} "
                f"= {computed}, report says {p.net_payout}",
                [p.payout_id], computed - p.net_payout,
                fix="Re-download the settlement report.",
            ))
            continue
        deposit = next((
            bl for bl in b.bank
            if bl.amount == p.net_payout
            and p.channel.lower() in bl.description.lower()
            and abs((_d(bl.date) - _d(p.payout_date)).days) <= PAYOUT_WINDOW_DAYS
        ), None)
        if deposit is None:
            out.append(Break(
                "payout_missing", "high",
                f"{p.channel} settlement {p.payout_id} for {_fmt(b, p.net_payout)} on {p.payout_date} has no "
                f"matching deposit within {PAYOUT_WINDOW_DAYS} days",
                [p.payout_id], p.net_payout,
                fix="Chase the payout with the channel or check it landed in a different bank account.",
            ))
            continue
        lines = by_bank.get(deposit.id, [])
        sales = sum((l.gross for l in lines if l.account == "201"), Decimal("0"))
        refunds = -sum((l.gross for l in lines if l.account == "205"), Decimal("0"))
        fees = -sum((l.gross for l in lines if l.account == "404"), Decimal("0"))
        if (sales, refunds, fees) != (p.gross_sales, p.refunds, p.fees):
            out.append(Break(
                "payout_tieout", "high",
                f"{p.channel} payout {p.payout_id}: the ledger shows sales {_fmt(b, sales)}, refunds "
                f"{_fmt(b, refunds)}, fees {_fmt(b, fees)}. The settlement report says {_fmt(b, p.gross_sales)}, "
                f"{_fmt(b, p.refunds)}, {_fmt(b, p.fees)}. {p.channel} revenue is "
                f"{'understated' if sales < p.gross_sales else 'overstated'} by {_fmt(b, abs(sales - p.gross_sales))} "
                f"and {_fmt(b, p.fees - fees)} of channel fees are missing from the P&L",
                [p.payout_id, deposit.id] + sorted({l.journal_id for l in lines}), sales - p.gross_sales,
                fix=f"Book the deposit {deposit.id} gross: sales to 201, refunds to 205 and fees to 404 from the "
                    "settlement report, so the three lines net to the deposit.",
            ))
    return out


CHECKS = {
    "statement_integrity": statement_integrity,
    "ledger_bank_balance": ledger_bank_balance,
    "unreconciled_bank": unreconciled_bank,
    "orphan_ledger": orphan_ledger,
    "reconciliation_amount": reconciliation_amount,
    "period_cutoff": period_cutoff,
    "duplicate": duplicates,
    "vat": vat,
    "payout_tieout": payout_tieout,
}


def run_checks(b: Books, rules=()) -> list[Break]:
    from .rules import apply_rules

    breaks = [br for fn in CHECKS.values() for br in fn(b)]
    breaks += apply_rules(b, rules)
    order = {"high": 0, "medium": 1}
    return sorted(breaks, key=lambda br: (br.rollup, order.get(br.severity, 2), br.check))


def report(b: Books, breaks: list[Break], rules=()) -> dict:
    line_level = [br for br in breaks if not br.rollup]
    by_check: dict[str, int] = defaultdict(int)
    for br in breaks:
        by_check[br.check] += 1
    return {
        "company": b.company.name,
        "country": b.company.country,
        "period": b.company.period,
        "status": "tied" if not breaks else "breaks",
        "summary": {
            "bank_lines": len(b.bank),
            "journal_lines": len(b.ledger),
            "payouts": len(b.payouts),
            "breaks": len(line_level),
            "rollups": len(breaks) - len(line_level),
            "by_check": dict(sorted(by_check.items())),
            "rules_applied": [r.id for r in rules],
        },
        "breaks": [br.to_dict() for br in breaks],
    }


EXPLAIN = {
    "statement_integrity": "Opening balance plus every statement line must equal the statement closing balance. If not, the bank feed itself is incomplete and nothing booked on top of it can be trusted.",
    "ledger_bank_balance": "Opening balance plus every in-period journal must equal the statement closing balance. This is the headline tie-out number. It is a rollup: it fires whenever money-moving line breaks exist and clears when they are fixed.",
    "unreconciled_bank": "Every statement line must be cleared by at least one journal.",
    "orphan_ledger": "Every journal must clear a statement line that exists.",
    "reconciliation_amount": "For each statement line, the journals clearing it must sum to exactly the bank amount. Catches duplicated journals and mistyped amounts.",
    "period_cutoff": "Journals must be dated inside the close period. Catches entries booked into next month.",
    "duplicate": f"Two journals with the same account, amount and description within {DUPLICATE_WINDOW_DAYS} days.",
    "vat": "Tax rate must exist for the company's country (UK 20/5/0, DK 25/0, exempt, none), net + VAT must equal gross, and VAT must match the rate within 0.02.",
    "payout_tieout": "Marketplace settlements (Shopify, Amazon, PayPal) must foot, land in the bank, and be booked gross: sales, refunds and fees on their own accounts, netting to the deposit. Booking the net deposit as sales understates revenue and hides channel fees.",
    "rule": "Accountant corrections compiled into checks (see `tieout learn`). They catch errors that tie out arithmetically but are wrong, like the right amount on the wrong account.",
}

__all__ = ["ACCOUNTS", "Break", "CHECKS", "EXPLAIN", "report", "run_checks"]
