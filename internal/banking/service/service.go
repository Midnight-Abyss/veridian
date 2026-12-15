package service

import (
	"crypto/rand"
	"fmt"
	"math/big"
	"sync"
	"time"

	"deus-oculus-bank/internal/banking/domain"
	"deus-oculus-bank/internal/banking/ledger"
)

type AccountService struct {
	mu             sync.RWMutex
	accounts       map[string]*domain.Account
	accountNumbers map[string]string
}

func NewAccountService() *AccountService {
	return &AccountService{
		accounts:       make(map[string]*domain.Account),
		accountNumbers: make(map[string]string),
	}
}

func (s *AccountService) GetAccount(id string) (*domain.Account, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()

	acc, ok := s.accounts[id]
	if !ok {
		return nil, domain.ErrAccountNotFound
	}
	return acc, nil
}

func (s *AccountService) GetAccountByNumber(number string) (*domain.Account, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()

	id, ok := s.accountNumbers[number]
	if !ok {
		return nil, domain.ErrAccountNotFound
	}
	return s.accounts[id], nil
}

func (s *AccountService) CreateAccount(customerID string, accType domain.AccountType, currency string, overdraftLimit int64) (*domain.Account, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	accountNumber, err := generateAccountNumber()
	if err != nil {
		return nil, fmt.Errorf("failed to generate account number: %w", err)
	}

	id := generateUUID()
	acc := &domain.Account{
		ID:             id,
		CustomerID:     customerID,
		AccountNumber:  accountNumber,
		Type:           accType,
		Status:         domain.AccountStatusActive,
		Currency:             currency,
		OverdraftLimit:       overdraftLimit,
		DailyWithdrawalLimit: 1_000_000, // $10,000.00 in minor currency units.
	}

	s.accounts[id] = acc
	s.accountNumbers[accountNumber] = id
	return acc, nil
}

func (s *AccountService) FreezeAccount(id string) (*domain.Account, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	acc, ok := s.accounts[id]
	if !ok {
		return nil, domain.ErrAccountNotFound
	}
	if err := acc.Freeze(); err != nil {
		return nil, err
	}
	return acc, nil
}

func (s *AccountService) UnfreezeAccount(id string) (*domain.Account, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	acc, ok := s.accounts[id]
	if !ok {
		return nil, domain.ErrAccountNotFound
	}
	if err := acc.Unfreeze(); err != nil {
		return nil, err
	}
	return acc, nil
}

func (s *AccountService) CloseAccount(id string) (*domain.Account, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	acc, ok := s.accounts[id]
	if !ok {
		return nil, domain.ErrAccountNotFound
	}
	if err := acc.Close(); err != nil {
		return nil, err
	}
	delete(s.accountNumbers, acc.AccountNumber)
	return acc, nil
}

func (s *AccountService) ListAccounts(customerID string) []*domain.Account {
	s.mu.RLock()
	defer s.mu.RUnlock()

	var accounts []*domain.Account
	for _, acc := range s.accounts {
		if acc.CustomerID == customerID {
			accounts = append(accounts, acc)
		}
	}
	return accounts
}

func (s *AccountService) Debit(id string, amount int64) error {
	s.mu.Lock()
	defer s.mu.Unlock()

	acc, ok := s.accounts[id]
	if !ok {
		return domain.ErrAccountNotFound
	}
	return acc.Debit(amount)
}

func (s *AccountService) Credit(id string, amount int64) error {
	s.mu.Lock()
	defer s.mu.Unlock()

	acc, ok := s.accounts[id]
	if !ok {
		return domain.ErrAccountNotFound
	}
	return acc.Credit(amount)
}

func (s *AccountService) AccountExists(id string) bool {
	s.mu.RLock()
	defer s.mu.RUnlock()
	_, ok := s.accounts[id]
	return ok
}

func (s *AccountService) TotalAccounts() int {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return len(s.accounts)
}

func (s *AccountService) ActiveAccounts() int {
	s.mu.RLock()
	defer s.mu.RUnlock()
	count := 0
	for _, acc := range s.accounts {
		if acc.Status == domain.AccountStatusActive {
			count++
		}
	}
	return count
}

func generateAccountNumber() (string, error) {
	const digits = "0123456789"
	var result string
	for i := 0; i < 10; i++ {
		n, err := rand.Int(rand.Reader, big.NewInt(int64(len(digits))))
		if err != nil {
			return "", err
		}
		result += string(digits[n.Int64()])
	}
	return result, nil
}

func generateUUID() string {
	b := make([]byte, 16)
	rand.Read(b)
	return fmt.Sprintf("%08x-%04x-%04x-%04x-%012x",
		b[0:4], b[4:6], b[6:8], b[8:10], b[10:])
}

type TransactionService struct {
	mu               sync.Mutex
	transactions     map[string]*domain.Transaction
	idempotencyKeys  map[string]string
	ledger           *ledger.Ledger
	accountService   *AccountService
}

func NewTransactionService(accSvc *AccountService, ldgr *ledger.Ledger) *TransactionService {
	return &TransactionService{
		transactions:    make(map[string]*domain.Transaction),
		idempotencyKeys: make(map[string]string),
		ledger:          ldgr,
		accountService:  accSvc,
	}
}

func (s *TransactionService) GetTransaction(id string) (*domain.Transaction, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	tx, ok := s.transactions[id]
	if !ok {
		return nil, domain.ErrTransactionNotFound
	}
	return tx, nil
}

func (s *TransactionService) GetTransactionByIdempotencyKey(key string) *domain.Transaction {
	s.mu.Lock()
	defer s.mu.Unlock()

	txID, ok := s.idempotencyKeys[key]
	if !ok {
		return nil
	}
	return s.transactions[txID]
}

