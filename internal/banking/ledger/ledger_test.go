package ledger_test

import (
	"testing"

	"deus-oculus-bank/internal/banking/ledger"
)

func TestLedger_AppendAndVerify(t *testing.T) {
	l := ledger.NewLedger()

	entry := ledger.LedgerEntry{
		ID:            "entry-1",
		TransactionID: "tx-1",
		AccountID:     "acc-1",
		EntryType:     ledger.EntryTypeCredit,
		Amount:        10000,
		Currency:      "USD",
		BalanceBefore: 0,
		BalanceAfter:  10000,
	}

	l.Append(entry)

	if l.TotalEntries() != 1 {
		t.Errorf("expected 1 entry, got %d", l.TotalEntries())
	}

	if !l.VerifyIntegrity() {
		t.Error("ledger integrity check failed")
	}
}

func TestLedger_DoubleEntry(t *testing.T) {
	l := ledger.NewLedger()

	l.Append(ledger.LedgerEntry{
		ID:            "e1",
		TransactionID: "tx-1",
		AccountID:     "acc-1",
		EntryType:     ledger.EntryTypeDebit,
		Amount:        5000,
		Currency:      "USD",
		BalanceBefore: 10000,
		BalanceAfter:  5000,
	})

	l.Append(ledger.LedgerEntry{
		ID:            "e2",
		TransactionID: "tx-1",
		AccountID:     "acc-2",
		EntryType:     ledger.EntryTypeCredit,
		Amount:        5000,
		Currency:      "USD",
		BalanceBefore: 0,
		BalanceAfter:  5000,
	})

	if !l.VerifyDoubleEntry("tx-1") {
		t.Error("double entry verification failed")
	}
}

func TestLedger_AccountBalance(t *testing.T) {
	l := ledger.NewLedger()

	l.Append(ledger.LedgerEntry{
		ID:            "e1",
		TransactionID: "tx-1",
		AccountID:     "acc-1",
		EntryType:     ledger.EntryTypeCredit,
		Amount:        10000,
		Currency:      "USD",
		BalanceBefore: 0,
		BalanceAfter:  10000,
	})

	l.Append(ledger.LedgerEntry{
		ID:            "e2",
		TransactionID: "tx-2",
		AccountID:     "acc-1",
		EntryType:     ledger.EntryTypeDebit,
		Amount:        3000,
		Currency:      "USD",
		BalanceBefore: 10000,
		BalanceAfter:  7000,
	})

	balance := l.GetAccountBalance("acc-1")
	if balance != 7000 {
		t.Errorf("expected balance 7000, got %d", balance)
	}
}

func TestLedger_HashChain(t *testing.T) {
	l := ledger.NewLedger()

	e1 := l.Append(ledger.LedgerEntry{
		ID:            "e1",
		TransactionID: "tx-1",
		AccountID:     "acc-1",
		EntryType:     ledger.EntryTypeCredit,
		Amount:        10000,
		Currency:      "USD",
		BalanceBefore: 0,
		BalanceAfter:  10000,
	})

	e2 := l.Append(ledger.LedgerEntry{
		ID:            "e2",
		TransactionID: "tx-2",
		AccountID:     "acc-1",
		EntryType:     ledger.EntryTypeDebit,
		Amount:        3000,
		Currency:      "USD",
		BalanceBefore: 10000,
		BalanceAfter:  7000,
	})

	if e2.PreviousHash != e1.Hash {
		t.Error("hash chain broken: e2.previous_hash != e1.hash")
	}
}
