"""Synthetic client books and the errors an agent makes when closing them.

`generate` builds a clean November for a UK or Danish SMB: customer receipts,
marketplace payouts with their settlement reports, supplier bills, payroll and
bank charges, each journal clearing its bank line. Clean books must produce
zero breaks; the benchmark relies on that as its false positive control.

`inject` seeds one realistic closing error and returns a manifest entry naming
the rows it touched, so the benchmark can score whether a check found it.
"""

from __future__ import annotations

import random
from decimal import Decimal

from .model import (STANDARD_RATE, TAX_RATES, BankLine, Books, Company,
                    LedgerLine, Payout, money, vat_from_gross)

PERIOD = "2026-11"

UK_NAMES = ["Hartley Florals", "Northbank Coffee", "Pemberton Digital", "Ashdown Ceramics", "Fenwick Bikes",
            "Calder Studio", "Marlow Botanicals", "Kestrel Analytics", "Thornbury Tea", "Wexley Prints",
            "Elm Row Bakery", "Saltash Surf", "Brindle Pet Supply", "Quayside Candles", "Larkhill Labs",
            "Mossgate Interiors", "Tidewell Skincare", "Corrie Knitwear", "Bramble Toys", "Ironbridge Audio",
            "Holloway Books", "Penrose Optics", "Wildmoor Gin", "Stanmore Cycles", "Kingsland Records"]
DK_NAMES = ["Nordlys Blomster", "Havn Kaffe", "Skov Design", "Fjord Keramik", "Lys Studio",
            "Bølge Tekstil", "Krone Analytics", "Mørk Chokolade", "Vind Cykler", "Sund Hudpleje",
            "Strand Møbler", "Ravn Software", "Eng Te", "Sø Smykker", "Klit Surf",
            "Hav Fisk", "Lærke Legetøj", "Bro Lyd", "Gran Interiør", "Mølle Bageri",
            "Tårn Optik", "Bakke Gin", "Kyst Cykler", "Lind Bøger", "Vest Plader"]
CUSTOMERS = ["Brightwell Events", "Oakfield Hotels", "Linden Partners", "Rivermead School", "Corbel Architects",
             "Halcyon Media", "Saltmarsh Foods", "Greyfriars Ltd", "Juniper Health", "Meridian Labs"]
SUPPLIERS = ["Covent Garden Wholesale", "Dutch Flower Group", "Packhelp", "Smurfit Westrock", "Bunzl"]

CHANNEL_FEES = {"Shopify": Decimal("0.022"), "Amazon": Decimal("0.15"), "PayPal": Decimal("0.029")}

# (description UK, description DK, account, tax kind, low, high, occurrences)
EXPENSES = [
    ("Office rent", "Husleje kontor", "420", "exempt", 900, 2500, (1, 1)),
    ("Amazon Web Services EMEA", "Amazon Web Services EMEA", "463", "none", 40, 600, (1, 1)),
    ("Google Workspace", "Google Workspace", "463", "none", 10, 120, (1, 1)),
    ("Octopus Energy", "Ørsted", "445", "std", 80, 400, (1, 1)),
    ("Vodafone Business", "TDC Erhverv", "489", "std", 30, 150, (1, 1)),
    ("Royal Mail", "PostNord", "425", "exempt", 20, 300, (1, 3)),
    ("Trainline", "DSB", "493", "zero", 20, 200, (0, 2)),
    ("Payroll", "Løn", "477", "none", 3000, 15000, (1, 1)),
    ("Bank charges", "Gebyrer", "404", "none", 5, 40, (1, 1)),
]


def _day(d: int) -> str:
    return f"{PERIOD}-{d:02d}"


