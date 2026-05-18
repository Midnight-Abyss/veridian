package repository

import (
	"database/sql"
	"fmt"

	"deus-oculus-bank/internal/banking/domain"
)

type AccountRepository struct {
	db *sql.DB
}

func NewAccountRepository(db *sql.DB) *AccountRepository {
	return &AccountRepository{db: db}
}

func (r *AccountRepository) Create(acc *domain.Account) error {
	_, err := r.db.Exec(`
		INSERT INTO accounts (id, customer_id, account_number, type, status, balance, available_balance, currency, overdraft_limit, created_at, updated_at)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
	`, acc.ID, acc.CustomerID, acc.AccountNumber, acc.Type, acc.Status, acc.Balance, acc.AvailableBalance, acc.Currency, acc.OverdraftLimit, acc.CreatedAt, acc.UpdatedAt)
	return err
}

func (r *AccountRepository) GetByID(id string) (*domain.Account, error) {
	acc := &domain.Account{}
	err := r.db.QueryRow(`
		SELECT id, customer_id, account_number, type, status, balance, available_balance, currency, overdraft_limit, created_at, updated_at
		FROM accounts WHERE id = $1
	`, id).Scan(&acc.ID, &acc.CustomerID, &acc.AccountNumber, &acc.Type, &acc.Status, &acc.Balance, &acc.AvailableBalance, &acc.Currency, &acc.OverdraftLimit, &acc.CreatedAt, &acc.UpdatedAt)
	if err == sql.ErrNoRows {
		return nil, domain.ErrAccountNotFound
	}
	return acc, err
}

func (r *AccountRepository) Update(acc *domain.Account) error {
	_, err := r.db.Exec(`
		UPDATE accounts SET status = $2, balance = $3, available_balance = $4, updated_at = $5, frozen_at = $6, closed_at = $7
		WHERE id = $1
	`, acc.ID, acc.Status, acc.Balance, acc.AvailableBalance, acc.UpdatedAt, acc.FrozenAt, acc.ClosedAt)
	return err
}

