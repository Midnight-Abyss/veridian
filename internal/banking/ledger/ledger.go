package ledger

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"time"
)

type EntryType string

const (
	EntryTypeDebit  EntryType = "debit"
	EntryTypeCredit EntryType = "credit"
)

type LedgerEntry struct {
	ID            string    `json:"id"`
	TransactionID string    `json:"transaction_id"`
	AccountID     string    `json:"account_id"`
	EntryType     EntryType `json:"entry_type"`
	Amount        int64     `json:"amount"`
	Currency      string    `json:"currency"`
	BalanceBefore int64     `json:"balance_before"`
	BalanceAfter  int64     `json:"balance_after"`
	Timestamp     time.Time `json:"timestamp"`
	Hash          string    `json:"hash"`
	PreviousHash  string    `json:"previous_hash"`
	Description   string    `json:"description"`
}

type Ledger struct {
	entries    []LedgerEntry
	genesisHash string
}

func NewLedger() *Ledger {
	return &Ledger{
		genesisHash: "0000000000000000000000000000000000000000000000000000000000000000",
	}
}

func (l *Ledger) HeadHash() string {
	if len(l.entries) == 0 {
		return l.genesisHash
	}
	return l.entries[len(l.entries)-1].Hash
}

func (l *Ledger) Append(entry LedgerEntry) LedgerEntry {
	entry.PreviousHash = l.HeadHash()
	entry.Hash = l.computeHash(entry)
	l.entries = append(l.entries, entry)
	return entry
}

func (l *Ledger) computeHash(entry LedgerEntry) string {
	payload := fmt.Sprintf("%s%s%s%d%s",
		entry.PreviousHash,
		entry.TransactionID,
		entry.AccountID,
		entry.Amount,
		entry.Timestamp.Format(time.RFC3339),
	)
	hash := sha256.Sum256([]byte(payload))
	return hex.EncodeToString(hash[:])
}

func (l *Ledger) VerifyIntegrity() bool {
	if len(l.entries) == 0 {
		return true
	}

	expectedPrevious := l.genesisHash
	for _, entry := range l.entries {
		if entry.PreviousHash != expectedPrevious {
			return false
		}
		expectedHash := l.computeHash(entry)
		if entry.Hash != expectedHash {
			return false
		}
		expectedPrevious = entry.Hash
	}
	return true
}

func (l *Ledger) GetAccountBalance(accountID string) int64 {
	var balance int64 = 0
	for _, entry := range l.entries {
		if entry.AccountID == accountID {
			if entry.EntryType == EntryTypeCredit {
				balance += entry.Amount
			} else {
				balance -= entry.Amount
			}
		}
	}
	return balance
}

func (l *Ledger) GetAccountEntries(accountID string) []LedgerEntry {
	var entries []LedgerEntry
	for _, e := range l.entries {
		if e.AccountID == accountID {
			entries = append(entries, e)
		}
	}
	return entries
}

func (l *Ledger) GetTransactionEntries(transactionID string) []LedgerEntry {
	var entries []LedgerEntry
	for _, e := range l.entries {
		if e.TransactionID == transactionID {
			entries = append(entries, e)
		}
	}
	return entries
}

func (l *Ledger) VerifyDoubleEntry(transactionID string) bool {
	entries := l.GetTransactionEntries(transactionID)
	if len(entries) == 0 {
		return true
	}

	var totalDebits, totalCredits int64
	for _, e := range entries {
		if e.EntryType == EntryTypeDebit {
			totalDebits += e.Amount
		} else {
			totalCredits += e.Amount
		}
	}
	return totalDebits == totalCredits
}

func (l *Ledger) TotalEntries() int {
	return len(l.entries)
}
