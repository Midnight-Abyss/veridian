package api

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"deus-oculus-bank/internal/banking/domain"
	"deus-oculus-bank/internal/banking/service"
	"deus-oculus-bank/internal/config"
)

// maxRequestBodyBytes limits inbound API payloads to 1 MiB. Banking endpoints
// accept small JSON commands, not bulk uploads.
const maxRequestBodyBytes int64 = 1 << 20
const maxRateWindowEntries = 10000

func requestBodyLimitMiddleware(next http.Handler) http.Handler {
	return http.MaxBytesHandler(next, maxRequestBodyBytes)
}

const maxJSONNestingDepth = 64
const maxJSONTokens = 100000

func scanJSONValue(decoder *json.Decoder, depth int, tokenCount *int) error {
	if depth > maxJSONNestingDepth {
		return errors.New("request JSON exceeds the nesting limit")
	}
	token, err := decoder.Token()
	if err != nil {
		return err
	}
	*tokenCount++
	if *tokenCount > maxJSONTokens {
		return errors.New("request JSON exceeds the token limit")
	}
	delimiter, isDelimiter := token.(json.Delim)
	if !isDelimiter {
		return nil
	}
	switch delimiter {
	case '{':
		seen := make(map[string]struct{})
		for decoder.More() {
			keyToken, err := decoder.Token()
			if err != nil {
				return err
			}
			*tokenCount++
			if *tokenCount > maxJSONTokens {
				return errors.New("request JSON exceeds the token limit")
			}
			key, ok := keyToken.(string)
			if !ok {
				return errors.New("request JSON object key is not a string")
			}
			if _, duplicate := seen[key]; duplicate {
				return errors.New("request JSON contains a duplicate object key")
			}
			seen[key] = struct{}{}
			if err := scanJSONValue(decoder, depth+1, tokenCount); err != nil {
				return err
			}
		}
		closing, err := decoder.Token()
		if err != nil || closing != json.Delim('}') {
			return errors.New("request JSON object is malformed")
		}
	case '[':
		for decoder.More() {
			if err := scanJSONValue(decoder, depth+1, tokenCount); err != nil {
				return err
			}
		}
		closing, err := decoder.Token()
		if err != nil || closing != json.Delim(']') {
			return errors.New("request JSON array is malformed")
		}
	default:
		return errors.New("request JSON contains an unexpected delimiter")
	}
	return nil
}

// decodeSingleJSON bounds and validates the complete request before decoding it
// into the endpoint's typed request structure. Duplicate keys are rejected so
// downstream components cannot disagree about which value was authoritative.
func decodeSingleJSON(r *http.Request, destination interface{}) error {
	body, err := io.ReadAll(io.LimitReader(r.Body, maxRequestBodyBytes+1))
	if err != nil {
		return err
	}
	if int64(len(body)) > maxRequestBodyBytes {
		return errors.New("request body exceeds the size limit")
	}
	if !utf8.Valid(body) {
		return errors.New("request body must be valid UTF-8")
	}
	trimmedBody := bytes.TrimSpace(body)
	if len(trimmedBody) == 0 || trimmedBody[0] != '{' {
		return errors.New("request body must be a JSON object")
	}
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.UseNumber()
	tokenCount := 0
	if err := scanJSONValue(decoder, 0, &tokenCount); err != nil {
		return err
	}
	if _, err := decoder.Token(); err != io.EOF {
		if err == nil {
			return errors.New("request body must contain exactly one JSON value")
		}
		return err
	}
	return json.Unmarshal(body, destination)
}

type rateWindow struct {
	started time.Time
	count   int
}

type jwtClaimsContextKey struct{}

type requestClaims struct {
	Subject string   `json:"sub"`
	Scope   string   `json:"scope"`
	Scopes  []string `json:"scopes"`
	Tenant  string   `json:"tenant"`
	Tenants []string `json:"tenants"`
}

func claimsFromRequest(r *http.Request) requestClaims {
	claims, _ := r.Context().Value(jwtClaimsContextKey{}).(requestClaims)
	return claims
}

func ownerKey(claims requestClaims) string {
	if claims.Subject == "" || claims.Tenant == "" {
		return ""
	}
	return claims.Tenant + ":" + claims.Subject
}

func hasRequiredScope(claims requestClaims, required string) bool {
	if required == "" {
		return true
	}
	allowed := make(map[string]struct{})
	for _, scope := range strings.Fields(claims.Scope) {
		allowed[scope] = struct{}{}
	}
	for _, scope := range claims.Scopes {
		allowed[scope] = struct{}{}
	}
	_, ok := allowed[required]
	_, bankAdmin := allowed["bank:admin"]
	_, admin := allowed["admin"]
	return ok || bankAdmin || admin
}

func requiredRouteScope(method string) string {
	if method == http.MethodGet {
		return "bank:read"
	}
	return "bank:write"
}

