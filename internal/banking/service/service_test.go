package service_test

import (
	"errors"
	"testing"

	"deus-oculus-bank/internal/banking/domain"
	"deus-oculus-bank/internal/banking/ledger"
	"deus-oculus-bank/internal/banking/service"
)

func TestAccountService_CreateAndGet(t *testing.T) {
	svc := service.NewAccountService()

	acc, err := svc.CreateAccount("cust-1", domain.AccountTypeChecking, "USD", 0)
	if err != nil {
		t.Fatalf("failed to create account: %v", err)
	}

	if acc.CustomerID != "cust-1" {
		t.Errorf("expected customer_id cust-1, got %s", acc.CustomerID)
	}
	if acc.Type != domain.AccountTypeChecking {
		t.Errorf("expected type checking, got %s", acc.Type)
	}
	if acc.Status != domain.AccountStatusActive {
		t.Errorf("expected status active, got %s", acc.Status)
	}

	retrieved, err := svc.GetAccount(acc.ID)
	if err != nil {
		t.Fatalf("failed to get account: %v", err)
	}
	if retrieved.ID != acc.ID {
		t.Errorf("expected ID %s, got %s", acc.ID, retrieved.ID)
	}
}

func TestAccountService_DebitCredit(t *testing.T) {
	svc := service.NewAccountService()

	acc, _ := svc.CreateAccount("cust-1", domain.AccountTypeChecking, "USD", 0)

	if err := svc.Credit(acc.ID, 10000); err != nil {
		t.Fatalf("failed to credit: %v", err)
	}

	if acc.Balance != 10000 {
		t.Errorf("expected balance 10000, got %d", acc.Balance)
	}

	if err := svc.Debit(acc.ID, 3000); err != nil {
		t.Fatalf("failed to debit: %v", err)
	}

	if acc.Balance != 7000 {
		t.Errorf("expected balance 7000, got %d", acc.Balance)
	}
}

func TestAccountService_DailyWithdrawalLimit(t *testing.T) {
	svc := service.NewAccountService()
	acc, err := svc.CreateAccount("cust-1", domain.AccountTypeChecking, "USD", 0)
	if err != nil {
		t.Fatalf("failed to create account: %v", err)
	}
	acc.DailyWithdrawalLimit = 1000
	acc.DailyWithdrawn = 600
	if err := svc.Credit(acc.ID, 5000); err != nil {
		t.Fatalf("failed to fund account: %v", err)
	}

	err = svc.Debit(acc.ID, 401)
	if !errors.Is(err, domain.ErrDailyWithdrawalLimitExceeded) {
		t.Fatalf("expected daily withdrawal limit error, got %v", err)
	}
	if acc.Balance != 5000 || acc.DailyWithdrawn != 600 {
		t.Fatalf("rejected debit mutated account: balance=%d daily_withdrawn=%d", acc.Balance, acc.DailyWithdrawn)
	}

	if err := svc.Debit(acc.ID, 400); err != nil {
		t.Fatalf("exact remaining daily limit should be allowed: %v", err)
	}
	if acc.Balance != 4600 || acc.DailyWithdrawn != 1000 {
		t.Fatalf("unexpected account state after permitted debit: balance=%d daily_withdrawn=%d", acc.Balance, acc.DailyWithdrawn)
	}
}

func TestAccountService_InsufficientFunds(t *testing.T) {
	svc := service.NewAccountService()

	acc, _ := svc.CreateAccount("cust-1", domain.AccountTypeChecking, "USD", 0)

	if err := svc.Debit(acc.ID, 1000); err == nil {
		t.Error("expected insufficient funds error, got nil")
	}
}

func TestAccountService_FreezeUnfreeze(t *testing.T) {
	svc := service.NewAccountService()

	acc, _ := svc.CreateAccount("cust-1", domain.AccountTypeChecking, "USD", 0)

	svc.FreezeAccount(acc.ID)
	if acc.Status != domain.AccountStatusFrozen {
		t.Errorf("expected status frozen, got %s", acc.Status)
	}

	if err := svc.Credit(acc.ID, 1000); err == nil {
		t.Error("expected frozen account error, got nil")
	}

	svc.UnfreezeAccount(acc.ID)
	if acc.Status != domain.AccountStatusActive {
		t.Errorf("expected status active, got %s", acc.Status)
	}
}

