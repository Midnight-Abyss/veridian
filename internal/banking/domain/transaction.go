package domain

import (
	"errors"
	"time"
)

type TransactionType string

const (
	TransactionTypeTransfer          TransactionType = "transfer"
	TransactionTypeDeposit           TransactionType = "deposit"
	TransactionTypeWithdrawal        TransactionType = "withdrawal"
	TransactionTypeACHCredit         TransactionType = "ach_credit"
	TransactionTypeACHDebit          TransactionType = "ach_debit"
	TransactionTypeWireIn            TransactionType = "wire_in"
	TransactionTypeWireOut           TransactionType = "wire_out"
	TransactionTypeFee               TransactionType = "fee"
	TransactionTypeInterest          TransactionType = "interest"
	TransactionTypeChargeback        TransactionType = "chargeback"
	TransactionTypeReversal          TransactionType = "reversal"
	TransactionTypeInternalTransfer  TransactionType = "internal_transfer"
)

type TransactionStatus string

const (
	TransactionStatusPending       TransactionStatus = "pending"
	TransactionStatusProcessing    TransactionStatus = "processing"
	TransactionStatusCompleted     TransactionStatus = "completed"
	TransactionStatusFailed        TransactionStatus = "failed"
	TransactionStatusReversed      TransactionStatus = "reversed"
	TransactionStatusFlaggedFraud  TransactionStatus = "flagged_fraud"
	TransactionStatusRequiresReview TransactionStatus = "requires_review"
	TransactionStatusCancelled     TransactionStatus = "cancelled"
)

type Transaction struct {
	ID                   string            `json:"id"`
	IdempotencyKey       string            `json:"idempotency_key"`
	Type                 TransactionType   `json:"type"`
	Status               TransactionStatus `json:"status"`
	SourceAccountID      string            `json:"source_account_id,omitempty"`
	DestAccountID        string            `json:"dest_account_id,omitempty"`
	Amount               int64             `json:"amount"`
	Currency             string            `json:"currency"`
	Description          string            `json:"description"`
	Metadata             map[string]string `json:"metadata,omitempty"`
	FraudScore           *float64          `json:"fraud_score,omitempty"`
	FraudDecision        *string           `json:"fraud_decision,omitempty"`
	FraudReason          *string           `json:"fraud_reason,omitempty"`
	CreatedAt            time.Time         `json:"created_at"`
	ProcessedAt          *time.Time        `json:"processed_at,omitempty"`
	CompletedAt          *time.Time        `json:"completed_at,omitempty"`
	FailedAt             *time.Time        `json:"failed_at,omitempty"`
	ReversedAt           *time.Time        `json:"reversed_at,omitempty"`
	ReversalTransactionID *string          `json:"reversal_transaction_id,omitempty"`
	ReferenceNumber      string            `json:"reference_number,omitempty"`
	FeeAmount            int64             `json:"fee_amount"`
}

var (
	ErrTransactionNotFound      = errors.New("transaction not found")
	ErrInvalidTransaction       = errors.New("invalid transaction")
	ErrIdempotencyConflict      = errors.New("idempotency key already in use")
)

func (t *Transaction) Validate() error {
	if t.Amount <= 0 {
		return ErrInvalidTransaction
	}
	if t.Type == TransactionTypeTransfer || t.Type == TransactionTypeInternalTransfer ||
		t.Type == TransactionTypeWireOut || t.Type == TransactionTypeACHDebit {
		if t.SourceAccountID == "" || t.DestAccountID == "" {
			return ErrInvalidTransaction
		}
	}
	if t.Type == TransactionTypeDeposit || t.Type == TransactionTypeWireIn || t.Type == TransactionTypeACHCredit {
		if t.DestAccountID == "" {
			return ErrInvalidTransaction
		}
	}
	if t.Type == TransactionTypeWithdrawal {
		if t.SourceAccountID == "" {
			return ErrInvalidTransaction
		}
	}
	return nil
}

func (t *Transaction) StartProcessing() error {
	if t.Status != TransactionStatusPending {
		return ErrInvalidTransaction
	}
	t.Status = TransactionStatusProcessing
	now := time.Now().UTC()
	t.ProcessedAt = &now
	return nil
}

func (t *Transaction) Complete() error {
	if t.Status != TransactionStatusPending && t.Status != TransactionStatusProcessing {
		return ErrInvalidTransaction
	}
	t.Status = TransactionStatusCompleted
	now := time.Now().UTC()
	t.CompletedAt = &now
	if t.ReferenceNumber == "" {
		t.ReferenceNumber = t.GenerateReference()
	}
	return nil
}

func (t *Transaction) Fail(reason string) error {
	if t.Status == TransactionStatusCompleted || t.Status == TransactionStatusReversed {
		return ErrInvalidTransaction
	}
	t.Status = TransactionStatusFailed
	now := time.Now().UTC()
	t.FailedAt = &now
	if t.Metadata == nil {
		t.Metadata = make(map[string]string)
	}
	t.Metadata["failure_reason"] = reason
	return nil
}

func (t *Transaction) FlagFraud(score float64, decision, reason string) error {
	if t.Status != TransactionStatusPending && t.Status != TransactionStatusProcessing {
		return ErrInvalidTransaction
	}
	t.Status = TransactionStatusFlaggedFraud
	t.FraudScore = &score
	t.FraudDecision = &decision
	t.FraudReason = &reason
	now := time.Now().UTC()
	t.FailedAt = &now
	if t.Metadata == nil {
		t.Metadata = make(map[string]string)
	}
	t.Metadata["fraud_flagged_at"] = now.Format(time.RFC3339)
	return nil
}

func (t *Transaction) Reverse(reversalTxID string) error {
	if t.Status != TransactionStatusCompleted && t.Status != TransactionStatusFlaggedFraud {
		return ErrInvalidTransaction
	}
	t.Status = TransactionStatusReversed
	now := time.Now().UTC()
	t.ReversedAt = &now
	t.ReversalTransactionID = &reversalTxID
	return nil
}

func (t *Transaction) ApplyFraudDecision(score float64, decision string, blockThreshold, reviewThreshold float64) {
	t.FraudScore = &score
	t.FraudDecision = &decision
	if score >= blockThreshold {
		t.FlagFraud(score, decision, "high_risk")
	} else if score >= reviewThreshold {
		t.Status = TransactionStatusRequiresReview
	}
}

func (t *Transaction) GenerateReference() string {
	return "TXN-" + time.Now().UTC().Format("20060102150405") + "-" + t.ID[:8]
}