func (s *Server) accountOwnedBy(r *http.Request, accountID string) bool {
	claims := claimsFromRequest(r)
	key := ownerKey(claims)
	if key == "" || s.accountService == nil {
		return false
	}
	account, err := s.accountService.GetAccount(accountID)
	return err == nil && account.CustomerID == key
}

func (s *Server) requireAccountOwner(w http.ResponseWriter, r *http.Request, accountID string) bool {
	if !s.accountOwnedBy(r, accountID) {
		writeError(w, http.StatusNotFound, "account not found")
		return false
	}
	return true
}

func (s *Server) transactionOwnedBy(r *http.Request, tx *domain.Transaction) bool {
	if tx == nil {
		return false
	}
	owned := false
	if tx.SourceAccountID != "" {
		if !s.accountOwnedBy(r, tx.SourceAccountID) {
			return false
		}
		owned = true
	}
	if tx.DestAccountID != "" {
		if !s.accountOwnedBy(r, tx.DestAccountID) {
			return false
		}
		owned = true
	}
	return owned
}

type Server struct {
	cfg                *config.Config
	accountService     *service.AccountService
	transactionService *service.TransactionService
	rateMu             sync.Mutex
	rateWindows        map[string]rateWindow
}

func New(cfg *config.Config, accSvc *service.AccountService, txSvc *service.TransactionService) *Server {
	return &Server{
		cfg:              cfg,
		accountService:   accSvc,
		transactionService: txSvc,
		rateWindows:      make(map[string]rateWindow),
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
	// Bound JSON and other request bodies before they reach route handlers.
	handler = requestBodyLimitMiddleware(handler)

	httpServer := &http.Server{
		Addr:              s.cfg.Addr(),
		Handler:           handler,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       60 * time.Second,
		MaxHeaderBytes:    1 << 20,
	}
	if s.cfg.TLSCertFile != "" && s.cfg.TLSKeyFile != "" {
		return httpServer.ListenAndServeTLS(s.cfg.TLSCertFile, s.cfg.TLSKeyFile)
	}
	return httpServer.ListenAndServe()
}

func (s *Server) createAccount(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Type           string `json:"type"`
		Currency       string `json:"currency"`
		OverdraftLimit int64  `json:"overdraft_limit"`
	}
	if err := decodeSingleJSON(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}

	if req.Currency == "" {
		req.Currency = "USD"
	}

	customerID := ownerKey(claimsFromRequest(r))
	if customerID == "" {
		writeError(w, http.StatusUnauthorized, "authenticated subject and tenant are required")
		return
	}
	acc, err := s.accountService.CreateAccount(customerID, domain.AccountType(req.Type), req.Currency, req.OverdraftLimit)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	writeJSON(w, http.StatusCreated, acc)
}

func (s *Server) getAccount(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	acc, err := s.accountService.GetAccount(id)
	if err != nil || !s.accountOwnedBy(r, id) {
		writeError(w, http.StatusNotFound, "account not found")
		return
	}
	writeJSON(w, http.StatusOK, acc)
}

func (s *Server) getBalance(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	acc, err := s.accountService.GetAccount(id)
	if err != nil || !s.accountOwnedBy(r, id) {
		writeError(w, http.StatusNotFound, "account not found")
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
	if !s.requireAccountOwner(w, r, id) {
		return
	}
	acc, err := s.accountService.FreezeAccount(id)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, acc)
}

func (s *Server) unfreezeAccount(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	if !s.requireAccountOwner(w, r, id) {
		return
	}
	acc, err := s.accountService.UnfreezeAccount(id)
	if err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, acc)
}