func (s *TransactionService) CreateTransaction(txType domain.TransactionType, amount int64, idempotencyKey, sourceID, destID, currency, description string) (*domain.Transaction, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	if existingTxID, ok := s.idempotencyKeys[idempotencyKey]; ok {
		existing := s.transactions[existingTxID]
		if existing.Status == domain.TransactionStatusPending {
			return nil, domain.ErrIdempotencyConflict
		}
		return existing, nil
	}

	tx := &domain.Transaction{
		ID:              generateUUID(),
		IdempotencyKey:  idempotencyKey,
		Type:            txType,
		Status:          domain.TransactionStatusPending,
		SourceAccountID: sourceID,
		DestAccountID:   destID,
		Amount:          amount,
		Currency:        currency,
		Description:     description,
		CreatedAt:       time.Now().UTC(),
	}

	if err := tx.Validate(); err != nil {
		return nil, err
	}

	s.transactions[tx.ID] = tx
	s.idempotencyKeys[idempotencyKey] = tx.ID
	return tx, nil
}

func (s *TransactionService) ProcessTransfer(tx *domain.Transaction) (*domain.Transaction, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	if err := tx.StartProcessing(); err != nil {
		return tx, err
	}

	src, err := s.accountService.GetAccount(tx.SourceAccountID)
	if err != nil {
		tx.Fail(err.Error())
		return tx, err
	}

	dst, err := s.accountService.GetAccount(tx.DestAccountID)
	if err != nil {
		tx.Fail(err.Error())
		return tx, err
	}

	if src.Currency != dst.Currency {
		tx.Fail("currency mismatch")
		return tx, fmt.Errorf("currency mismatch")
	}

	srcBalanceBefore := src.Balance
	dstBalanceBefore := dst.Balance

	if err := src.Debit(tx.Amount); err != nil {
		tx.Fail(err.Error())
		return tx, err
	}

	if err := dst.Credit(tx.Amount); err != nil {
		src.Credit(tx.Amount)
		tx.Fail(err.Error())
		return tx, err
	}

	s.ledger.Append(ledger.LedgerEntry{
		ID:            generateUUID(),
		TransactionID: tx.ID,
		AccountID:     tx.SourceAccountID,
		EntryType:     ledger.EntryTypeDebit,
		Amount:        tx.Amount,
		Currency:      tx.Currency,
		BalanceBefore: srcBalanceBefore,
		BalanceAfter:  src.Balance,
		Timestamp:     time.Now().UTC(),
		Description:   tx.Description,
	})

	s.ledger.Append(ledger.LedgerEntry{
		ID:            generateUUID(),
		TransactionID: tx.ID,
		AccountID:     tx.DestAccountID,
		EntryType:     ledger.EntryTypeCredit,
		Amount:        tx.Amount,
		Currency:      tx.Currency,
		BalanceBefore: dstBalanceBefore,
		BalanceAfter:  dst.Balance,
		Timestamp:     time.Now().UTC(),
		Description:   tx.Description,
	})

	tx.Complete()
	return tx, nil
}

func (s *TransactionService) ProcessDeposit(tx *domain.Transaction) (*domain.Transaction, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	if err := tx.StartProcessing(); err != nil {
		return tx, err
	}

	dst, err := s.accountService.GetAccount(tx.DestAccountID)
	if err != nil {
		tx.Fail(err.Error())
		return tx, err
	}

	balanceBefore := dst.Balance
	if err := dst.Credit(tx.Amount); err != nil {
		tx.Fail(err.Error())
		return tx, err
	}

	s.ledger.Append(ledger.LedgerEntry{
		ID:            generateUUID(),
		TransactionID: tx.ID,
		AccountID:     tx.DestAccountID,
		EntryType:     ledger.EntryTypeCredit,
		Amount:        tx.Amount,
		Currency:      tx.Currency,
		BalanceBefore: balanceBefore,
		BalanceAfter:  dst.Balance,
		Timestamp:     time.Now().UTC(),
		Description:   tx.Description,
	})

	tx.Complete()
	return tx, nil
}

func (s *TransactionService) ProcessWithdrawal(tx *domain.Transaction) (*domain.Transaction, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	if err := tx.StartProcessing(); err != nil {
		return tx, err
	}

	src, err := s.accountService.GetAccount(tx.SourceAccountID)
	if err != nil {
		tx.Fail(err.Error())
		return tx, err
	}

	balanceBefore := src.Balance
	if err := src.Debit(tx.Amount); err != nil {
		tx.Fail(err.Error())
		return tx, err
	}

	s.ledger.Append(ledger.LedgerEntry{
		ID:            generateUUID(),
		TransactionID: tx.ID,
		AccountID:     tx.SourceAccountID,
		EntryType:     ledger.EntryTypeDebit,
		Amount:        tx.Amount,
		Currency:      tx.Currency,
		BalanceBefore: balanceBefore,
		BalanceAfter:  src.Balance,
		Timestamp:     time.Now().UTC(),
		Description:   tx.Description,
	})

	tx.Complete()
	return tx, nil
}

func (s *TransactionService) ProcessTransaction(tx *domain.Transaction) (*domain.Transaction, error) {
	switch tx.Type {
	case domain.TransactionTypeTransfer, domain.TransactionTypeInternalTransfer:
		return s.ProcessTransfer(tx)
	case domain.TransactionTypeDeposit, domain.TransactionTypeWireIn, domain.TransactionTypeACHCredit:
		return s.ProcessDeposit(tx)
	case domain.TransactionTypeWithdrawal, domain.TransactionTypeWireOut, domain.TransactionTypeACHDebit:
		return s.ProcessWithdrawal(tx)
	default:
		return tx, fmt.Errorf("unsupported transaction type: %s", tx.Type)
	}
}
