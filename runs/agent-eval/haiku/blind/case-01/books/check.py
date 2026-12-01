import pandas as pd

# Load all files
bank = pd.read_csv('bank.csv')
payouts = pd.read_csv('payouts.csv')
ledger = pd.read_csv('ledger.csv')
print("=" * 60)
print("BANK TRANSACTIONS")
print("=" * 60)
print(bank.to_string(index=False))

print("\n" + "=" * 60)
print("PAYOUTS")
print("=" * 60)
print(payouts.to_string(index=False))

print("\n" + "=" * 60)
print("LEDGER ISSUES")
print("=" * 60)

# Check for duplicate bank_txn_id entries
print("\n1. Checking for duplicate bank_txn_id:")
dups = ledger[ledger.duplicated(subset=['bank_txn_id'], keep=False)].sort_values('bank_txn_id')
if len(dups) > 0:
    print(dups[['journal_id', 'date', 'bank_txn_id', 'gross']])
else:
    print("None found")

# Check for journal entries outside November
print("\n2. Checking for entries outside Nov 2026:")
outside = ledger[~ledger['date'].str.contains('2026-11')]
if len(outside) > 0:
    print(outside[['journal_id', 'date', 'bank_txn_id', 'account', 'gross']])
else:
    print("None found")

# Check if all bank transactions are booked
print("\n3. Checking if all bank transactions are booked:")
booked = set(ledger['bank_txn_id'].unique())
all_bank = set(bank['id'].unique())
missing = all_bank - booked
print(f"Booked: {len(booked)}, Total bank txns: {len(all_bank)}")
if missing:
    print(f"Missing: {missing}")

# Check if journal lines sum to bank amounts
print("\n4. Verifying journal lines sum to bank amounts:")
for bank_id in sorted(bank['id'].unique()):
    bank_amt = bank[bank['id'] == bank_id]['amount'].values[0]
    journal_lines = ledger[ledger['bank_txn_id'] == bank_id]
    if len(journal_lines) > 0:
        journal_sum = journal_lines['gross'].sum()
        match = "OK" if abs(bank_amt - journal_sum) < 0.01 else "ERROR"
        if abs(bank_amt - journal_sum) >= 0.01:
            print(f"{match} {bank_id}: bank={bank_amt}, journal_sum={journal_sum}, diff={bank_amt - journal_sum}")