def generate(seed: int, country: str | None = None, quirks: tuple[str, ...] = (), name: str | None = None) -> Books:
    rng = random.Random(seed)
    country = country or rng.choice(["UK", "DK"])
    mult = 1 if country == "UK" else 7  # rough GBP to DKK scale
    std = STANDARD_RATE[country]
    kind_to_code = {"std": std, "zero": "0", "exempt": "exempt", "none": "none"}
    names = UK_NAMES if country == "UK" else DK_NAMES
    company = Company(
        name=f"{name or names[seed % len(names)]} {'Ltd' if country == 'UK' else 'ApS'}",
        country=country,
        period=PERIOD,
        opening_balance=money(rng.uniform(5000, 80000) * mult),
        closing_balance=money(0),
    )
    b = Books(company=company)
    n = 0

    def amt(lo, hi) -> Decimal:
        return money(rng.uniform(lo, hi) * mult)

    def post(day: int, desc: str, lines: list[tuple[str, Decimal, str]]) -> str:
        nonlocal n
        n += 1
        bid, jid = f"B{n:04d}", f"J{n:04d}"
        total = sum((g for _, g, _ in lines), Decimal("0"))
        b.bank.append(BankLine(bid, _day(day), total, desc))
        for account, gross, code in lines:
            v = vat_from_gross(gross, TAX_RATES[country][code])
            b.ledger.append(LedgerLine(jid, _day(day), account, desc, gross - v, v, gross, code, bid))
        return bid

    for _ in range(rng.randint(3, 7)):
        cust = rng.choice(CUSTOMERS)
        post(rng.randint(1, 30), f"Payment from {cust}", [("200", amt(250, 4800), std)])

    for ch in rng.sample(sorted(CHANNEL_FEES), k=rng.randint(1, 3)):
        for k in range(rng.randint(2, 4)):
            gross_sales = amt(800, 6000)
            refunds = money(gross_sales * Decimal(str(round(rng.uniform(0, 0.06), 4))))
            fees = money(gross_sales * CHANNEL_FEES[ch])
            net = gross_sales - refunds - fees
            pday = rng.randint(1, 27)
            pid = f"{ch[:2].upper()}-{seed}-{k + 1}"
            b.payouts.append(Payout(pid, ch, _day(pday), gross_sales, refunds, fees, net))
            lines = [("201", gross_sales, std), ("404", -fees, "exempt")]
            if refunds:
                lines.insert(1, ("205", -refunds, std))
            post(pday + rng.randint(0, 2), f"{ch.upper()} PAYOUT {pid}", lines)

    for uk_desc, dk_desc, account, kind, lo, hi, (cmin, cmax) in EXPENSES:
        desc = uk_desc if country == "UK" else dk_desc
        if "aws_to_general" in quirks and desc.startswith("Amazon Web Services"):
            account = "429"
        for _ in range(rng.randint(cmin, cmax)):
            post(rng.randint(1, 30), desc, [(account, -amt(lo, hi), kind_to_code[kind])])

    for _ in range(rng.randint(2, 4)):
        post(rng.randint(1, 30), f"Stock purchase {rng.choice(SUPPLIERS)}", [("310", -amt(200, 3000), std)])

    company.closing_balance = company.opening_balance + sum((bl.amount for bl in b.bank), Decimal("0"))
    return b


# ---------------------------------------------------------------- injectors

def _journals(b: Books) -> dict[str, list[LedgerLine]]:
    out: dict[str, list[LedgerLine]] = {}
    for l in b.ledger:
        out.setdefault(l.journal_id, []).append(l)
    return out


def _single_line(b: Books, pred=lambda l: True) -> list[LedgerLine]:
    return [ls[0] for ls in _journals(b).values() if len(ls) == 1 and pred(ls[0])]


def _missing_booking(b, rng):
    cands = [bl for bl in b.bank if "PAYOUT" not in bl.description]
    bl = rng.choice(cands)
    b.ledger = [l for l in b.ledger if l.bank_txn_id != bl.id]
    return [bl.id]


def _double_booking(b, rng):
    l = rng.choice(_single_line(b, lambda l: l.gross < 0))
    day = min(int(l.date[-2:]) + 1, 30)
    dup = LedgerLine(l.journal_id + "D", _day(day), l.account, l.description, l.net, l.vat, l.gross, l.tax_rate, l.bank_txn_id)
    b.ledger.append(dup)
    return [dup.journal_id, l.bank_txn_id]


def _wrong_period(b, rng):
    l = rng.choice(_single_line(b))
    l.date = f"2026-12-0{rng.randint(1, 5)}"
    return [l.journal_id, l.bank_txn_id]


