"""Books for one company and one month, as a Xero-style export on disk.

A books directory holds four files:

    company.json   name, country (UK or DK), period, opening and closing statement balance
    bank.csv       the bank statement lines for the period
    ledger.csv     the journal lines the agent booked, each pointing at the bank line it clears
    payouts.csv    marketplace settlement reports (Shopify, Amazon, PayPal)

Files starting with an underscore (for example _manifest.json) are ignored.
The model is cash basis: every journal line clears exactly one bank line,
and `gross` carries the bank-side sign (money in positive, money out negative).
"""

from __future__ import annotations

import copy
import csv
import json
from dataclasses import dataclass, field, fields
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

CENT = Decimal("0.01")


def money(x) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


TAX_RATES: dict[str, dict[str, Decimal]] = {
    "UK": {"20": Decimal("0.20"), "5": Decimal("0.05"), "0": Decimal("0"), "exempt": Decimal("0"), "none": Decimal("0")},
    "DK": {"25": Decimal("0.25"), "0": Decimal("0"), "exempt": Decimal("0"), "none": Decimal("0")},
}
STANDARD_RATE = {"UK": "20", "DK": "25"}
CURRENCY = {"UK": "GBP", "DK": "DKK"}

ACCOUNTS = {
    "200": "Sales",
    "201": "Marketplace sales",
    "205": "Sales refunds",
    "310": "Cost of goods sold",
    "404": "Bank and merchant fees",
    "420": "Rent",
    "425": "Postage and delivery",
    "429": "General expenses",
    "445": "Utilities",
    "463": "IT software and subscriptions",
    "477": "Wages and salaries",
    "489": "Telephone and internet",
    "493": "Travel",
}


def vat_from_gross(gross: Decimal, rate: Decimal) -> Decimal:
    return (gross * rate / (1 + rate)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Company:
    name: str
    country: str
    period: str  # YYYY-MM
    opening_balance: Decimal
    closing_balance: Decimal

    @property
    def currency(self) -> str:
        return CURRENCY[self.country]


@dataclass
class BankLine:
    id: str
    date: str
    amount: Decimal
    description: str


@dataclass
class LedgerLine:
    journal_id: str
    date: str
    account: str
    description: str
    net: Decimal
    vat: Decimal
    gross: Decimal
    tax_rate: str
    bank_txn_id: str


@dataclass
class Payout:
    payout_id: str
    channel: str
    payout_date: str
    gross_sales: Decimal
    refunds: Decimal
    fees: Decimal
    net_payout: Decimal


_MONEY = {"amount", "net", "vat", "gross", "gross_sales", "refunds", "fees", "net_payout"}


def _read_csv(path: Path, cls):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [
            cls(**{k: (money(v) if k in _MONEY else v) for k, v in row.items()})
            for row in csv.DictReader(f)
        ]


def _write_csv(path: Path, cls, rows) -> None:
    names = [f.name for f in fields(cls)]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(names)
        for r in rows:
            w.writerow([str(getattr(r, n)) for n in names])


@dataclass
class Books:
    company: Company
    bank: list[BankLine] = field(default_factory=list)
    ledger: list[LedgerLine] = field(default_factory=list)
    payouts: list[Payout] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> "Books":
        p = Path(path)
        meta = json.loads((p / "company.json").read_text(encoding="utf-8"))
        company = Company(
            name=meta["name"],
            country=meta["country"],
            period=meta["period"],
            opening_balance=money(meta["opening_balance"]),
            closing_balance=money(meta["closing_balance"]),
        )
        if company.country not in TAX_RATES:
            raise ValueError(f"country must be one of {sorted(TAX_RATES)}, got {company.country!r}")
        return cls(
            company=company,
            bank=_read_csv(p / "bank.csv", BankLine),
            ledger=_read_csv(p / "ledger.csv", LedgerLine),
            payouts=_read_csv(p / "payouts.csv", Payout),
        )

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.mkdir(parents=True, exist_ok=True)
        c = self.company
        meta = {
            "name": c.name,
            "country": c.country,
            "currency": c.currency,
            "period": c.period,
            "opening_balance": str(c.opening_balance),
            "closing_balance": str(c.closing_balance),
        }
        (p / "company.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        _write_csv(p / "bank.csv", BankLine, sorted(self.bank, key=lambda b: (b.date, b.id)))
        _write_csv(p / "ledger.csv", LedgerLine, sorted(self.ledger, key=lambda l: (l.date, l.journal_id)))
        _write_csv(p / "payouts.csv", Payout, self.payouts)

    def copy(self) -> "Books":
        return copy.deepcopy(self)
