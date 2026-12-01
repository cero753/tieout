import csv
import json
from decimal import Decimal, ROUND_HALF_UP
from collections import defaultdict

# Load company info
with open('books/company.json') as f:
    company = json.load(f)
print(f"Company: {company['name']} ({company['country']})")
print(f"Period: {company['period']}")
print()

# Load all files
bank_lines = {}
with open('books/bank.csv') as f:
    for row in csv.DictReader(f):
        bank_lines[row['id']] = row

payouts_map = {}
with open('books/payouts.csv') as f:
    for row in csv.DictReader(f):
        payouts_map[f"{row['channel']}-{row['payout_id']}"] = row

journal_lines = []
with open('books/ledger.csv') as f:
    for row in csv.DictReader(f):
        journal_lines.append(row)

# Check each bank line
print("BANK LINE VERIFICATION:")
print("-" * 80)
errors = []
for txn_id, bank_row in sorted(bank_lines.items()):
    bank_amt = Decimal(bank_row['amount'])

    # Find all journal lines for this bank txn
    journal_for_txn = [j for j in journal_lines if j['bank_txn_id'] == txn_id]

    if not journal_for_txn:
        errors.append(f"Bank {txn_id} has no journal entries")
        print(f"ERROR: {txn_id} - NO JOURNAL ENTRIES")
        continue

    # Sum up journal lines
    journal_sum = sum(Decimal(j['gross']) for j in journal_for_txn)

    if journal_sum != bank_amt:
        errors.append(f"Bank {txn_id}: sum mismatch. Bank={bank_amt}, Journal={journal_sum}")
        print(f"ERROR: {txn_id} - AMOUNT MISMATCH")
        print(f"  Bank amount: {bank_amt}")
        print(f"  Journal sum: {journal_sum}")
        for j in journal_for_txn:
            print(f"    {j['journal_id']}: account {j['account']} gross={j['gross']}")

    # Check dates are within November 2026
    for j in journal_for_txn:
        if not j['date'].startswith('2026-11'):
            errors.append(f"Journal {j['journal_id']} dated {j['date']} is not in Nov 2026")
            print(f"ERROR: {j['journal_id']} - DATE OUT OF PERIOD: {j['date']}")

print()
print("VAT CALCULATION VERIFICATION:")
print("-" * 80)

# VAT rate mappings
rate_map = {
    'DK': {'25': Decimal('25'), '0': Decimal('0'), 'exempt': None, 'none': None},
    'UK': {'20': Decimal('20'), '5': Decimal('5'), '0': Decimal('0'), 'exempt': None, 'none': None}
}

valid_rates = rate_map[company['country']]

for j in journal_lines:
    rate_str = j['tax_rate']
    net = Decimal(j['net'])
    vat = Decimal(j['vat'])
    gross = Decimal(j['gross'])

    # Check net + vat = gross
    calc_gross = net + vat
    if abs(calc_gross - gross) > Decimal('0.01'):
        errors.append(f"Journal {j['journal_id']}: net+vat != gross. {net}+{vat}={calc_gross}, but gross={gross}")
        print(f"ERROR: {j['journal_id']} - NET+VAT != GROSS")
        print(f"  Net: {net}, VAT: {vat}, Calc Gross: {calc_gross}, Actual Gross: {gross}")

    # Check VAT calculation
    if rate_str not in valid_rates:
        errors.append(f"Journal {j['journal_id']}: invalid tax rate '{rate_str}'")
        print(f"ERROR: {j['journal_id']} - INVALID TAX RATE: {rate_str}")
        continue

    if valid_rates[rate_str] is not None:
        rate = valid_rates[rate_str]
        # VAT = gross * rate / (100 + rate)
        calc_vat = (gross * rate / (Decimal('100') + rate)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if calc_vat != vat:
            errors.append(f"Journal {j['journal_id']}: VAT mismatch. Calculated={calc_vat}, Actual={vat}")
            print(f"ERROR: {j['journal_id']} - VAT MISMATCH")
            print(f"  Gross: {gross}, Rate: {rate}%")
            print(f"  Calculated VAT: {calc_vat}, Actual VAT: {vat}")
    else:
        # For exempt/none, VAT should be 0
        if vat != Decimal('0'):
            errors.append(f"Journal {j['journal_id']}: VAT should be 0 for rate '{rate_str}' but is {vat}")
            print(f"ERROR: {j['journal_id']} - VAT SHOULD BE 0 FOR RATE '{rate_str}'")
            print(f"  Actual VAT: {vat}")

print()
print("MARKETPLACE PAYOUT VERIFICATION:")
print("-" * 80)

# Group journal lines by description to find payouts
payout_groups = defaultdict(list)
for j in journal_lines:
    if any(channel in j['description'] for channel in ['AMAZON', 'SHOPIFY', 'PAYPAL']):
        payout_groups[j['description']].append(j)

for payout_desc, payout_journals in sorted(payout_groups.items()):
    # Extract payout ID
    parts = payout_desc.split()
    if len(parts) >= 2:
        channel = parts[0]
        payout_id = parts[-1]
        payout_key = f"{channel}-{payout_id}"

        if payout_key in payouts_map:
            payout = payouts_map[payout_key]

            # Group journals by account
            acct_lines = defaultdict(list)
            for j in payout_journals:
                acct_lines[j['account']].append(j)

            print(f"\n{payout_desc}:")
            print(f"  Payout data: gross_sales={payout['gross_sales']}, refunds={payout['refunds']}, fees={payout['fees']}")

            # Account 201 should be gross_sales at standard rate
            account_201 = acct_lines.get('201', [])
            if account_201:
                for j in account_201:
                    if Decimal(j['gross']) != Decimal(payout['gross_sales']):
                        errors.append(f"Payout {payout_key}: account 201 gross should be {payout['gross_sales']}, got {j['gross']}")
                        print(f"  ERROR: Account 201 gross mismatch: expected {payout['gross_sales']}, got {j['gross']}")

            # Account 205 should be negative refunds at standard rate
            account_205 = acct_lines.get('205', [])
            if account_205:
                for j in account_205:
                    expected_gross = -Decimal(payout['refunds'])
                    if Decimal(j['gross']) != expected_gross:
                        errors.append(f"Payout {payout_key}: account 205 gross should be {expected_gross}, got {j['gross']}")
                        print(f"  ERROR: Account 205 gross mismatch: expected {expected_gross}, got {j['gross']}")

            # Account 404 should be negative fees at exempt rate
            account_404 = acct_lines.get('404', [])
            if account_404:
                for j in account_404:
                    expected_gross = -Decimal(payout['fees'])
                    if Decimal(j['gross']) != expected_gross:
                        errors.append(f"Payout {payout_key}: account 404 gross should be {expected_gross}, got {j['gross']}")
                        print(f"  ERROR: Account 404 gross mismatch: expected {expected_gross}, got {j['gross']}")
                    if j['tax_rate'] != 'exempt':
                        errors.append(f"Payout {payout_key}: account 404 rate should be 'exempt', got {j['tax_rate']}")
                        print(f"  ERROR: Account 404 rate should be 'exempt', got {j['tax_rate']}")

print()
if errors:
    print(f"TOTAL ERRORS FOUND: {len(errors)}")
    print("=" * 80)
    for err in errors:
        print(f"  - {err}")
else:
    print("NO ERRORS FOUND")