func (r *AccountRepository) ListByCustomer(customerID string) ([]*domain.Account, error) {
	rows, err := r.db.Query(`
		SELECT id, customer_id, account_number, type, status, balance, available_balance, currency, overdraft_limit, created_at, updated_at
		FROM accounts WHERE customer_id = $1
	`, customerID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var accounts []*domain.Account
	for rows.Next() {
		acc := &domain.Account{}
		if err := rows.Scan(&acc.ID, &acc.CustomerID, &acc.AccountNumber, &acc.Type, &acc.Status, &acc.Balance, &acc.AvailableBalance, &acc.Currency, &acc.OverdraftLimit, &acc.CreatedAt, &acc.UpdatedAt); err != nil {
			return nil, err
		}
		accounts = append(accounts, acc)
	}
	return accounts, nil
}

type TransactionRepository struct {
	db *sql.DB
}

func NewTransactionRepository(db *sql.DB) *TransactionRepository {
	return &TransactionRepository{db: db}
}

func (r *TransactionRepository) Create(tx *domain.Transaction) error {
	_, err := r.db.Exec(`
		INSERT INTO transactions (id, idempotency_key, type, status, source_account_id, dest_account_id, amount, currency, description, created_at)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
	`, tx.ID, tx.IdempotencyKey, tx.Type, tx.Status, tx.SourceAccountID, tx.DestAccountID, tx.Amount, tx.Currency, tx.Description, tx.CreatedAt)
	return err
}

func (r *TransactionRepository) GetByID(id string) (*domain.Transaction, error) {
	tx := &domain.Transaction{}
	err := r.db.QueryRow(`
		SELECT id, idempotency_key, type, status, source_account_id, dest_account_id, amount, currency, description, created_at
		FROM transactions WHERE id = $1
	`, id).Scan(&tx.ID, &tx.IdempotencyKey, &tx.Type, &tx.Status, &tx.SourceAccountID, &tx.DestAccountID, &tx.Amount, &tx.Currency, &tx.Description, &tx.CreatedAt)
	if err == sql.ErrNoRows {
		return nil, domain.ErrTransactionNotFound
	}
	return tx, err
}

func (r *TransactionRepository) GetByIdempotencyKey(key string) (*domain.Transaction, error) {
	tx := &domain.Transaction{}
	err := r.db.QueryRow(`
		SELECT id, idempotency_key, type, status, source_account_id, dest_account_id, amount, currency, description, created_at
		FROM transactions WHERE idempotency_key = $1
	`, key).Scan(&tx.ID, &tx.IdempotencyKey, &tx.Type, &tx.Status, &tx.SourceAccountID, &tx.DestAccountID, &tx.Amount, &tx.Currency, &tx.Description, &tx.CreatedAt)
	if err == sql.ErrNoRows {
		return nil, nil
	}
	return tx, err
}

func (r *TransactionRepository) Update(tx *domain.Transaction) error {
	_, err := r.db.Exec(`
		UPDATE transactions SET status = $2, processed_at = $3, completed_at = $4, failed_at = $5, fraud_score = $6, fraud_decision = $7
		WHERE id = $1
	`, tx.ID, tx.Status, tx.ProcessedAt, tx.CompletedAt, tx.FailedAt, tx.FraudScore, tx.FraudDecision)
	return err
}

func InitDB(dbURL string) (*sql.DB, error) {
	db, err := sql.Open("postgres", dbURL)
	if err != nil {
		return nil, fmt.Errorf("failed to open database: %w", err)
	}

	if err := db.Ping(); err != nil {
		return nil, fmt.Errorf("failed to ping database: %w", err)
	}

	return db, nil
}

func MigrateDB(db *sql.DB) error {
	schema := `
		CREATE TABLE IF NOT EXISTS accounts (
			id TEXT PRIMARY KEY,
			customer_id TEXT NOT NULL,
			account_number TEXT UNIQUE NOT NULL,
			type TEXT NOT NULL,
			status TEXT NOT NULL DEFAULT 'active',
			balance BIGINT NOT NULL DEFAULT 0,
			available_balance BIGINT NOT NULL DEFAULT 0,
			currency TEXT NOT NULL DEFAULT 'USD',
			overdraft_limit BIGINT NOT NULL DEFAULT 0,
			created_at TIMESTAMP NOT NULL DEFAULT NOW(),
			updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
			frozen_at TIMESTAMP,
			closed_at TIMESTAMP
		);

		CREATE TABLE IF NOT EXISTS transactions (
			id TEXT PRIMARY KEY,
			idempotency_key TEXT UNIQUE NOT NULL,
			type TEXT NOT NULL,
			status TEXT NOT NULL DEFAULT 'pending',
			source_account_id TEXT REFERENCES accounts(id),
			dest_account_id TEXT REFERENCES accounts(id),
			amount BIGINT NOT NULL,
			currency TEXT NOT NULL DEFAULT 'USD',
			description TEXT,
			fraud_score DOUBLE PRECISION,
			fraud_decision TEXT,
			created_at TIMESTAMP NOT NULL DEFAULT NOW(),
			processed_at TIMESTAMP,
			completed_at TIMESTAMP,
			failed_at TIMESTAMP
		);

		CREATE TABLE IF NOT EXISTS ledger_entries (
			id TEXT PRIMARY KEY,
			transaction_id TEXT NOT NULL REFERENCES transactions(id),
			account_id TEXT NOT NULL REFERENCES accounts(id),
			entry_type TEXT NOT NULL,
			amount BIGINT NOT NULL,
			currency TEXT NOT NULL,
			balance_before BIGINT NOT NULL,
			balance_after BIGINT NOT NULL,
			timestamp TIMESTAMP NOT NULL DEFAULT NOW(),
			hash TEXT NOT NULL,
			previous_hash TEXT NOT NULL
		);

		CREATE INDEX IF NOT EXISTS idx_accounts_customer ON accounts(customer_id);
		CREATE INDEX IF NOT EXISTS idx_transactions_source ON transactions(source_account_id);
		CREATE INDEX IF NOT EXISTS idx_transactions_dest ON transactions(dest_account_id);
		CREATE INDEX IF NOT EXISTS idx_ledger_account ON ledger_entries(account_id);
		CREATE INDEX IF NOT EXISTS idx_ledger_transaction ON ledger_entries(transaction_id);
	`

	_, err := db.Exec(schema)
	return err
}