func (s *Server) closeAccount(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	if !s.requireAccountOwner(w, r, id) {
		return
	}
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
	if err := decodeSingleJSON(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}

	if req.Currency == "" {
		req.Currency = "USD"
	}
	if !s.requireAccountOwner(w, r, req.SourceAccountID) || !s.requireAccountOwner(w, r, req.DestAccountID) {
		return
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
	if err := decodeSingleJSON(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}

	if req.Currency == "" {
		req.Currency = "USD"
	}
	if !s.requireAccountOwner(w, r, req.AccountID) {
		return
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
	if err := decodeSingleJSON(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid request body")
		return
	}

	if req.Currency == "" {
		req.Currency = "USD"
	}
	if !s.requireAccountOwner(w, r, req.AccountID) {
		return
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
	if err != nil || !s.transactionOwnedBy(r, tx) {
		writeError(w, http.StatusNotFound, "transaction not found")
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
		if r.URL.Path == "/v1/banking/health" {
			next.ServeHTTP(w, r)
			return
		}

		auth := r.Header.Get("Authorization")
		if !strings.HasPrefix(auth, "Bearer ") {
			writeError(w, http.StatusUnauthorized, "missing or invalid bearer authorization")
			return
		}

		token := strings.TrimSpace(strings.TrimPrefix(auth, "Bearer "))
		if !validateJWT(token, s.cfg.JWTSecret, s.cfg.JWTIssuer, s.cfg.JWTAudience) {
			writeError(w, http.StatusUnauthorized, "invalid or expired token")
			return
		}

		parts := strings.Split(token, ".")
		payload, err := base64.RawURLEncoding.DecodeString(parts[1])
		if err != nil {
			writeError(w, http.StatusUnauthorized, "invalid token claims")
			return
		}
		var claims requestClaims
		if json.Unmarshal(payload, &claims) != nil || ownerKey(claims) == "" {
			writeError(w, http.StatusUnauthorized, "token subject and tenant are required")
			return
		}
		if !hasRequiredScope(claims, requiredRouteScope(r.Method)) {
			writeError(w, http.StatusForbidden, "insufficient scope")
			return
		}

		ctx := context.WithValue(r.Context(), jwtClaimsContextKey{}, claims)
		next.ServeHTTP(w, r.WithContext(ctx))
	})
}

func (s *Server) corsMiddleware(next http.Handler) http.Handler {
	allowed := make(map[string]struct{}, len(s.cfg.AllowedOrigins))
	for _, origin := range s.cfg.AllowedOrigins {
		allowed[origin] = struct{}{}
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		origin := r.Header.Get("Origin")
		_, originAllowed := allowed[origin]
		if origin != "" && originAllowed {
			w.Header().Set("Access-Control-Allow-Origin", origin)
			w.Header().Add("Vary", "Origin")
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
			w.Header().Set("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Idempotency-Key")
			w.Header().Set("Access-Control-Max-Age", "600")
		}
		if r.Method == "OPTIONS" {
			if origin != "" && !originAllowed {
				writeError(w, http.StatusForbidden, "origin not allowed")
				return
			}
			w.WriteHeader(http.StatusNoContent)
			return
		}
		next.ServeHTTP(w, r)
	})
}

func (s *Server) rateLimitMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ip, _, err := net.SplitHostPort(r.RemoteAddr)
		if err != nil {
			ip = r.RemoteAddr
		}
		now := time.Now()
		limit := s.cfg.RateLimitPerMin
		if limit < 1 {
			limit = 120
		}

		s.rateMu.Lock()
		window, exists := s.rateWindows[ip]
		if !exists && len(s.rateWindows) >= maxRateWindowEntries {
			for key, entry := range s.rateWindows {
				if now.Sub(entry.started) >= time.Minute {
					delete(s.rateWindows, key)
				}
			}
			if len(s.rateWindows) >= maxRateWindowEntries {
				s.rateMu.Unlock()
				writeError(w, http.StatusServiceUnavailable, "rate limiter capacity reached")
				return
			}
		}
		window = s.rateWindows[ip]
		if window.started.IsZero() || now.Sub(window.started) >= time.Minute {
			window = rateWindow{started: now, count: 0}
		}
		if window.count >= limit {
			retryAfter := int(time.Until(window.started.Add(time.Minute)).Seconds()) + 1
			s.rateMu.Unlock()
			w.Header().Set("Retry-After", strconv.Itoa(retryAfter))
			writeError(w, http.StatusTooManyRequests, "rate limit exceeded")
			return
		}
		window.count++
		s.rateWindows[ip] = window
		s.rateMu.Unlock()

		next.ServeHTTP(w, r)
	})
}

func validateJWT(token, secret, issuer, audience string) bool {
	if token == "" || secret == "" || len(token) > 8192 {
		return false
	}
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		return false
	}

	headerBytes, err := base64.RawURLEncoding.DecodeString(parts[0])
	if err != nil {
		return false
	}
	var header struct {
		Algorithm string `json:"alg"`
	}
	if json.Unmarshal(headerBytes, &header) != nil || header.Algorithm != "HS256" {
		return false
	}

	signature, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil {
		return false
	}
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(parts[0] + "." + parts[1]))
	if !hmac.Equal(signature, mac.Sum(nil)) {
		return false
	}

	payloadBytes, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return false
	}
	var claims struct {
		Subject string      `json:"sub"`
		Issuer  string      `json:"iss"`
		Audience interface{} `json:"aud"`
		Expires int64       `json:"exp"`
		NotBefore int64     `json:"nbf"`
		Scope   string      `json:"scope"`
		Scopes  []string    `json:"scopes"`
		Tenant  string      `json:"tenant"`
		Tenants []string    `json:"tenants"`
	}
	if json.Unmarshal(payloadBytes, &claims) != nil {
		return false
	}
	now := time.Now().Unix()
	if claims.Subject == "" || claims.Expires <= now || (claims.NotBefore > 0 && claims.NotBefore > now) {
		return false
	}
	if issuer != "" && claims.Issuer != issuer {
		return false
	}

	audienceMatches := false
	switch value := claims.Audience.(type) {
	case string:
		audienceMatches = value == audience
	case []interface{}:
		for _, item := range value {
			if item == audience {
				audienceMatches = true
				break
			}
		}
	}
	if !audienceMatches {
		return false
	}

	hasScope := strings.TrimSpace(claims.Scope) != "" || len(claims.Scopes) > 0
	hasTenant := strings.TrimSpace(claims.Tenant) != "" || len(claims.Tenants) > 0
	return hasScope && hasTenant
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
