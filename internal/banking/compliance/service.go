package compliance

import (
	"time"

	"deus-oculus-bank/internal/banking/domain"
)

type Alert struct {
	ID          string    `json:"id"`
	Type        string    `json:"type"`
	Severity    string    `json:"severity"`
	Description string    `json:"description"`
	EntityID    string    `json:"entity_id"`
	EntityType  string    `json:"entity_type"`
	CreatedAt   time.Time `json:"created_at"`
	Status      string    `json:"status"`
}

type Service struct {
	alerts []Alert
}

func NewService() *Service {
	return &Service{}
}

func (s *Service) ScreenTransaction(tx *domain.Transaction) []Alert {
	var alerts []Alert

	if tx.Amount >= 1000000 {
		alerts = append(alerts, Alert{
			ID:          generateUUID(),
			Type:        "ctr_required",
			Severity:    "medium",
			Description: "Transaction exceeds CTR threshold",
			EntityID:    tx.ID,
			EntityType:  "transaction",
			CreatedAt:   time.Now().UTC(),
			Status:      "open",
		})
	}

	if tx.Type == domain.TransactionTypeWireOut || tx.Type == domain.TransactionTypeWireIn {
		if tx.Amount >= 500000 {
			alerts = append(alerts, Alert{
				ID:          generateUUID(),
				Type:        "wire_monitoring",
				Severity:    "medium",
				Description: "Wire transaction requires monitoring",
				EntityID:    tx.ID,
				EntityType:  "transaction",
				CreatedAt:   time.Now().UTC(),
				Status:      "open",
			})
		}
	}

	s.alerts = append(s.alerts, alerts...)
	return alerts
}

func (s *Service) GetAlerts(entityID string) []Alert {
	if entityID == "" {
		return s.alerts
	}

	var filtered []Alert
	for _, a := range s.alerts {
		if a.EntityID == entityID {
			filtered = append(filtered, a)
		}
	}
	return filtered
}

func (s *Service) TotalAlerts() int {
	return len(s.alerts)
}

func (s *Service) OpenAlerts() int {
	count := 0
	for _, a := range s.alerts {
		if a.Status == "open" {
			count++
		}
	}
	return count
}
