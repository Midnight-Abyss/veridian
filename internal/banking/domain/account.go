package domain

import (
	"errors"
	"time"
)

type AccountType string

const (
	AccountTypeChecking          AccountType = "checking"
	AccountTypeSavings           AccountType = "savings"
	AccountTypeMoneyMarket       AccountType = "money_market"
	AccountTypeCertificateOfDeposit AccountType = "certificate_of_deposit"
	AccountTypeBusinessChecking  AccountType = "business_checking"
	AccountTypeBusinessSavings   AccountType = "business_savings"
)

type AccountStatus string

const (
	AccountStatusPendingKYC AccountStatus = "pending_kyc"
	AccountStatusActive     AccountStatus = "active"
	AccountStatusFrozen     AccountStatus = "frozen"
	AccountStatusSuspended  AccountStatus = "suspended"
	AccountStatusClosed     AccountStatus = "closed"
)

type Account struct {
	ID                   string        `json:"id"`
	CustomerID           string        `json:"customer_id"`
	AccountNumber        string        `json:"account_number"`
	Type                 AccountType   `json:"type"`
	Status               AccountStatus `json:"status"`
	Balance              int64         `json:"balance"`
	AvailableBalance     int64         `json:"available_balance"`
	Currency             string        `json:"currency"`
	OverdraftLimit       int64         `json:"overdraft_limit"`
	DailyWithdrawalLimit int64         `json:"daily_withdrawal_limit"`
	DailyWithdrawn       int64         `json:"daily_withdrawn"`
	MonthlyWithdrawn     int64         `json:"monthly_withdrawn"`
	InterestRate         float64       `json:"interest_rate"`
	CreatedAt            time.Time     `json:"created_at"`
	UpdatedAt            time.Time     `json:"updated_at"`
	FrozenAt             *time.Time    `json:"frozen_at,omitempty"`
	ClosedAt             *time.Time    `json:"closed_at,omitempty"`
	LastActivityAt       *time.Time    `json:"last_activity_at,omitempty"`
}

var (
	ErrAccountNotFound      = errors.New("account not found")
	ErrAccountFrozen        = errors.New("account is frozen")
	ErrAccountClosed        = errors.New("account is closed")
	ErrInsufficientFunds    = errors.New("insufficient funds")
	ErrDailyWithdrawalLimitExceeded = errors.New("daily withdrawal limit exceeded")
	ErrInvalidAmount        = errors.New("amount must be positive")
	ErrInvalidAccountOperation = errors.New("invalid account operation")
)

func (a *Account) CanDebit(amount int64) bool {
	if a.Status != AccountStatusActive {
		return false
	}
	return amount <= a.Balance+a.OverdraftLimit
}

func (a *Account) Debit(amount int64) error {
	if amount <= 0 {
		return ErrInvalidAmount
	}
	if a.Status == AccountStatusFrozen {
		return ErrAccountFrozen
	}
	if a.Status == AccountStatusClosed {
		return ErrAccountClosed
	}
	if a.DailyWithdrawn > a.DailyWithdrawalLimit || amount > a.DailyWithdrawalLimit-a.DailyWithdrawn {
		return ErrDailyWithdrawalLimitExceeded
	}
	if !a.CanDebit(amount) {
		return ErrInsufficientFunds
	}
	a.Balance -= amount
	a.AvailableBalance -= amount
	a.DailyWithdrawn += amount
	a.MonthlyWithdrawn += amount
	now := time.Now().UTC()
	a.LastActivityAt = &now
	a.UpdatedAt = now
	return nil
}

func (a *Account) Credit(amount int64) error {
	if amount <= 0 {
		return ErrInvalidAmount
	}
	if a.Status == AccountStatusFrozen {
		return ErrAccountFrozen
	}
	if a.Status == AccountStatusClosed {
		return ErrAccountClosed
	}
	a.Balance += amount
	a.AvailableBalance += amount
	now := time.Now().UTC()
	a.LastActivityAt = &now
	a.UpdatedAt = now
	return nil
}

func (a *Account) Freeze() error {
	if a.Status == AccountStatusClosed {
		return ErrAccountClosed
	}
	a.Status = AccountStatusFrozen
	now := time.Now().UTC()
	a.FrozenAt = &now
	a.UpdatedAt = now
	return nil
}

func (a *Account) Unfreeze() error {
	if a.Status != AccountStatusFrozen {
		return ErrInvalidAccountOperation
	}
	a.Status = AccountStatusActive
	a.FrozenAt = nil
	a.UpdatedAt = time.Now().UTC()
	return nil
}

func (a *Account) Close() error {
	if a.Status == AccountStatusClosed {
		return ErrAccountClosed
	}
	if a.Status == AccountStatusFrozen {
		return ErrAccountFrozen
	}
	if a.Balance != 0 {
		return ErrInvalidAccountOperation
	}
	a.Status = AccountStatusClosed
	now := time.Now().UTC()
	a.ClosedAt = &now
	a.UpdatedAt = now
	return nil
}

func (a *Account) ResetDailyLimit() {
	a.DailyWithdrawn = 0
	a.UpdatedAt = time.Now().UTC()
}