func TestTransactionService_Deposit(t *testing.T) {
	accSvc := service.NewAccountService()
	ldgr := ledger.NewLedger()
	txSvc := service.NewTransactionService(accSvc, ldgr)

	acc, _ := accSvc.CreateAccount("cust-1", domain.AccountTypeChecking, "USD", 0)

	tx, err := txSvc.CreateTransaction(
		domain.TransactionTypeDeposit,
		10000,
		"deposit-1",
		"",
		acc.ID,
		"USD",
		"Test deposit",
	)
	if err != nil {
		t.Fatalf("failed to create transaction: %v", err)
	}

	tx, err = txSvc.ProcessTransaction(tx)
	if err != nil {
		t.Fatalf("failed to process transaction: %v", err)
	}

	if tx.Status != domain.TransactionStatusCompleted {
		t.Errorf("expected status completed, got %s", tx.Status)
	}

	if acc.Balance != 10000 {
		t.Errorf("expected balance 10000, got %d", acc.Balance)
	}
}

func TestTransactionService_Transfer(t *testing.T) {
	accSvc := service.NewAccountService()
	ldgr := ledger.NewLedger()
	txSvc := service.NewTransactionService(accSvc, ldgr)

	src, _ := accSvc.CreateAccount("cust-1", domain.AccountTypeChecking, "USD", 0)
	dst, _ := accSvc.CreateAccount("cust-1", domain.AccountTypeSavings, "USD", 0)

	accSvc.Credit(src.ID, 10000)

	tx, err := txSvc.CreateTransaction(
		domain.TransactionTypeInternalTransfer,
		5000,
		"transfer-1",
		src.ID,
		dst.ID,
		"USD",
		"Test transfer",
	)
	if err != nil {
		t.Fatalf("failed to create transaction: %v", err)
	}

	tx, err = txSvc.ProcessTransaction(tx)
	if err != nil {
		t.Fatalf("failed to process transaction: %v", err)
	}

	if tx.Status != domain.TransactionStatusCompleted {
		t.Errorf("expected status completed, got %s", tx.Status)
	}

	if src.Balance != 5000 {
		t.Errorf("expected source balance 5000, got %d", src.Balance)
	}
	if dst.Balance != 5000 {
		t.Errorf("expected dest balance 5000, got %d", dst.Balance)
	}
}

func TestTransactionService_Idempotency(t *testing.T) {
	accSvc := service.NewAccountService()
	ldgr := ledger.NewLedger()
	txSvc := service.NewTransactionService(accSvc, ldgr)

	acc, _ := accSvc.CreateAccount("cust-1", domain.AccountTypeChecking, "USD", 0)

	tx1, _ := txSvc.CreateTransaction(
		domain.TransactionTypeDeposit,
		1000,
		"idem-1",
		"",
		acc.ID,
		"USD",
		"Test",
	)
	txSvc.ProcessTransaction(tx1)

	tx2, _ := txSvc.CreateTransaction(
		domain.TransactionTypeDeposit,
		1000,
		"idem-1",
		"",
		acc.ID,
		"USD",
		"Test",
	)

	if tx2.ID != tx1.ID {
		t.Errorf("expected same transaction ID for same idempotency key")
	}
}

func TestLedger_DoubleEntry(t *testing.T) {
	ldgr := ledger.NewLedger()

	ldgr.Append(ledger.LedgerEntry{
		ID:            "e1",
		TransactionID: "tx-1",
		AccountID:     "acc-1",
		EntryType:     ledger.EntryTypeDebit,
		Amount:        5000,
		Currency:      "USD",
		BalanceBefore: 10000,
		BalanceAfter:  5000,
	})

	ldgr.Append(ledger.LedgerEntry{
		ID:            "e2",
		TransactionID: "tx-1",
		AccountID:     "acc-2",
		EntryType:     ledger.EntryTypeCredit,
		Amount:        5000,
		Currency:      "USD",
		BalanceBefore: 0,
		BalanceAfter:  5000,
	})

	if !ldgr.VerifyDoubleEntry("tx-1") {
		t.Error("double entry verification failed")
	}
}
