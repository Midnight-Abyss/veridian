package fraud

import (
	"deus-oculus-bank/internal/banking/domain"
)

type Engine struct {
	blockThreshold  float64
	reviewThreshold float64
}

func NewEngine(blockThreshold, reviewThreshold float64) *Engine {
	return &Engine{
		blockThreshold:  blockThreshold,
		reviewThreshold: reviewThreshold,
	}
}

type EvaluationResult struct {
	Score    float64 `json:"score"`
	Decision string  `json:"decision"`
	Reason   string  `json:"reason"`
}

func (e *Engine) Evaluate(tx *domain.Transaction) EvaluationResult {
	score := 0.0
	reasons := []string{}

	if tx.Amount > 10000 {
		score += 0.3
		reasons = append(reasons, "high_value")
	}
	if tx.Amount > 50000 {
		score += 0.3
		reasons = append(reasons, "very_high_value")
	}
	if tx.Type == domain.TransactionTypeWireOut {
		score += 0.1
		reasons = append(reasons, "wire_out")
	}

	var decision string
	if score >= e.blockThreshold {
		decision = "block"
	} else if score >= e.reviewThreshold {
		decision = "review"
	} else {
		decision = "approve"
	}

	reason := ""
	if len(reasons) > 0 {
		reason = reasons[0]
	}

	return EvaluationResult{
		Score:    score,
		Decision: decision,
		Reason:   reason,
	}
}

func (e *Engine) ApplyDecision(tx *domain.Transaction) {
	result := e.Evaluate(tx)
	tx.ApplyFraudDecision(result.Score, result.Decision, e.blockThreshold, e.reviewThreshold)
}