def _amount_typo(b, rng):
    l = rng.choice(_single_line(b, lambda l: abs(l.gross) >= 100))
    digits = list(f"{abs(l.gross):.2f}".replace(".", ""))
    pairs = [i for i in range(len(digits) - 1) if digits[i] != digits[i + 1]]
    i = rng.choice(pairs)
    digits[i], digits[i + 1] = digits[i + 1], digits[i]
    new = money(Decimal("".join(digits)) / 100)
    l.gross = new if l.gross > 0 else -new
    rate = TAX_RATES[b.company.country].get(l.tax_rate, Decimal("0"))
    l.vat = vat_from_gross(l.gross, rate)
    l.net = l.gross - l.vat
    return [l.journal_id, l.bank_txn_id]


def _taxable(b):
    rates = TAX_RATES[b.company.country]
    return [l for l in b.ledger if rates.get(l.tax_rate, 0) > 0 and abs(l.gross) >= 50]


def _vat_miscalc(b, rng):
    l = rng.choice(_taxable(b))
    delta = money(rng.uniform(1, 25))
    l.vat += delta if l.gross > 0 else -delta
    l.net = l.gross - l.vat
    return [l.journal_id]


def _foreign_vat_rate(b, rng):
    l = rng.choice(_taxable(b))
    code = "25" if b.company.country == "UK" else "20"
    l.tax_rate = code
    l.vat = vat_from_gross(l.gross, Decimal(code) / 100)
    l.net = l.gross - l.vat
    return [l.journal_id]


def _payout_booked_net(b, rng):
    p = rng.choice(b.payouts)
    bl = next(bl for bl in b.bank if bl.description.endswith(p.payout_id))
    old = [l for l in b.ledger if l.bank_txn_id == bl.id]
    b.ledger = [l for l in b.ledger if l.bank_txn_id != bl.id]
    code = STANDARD_RATE[b.company.country]
    v = vat_from_gross(bl.amount, TAX_RATES[b.company.country][code])
    b.ledger.append(LedgerLine(old[0].journal_id, bl.date, "201", bl.description, bl.amount - v, v, bl.amount, code, bl.id))
    return [p.payout_id, bl.id]


def _reduced_rate(b, rng):
    std = STANDARD_RATE[b.company.country]
    l = rng.choice([l for l in b.ledger if l.account in ("445", "489") and l.tax_rate == std])
    l.tax_rate = "5" if b.company.country == "UK" else "0"
    l.vat = vat_from_gross(l.gross, TAX_RATES[b.company.country][l.tax_rate])
    l.net = l.gross - l.vat
    return [l.journal_id]


def _miscategorised(b, rng):
    l = rng.choice([l for l in b.ledger if l.description.startswith("Amazon Web Services")])
    l.account = "429"
    return [l.journal_id]


INJECTORS = {
    "missing_booking": _missing_booking,
    "double_booking": _double_booking,
    "wrong_period": _wrong_period,
    "amount_typo": _amount_typo,
    "vat_miscalc": _vat_miscalc,
    "foreign_vat_rate": _foreign_vat_rate,
    "payout_booked_net": _payout_booked_net,
    "miscategorised": _miscategorised,
    "reduced_rate": _reduced_rate,
}

DESCRIPTIONS = {
    "missing_booking": "a bank line the agent never booked",
    "double_booking": "the same bill booked twice against one bank line",
    "wrong_period": "a November payment dated into December",
    "amount_typo": "two digits transposed in a journal amount",
    "vat_miscalc": "VAT that does not match the rate",
    "foreign_vat_rate": "a UK rate on a Danish company or the reverse",
    "payout_booked_net": "a marketplace payout booked as net sales, fees and refunds dropped",
    "miscategorised": "AWS booked to general expenses: ties out, still wrong",
    "reduced_rate": "a standard rated phone or energy bill coded at a reduced rate: ties out, no rule yet",
}


def inject(b: Books, kind: str, rng: random.Random) -> dict | None:
    """Seed one error. Returns None when these books have nothing to target
    (no AWS line, no payouts, or an earlier injection removed the candidates)."""
    try:
        refs = INJECTORS[kind](b, rng)
    except (IndexError, StopIteration):  # rng.choice / next() on an empty candidate list
        return None
    return {"kind": kind, "refs": refs, "what": DESCRIPTIONS[kind]}
