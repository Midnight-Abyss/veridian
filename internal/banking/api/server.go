package api

import (
	"encoding/json"
	"net/http"
	"strconv"
	"strings"

	"deus-oculus-bank/internal/banking/domain"
	"deus-oculus-bank/internal/banking/service"
	"deus-oculus-bank/internal/config"
)

type Server struct {
	cfg              *config.Config
	accountService   *service.AccountService
	transactionService *service.TransactionService
}

func New(cfg *config.Config, accSvc *service.AccountService, txSvc *service.TransactionService) *Server {
	return &Server{
		cfg:              cfg,
		accountService:   accSvc,
		transactionService: txSvc,
	}
}

func (s *Server) Run() error {
	mux := http.NewServeMux()

	mux.HandleFunc("POST /v1/banking/accounts", s.createAccount)
	mux.HandleFunc("GET /v1/banking/accounts/{id}", s.getAccount)
	mux.HandleFunc("GET /v1/banking/accounts/{id}/balance", s.getBalance)
	mux.HandleFunc("POST /v1/banking/accounts/{id}/freeze", s.freezeAccount)
	mux.HandleFunc("POST /v1/banking/accounts/{id}/unfreeze", s.unfreezeAccount)
	mux.HandleFunc("POST /v1/banking/accounts/{id}/close", s.closeAccount)
	mux.HandleFunc("POST /v1/banking/transfers", s.transfer)
	mux.HandleFunc("POST /v1/banking/deposits", s.deposit)
	mux.HandleFunc("POST /v1/banking/withdrawals", s.withdraw)
	mux.HandleFunc("GET /v1/banking/transactions/{id}", s.getTransaction)
	mux.HandleFunc("GET /v1/banking/health", s.health)

	handler := s.authMiddleware(mux)
	handler = s.corsMiddleware(handler)
	handler = s.rateLimitMiddleware(handler)

	return http.ListenAndServe(s.cfg.Addr(), handler)
}

func (s *Server) createAccount(w http.ResponseWriter, r *http.Request) {
	var req struct {
		CustomerID     string `json:"customer_id"`
		Type           string `json:"type"`
		Currency       string `json:"currency"`
		OverdraftLimit int64  `json:"overdraft_limit"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}

	if req.Currency == "" {
		req.Currency = "USD"
	}

	acc, err := s.accountService.CreateAccount(req.CustomerID, domain.AccountType(req.Type), req.Currency, req.OverdraftLimit)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, acc)
}

func (s *Server) getAccount(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	acc, err := s.accountService.GetAccount(id)
	if err != nil {
		writeError(w, http.StatusNotFound, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, acc)
}

func (s *Server) getBalance(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	acc, err := s.accountService.GetAccount(id)
	if err != nil {
		writeError(w, http.StatusNotFound, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]interface{}{
		"account_id":       acc.ID,
		"balance":          acc.Balance,
		"available_balance": acc.AvailableBalance,
		"currency":         acc.Currency,
	})
}

func (s *Server) freezeAccount(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	acc, err := s.accountService.FreezeAccount(id)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, acc)
}

func (s *Server) unfreezeAccount(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	acc, err := s.accountService.UnfreezeAccount(id)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, acc)
}

func (s *Server) closeAccount(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	acc, err := s.accountService.CloseAccount(id)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, acc)
}

func (s *Server) transfer(w http.ResponseWriter, r *http.Request) {
	var req struct {
		SourceAccountID string `json:"source_account_id"`
		DestAccountID   string `json:"dest_account_id"`
		Amount          int64  `json:"amount"`
		Currency        string `json:"currency"`
		Description     string `json:"description"`
		IdempotencyKey  string `json:"idempotency_key"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}

	if req.Currency == "" {
		req.Currency = "USD"
	}

	tx, err := s.transactionService.CreateTransaction(
		domain.TransactionTypeTransfer,
		req.Amount,
		req.IdempotencyKey,
		req.SourceAccountID,
		req.DestAccountID,
		req.Currency,
		req.Description,
	)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	tx, err = s.transactionService.ProcessTransaction(tx)
	if err != nil {
		writeError(w, http.StatusUnprocessableEntity, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, tx)
}

func (s *Server) deposit(w http.ResponseWriter, r *http.Request) {
	var req struct {
		AccountID      string `json:"account_id"`
		Amount         int64  `json:"amount"`
		Currency       string `json:"currency"`
		Description    string `json:"description"`
		IdempotencyKey string `json:"idempotency_key"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}

	if req.Currency == "" {
		req.Currency = "USD"
	}

	tx, err := s.transactionService.CreateTransaction(
		domain.TransactionTypeDeposit,
		req.Amount,
		req.IdempotencyKey,
		"",
		req.AccountID,
		req.Currency,
		req.Description,
	)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	tx, err = s.transactionService.ProcessTransaction(tx)
	if err != nil {
		writeError(w, http.StatusUnprocessableEntity, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, tx)
}

func (s *Server) withdraw(w http.ResponseWriter, r *http.Request) {
	var req struct {
		AccountID      string `json:"account_id"`
		Amount         int64  `json:"amount"`
		Currency       string `json:"currency"`
		Description    string `json:"description"`
		IdempotencyKey string `json:"idempotency_key"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}

	if req.Currency == "" {
		req.Currency = "USD"
	}

	tx, err := s.transactionService.CreateTransaction(
		domain.TransactionTypeWithdrawal,
		req.Amount,
		req.IdempotencyKey,
		req.AccountID,
		"",
		req.Currency,
		req.Description,
	)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	tx, err = s.transactionService.ProcessTransaction(tx)
	if err != nil {
		writeError(w, http.StatusUnprocessableEntity, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, tx)
}

func (s *Server) getTransaction(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	tx, err := s.transactionService.GetTransaction(id)
	if err != nil {
		writeError(w, http.StatusNotFound, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, tx)
}

func (s *Server) health(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{
		"status":  "healthy",
		"service": "deus-oculus-bank",
	})
}

func (s *Server) authMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/v1/banking/health") {
			next.ServeHTTP(w, r)
			return
		}

		auth := r.Header.Get("Authorization")
		if auth == "" {
			writeError(w, http.StatusUnauthorized, "missing authorization")
			return
		}

		if !strings.HasPrefix(auth, "Bearer ") {
			writeError(w, http.StatusUnauthorized, "invalid authorization format")
			return
		}

		token := strings.TrimPrefix(auth, "Bearer ")
		if token != s.cfg.JWTSecret && !validateJWT(token, s.cfg.JWTSecret) {
			writeError(w, http.StatusUnauthorized, "invalid token")
			return
		}

		next.ServeHTTP(w, r)
	})
}

func (s *Server) corsMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
		w.Header().Set("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Idempotency-Key")
		w.Header().Set("Access-Control-Max-Age", "86400")

		if r.Method == "OPTIONS" {
			w.WriteHeader(http.StatusNoContent)
			return
		}

		next.ServeHTTP(w, r)
	})
}

func (s *Server) rateLimitMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		next.ServeHTTP(w, r)
	})
}

func validateJWT(token, secret string) bool {
	return token == secret
}

func writeJSON(w http.ResponseWriter, status int, v interface{}) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, message string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(map[string]interface{}{
		"error":   http.StatusText(status),
		"message": message,
	})
}
