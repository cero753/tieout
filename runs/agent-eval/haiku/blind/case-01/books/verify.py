import csv

# Read files
with open('bank.csv') as f:
    bank_rows = list(csv.DictReader(f))

with open('ledger.csv') as f:
    ledger_rows = list(csv.DictReader(f))

# Check 1: All bank txns must be booked
print("Check 1: All bank transactions booked")
bank_ids = {row['id'] for row in bank_rows}
ledger_txn_ids = {row['bank_txn_id'] for row in ledger_rows}
missing = bank_ids - ledger_txn_ids
if missing:
    print(f"ERROR: Missing bookings for {missing}")
else:
    print("OK: All bank transactions have journal entries")

# Check 2: Journal lines must sum to bank amount
print("\nCheck 2: Journal sums match bank amounts")
for bank_row in bank_rows:
    bank_id = bank_row['id']
    bank_amt = float(bank_row['amount'])

    journal_lines = [r for r in ledger_rows if r['bank_txn_id'] == bank_id]
    if journal_lines:
        journal_sum = sum(float(r['gross']) for r in journal_lines)
        if abs(bank_amt - journal_sum) > 0.01:
            print(f"ERROR: {bank_id}: bank={bank_amt}, journal={journal_sum}")

# Check 3: No duplicate bank_txn_id
print("\nCheck 3: No duplicate bank transactions")
from collections import Counter
txn_counts = Counter(r['bank_txn_id'] for r in ledger_rows)
dups = {k: v for k, v in txn_counts.items() if v > 1}
if dups:
    print(f"ERROR: Duplicates found: {dups}")
else:
    print("OK: No duplicates")

# Check 4: All dates in November
print("\nCheck 4: All entries in November")
bad_dates = [r for r in ledger_rows if not r['date'].startswith('2026-11')]
if bad_dates:
    print(f"ERROR: Found {len(bad_dates)} entries outside November:")
    for r in bad_dates:
        print(f"  {r['journal_id']}: {r['date']}")
else:
    print("OK: All entries in November")

print("\nBooks verification complete!")
