package api

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"
	"time"

	"deus-oculus-bank/internal/banking/domain"
	"deus-oculus-bank/internal/banking/ledger"
	"deus-oculus-bank/internal/banking/service"
	"deus-oculus-bank/internal/config"
)

func signTestJWT(t *testing.T, secret string, claims map[string]interface{}) string {
	t.Helper()
	header, _ := json.Marshal(map[string]string{"alg": "HS256", "typ": "JWT"})
	payload, _ := json.Marshal(claims)
	encodedHeader := base64.RawURLEncoding.EncodeToString(header)
	encodedPayload := base64.RawURLEncoding.EncodeToString(payload)
	unsigned := encodedHeader + "." + encodedPayload
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(unsigned))
	signature := base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
	return unsigned + "." + signature
}

func validClaims() map[string]interface{} {
	return map[string]interface{}{
		"sub": "test-user",
		"iss": "veridian",
		"aud": "veridian-api",
		"exp": time.Now().Add(time.Minute).Unix(),
		"scope": "bank:read bank:write",
		"tenant": "tenant-a",
	}
}

func TestValidateJWTRequiresValidHS256Claims(t *testing.T) {
	secret := "test-secret-that-is-long-enough-for-hmac"
	token := signTestJWT(t, secret, validClaims())
	if !validateJWT(token, secret, "veridian", "veridian-api") {
		t.Fatal("expected valid token to pass")
	}
	if validateJWT(token, secret, "wrong-issuer", "veridian-api") {
		t.Fatal("wrong issuer must fail")
	}
	if validateJWT(token, secret, "veridian", "wrong-audience") {
		t.Fatal("wrong audience must fail")
	}
	if validateJWT(token, "wrong-secret", "veridian", "veridian-api") {
		t.Fatal("wrong signature key must fail")
	}
}

func TestValidateJWTRejectsExpiredAndUnscopedTokens(t *testing.T) {
	secret := "test-secret-that-is-long-enough-for-hmac"
	expired := validClaims()
	expired["exp"] = time.Now().Add(-time.Minute).Unix()
	if validateJWT(signTestJWT(t, secret, expired), secret, "veridian", "veridian-api") {
		t.Fatal("expired token must fail")
	}

	unscoped := validClaims()
	delete(unscoped, "scope")
	delete(unscoped, "tenant")
	if validateJWT(signTestJWT(t, secret, unscoped), secret, "veridian", "veridian-api") {
		t.Fatal("token without scope and tenant must fail")
	}
}

func TestAuthMiddlewareRejectsRawSecret(t *testing.T) {
	secret := "test-secret-that-is-long-enough-for-hmac"
	server := New(&config.Config{JWTSecret: secret, JWTIssuer: "veridian", JWTAudience: "veridian-api"}, nil, nil)
	handler := server.authMiddleware(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))

	rawRequest := httptest.NewRequest(http.MethodGet, "/private", nil)
	rawRequest.Header.Set("Authorization", "Bearer "+secret)
	rawResponse := httptest.NewRecorder()
	handler.ServeHTTP(rawResponse, rawRequest)
	if rawResponse.Code != http.StatusUnauthorized {
		t.Fatalf("raw secret bearer must be rejected, got %d", rawResponse.Code)
	}

	validRequest := httptest.NewRequest(http.MethodGet, "/private", nil)
	validRequest.Header.Set("Authorization", "Bearer "+signTestJWT(t, secret, validClaims()))
	validResponse := httptest.NewRecorder()
	handler.ServeHTTP(validResponse, validRequest)
	if validResponse.Code != http.StatusNoContent {
		t.Fatalf("valid signed JWT should pass, got %d", validResponse.Code)
	}
}

func TestCORSMiddlewareUsesExactOriginAllowlist(t *testing.T) {
	server := New(&config.Config{AllowedOrigins: []string{"https://app.example"}}, nil, nil)
	handler := server.corsMiddleware(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))

	allowed := httptest.NewRequest(http.MethodGet, "/private", nil)
	allowed.Header.Set("Origin", "https://app.example")
	allowedResponse := httptest.NewRecorder()
	handler.ServeHTTP(allowedResponse, allowed)
	if got := allowedResponse.Header().Get("Access-Control-Allow-Origin"); got != "https://app.example" {
		t.Fatalf("expected allowlisted origin, got %q", got)
	}

	denied := httptest.NewRequest(http.MethodOptions, "/private", nil)
	denied.Header.Set("Origin", "https://attacker.example")
	deniedResponse := httptest.NewRecorder()
	handler.ServeHTTP(deniedResponse, denied)
	if deniedResponse.Code != http.StatusForbidden {
		t.Fatalf("expected forbidden preflight, got %d", deniedResponse.Code)
	}
	if got := deniedResponse.Header().Get("Access-Control-Allow-Origin"); got != "" {
		t.Fatalf("untrusted origin must not receive CORS access, got %q", got)
	}
}

func TestRateLimitMiddlewareEnforcesPerIPWindow(t *testing.T) {
	server := New(&config.Config{RateLimitPerMin: 1}, nil, nil)
	handler := server.rateLimitMiddleware(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))

	first := httptest.NewRequest(http.MethodGet, "/private", nil)
	first.RemoteAddr = "203.0.113.5:12345"
	firstResponse := httptest.NewRecorder()
	handler.ServeHTTP(firstResponse, first)
	if firstResponse.Code != http.StatusNoContent {
		t.Fatalf("first request should pass, got %d", firstResponse.Code)
	}

	second := httptest.NewRequest(http.MethodGet, "/private", nil)
	second.RemoteAddr = "203.0.113.5:54321"
	secondResponse := httptest.NewRecorder()
	handler.ServeHTTP(secondResponse, second)
	if secondResponse.Code != http.StatusTooManyRequests {
		t.Fatalf("second request should be rate limited, got %d", secondResponse.Code)
	}
}

func TestAuthMiddlewareEnforcesBankScopes(t *testing.T) {
	secret := "test-secret-that-is-long-enough-for-hmac"
	server := New(&config.Config{JWTSecret: secret, JWTIssuer: "veridian", JWTAudience: "veridian-api"}, nil, nil)
	handler := server.authMiddleware(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))

	readOnly := validClaims()
	readOnly["scope"] = "bank:read"
	request := httptest.NewRequest(http.MethodPost, "/v1/banking/transfers", nil)
	request.Header.Set("Authorization", "Bearer "+signTestJWT(t, secret, readOnly))
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)
	if response.Code != http.StatusForbidden {
		t.Fatalf("write route must reject read-only token, got %d", response.Code)
	}

	readRequest := httptest.NewRequest(http.MethodGet, "/v1/banking/accounts/a1", nil)
	readRequest.Header.Set("Authorization", "Bearer "+signTestJWT(t, secret, readOnly))
	readResponse := httptest.NewRecorder()
	handler.ServeHTTP(readResponse, readRequest)
	if readResponse.Code != http.StatusNoContent {
		t.Fatalf("read route should accept read scope, got %d", readResponse.Code)
	}
}

func TestAccountEndpointsEnforceTenantAndSubjectOwnership(t *testing.T) {
	secret := "test-secret-that-is-long-enough-for-hmac"
	cfg := &config.Config{JWTSecret: secret, JWTIssuer: "veridian", JWTAudience: "veridian-api"}
	accounts := service.NewAccountService()
	transactions := service.NewTransactionService(accounts, ledger.NewLedger())
	server := New(cfg, accounts, transactions)

	owner := requestClaims{Subject: "test-user", Tenant: "tenant-a"}
	account, err := accounts.CreateAccount(ownerKey(owner), domain.AccountTypeChecking, "USD", 0)
	if err != nil {
		t.Fatal(err)
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /v1/banking/accounts/{id}", server.getAccount)
	handler := server.authMiddleware(mux)

	ownerRequest := httptest.NewRequest(http.MethodGet, "/v1/banking/accounts/"+account.ID, nil)
	ownerRequest.Header.Set("Authorization", "Bearer "+signTestJWT(t, secret, validClaims()))
	ownerResponse := httptest.NewRecorder()
	handler.ServeHTTP(ownerResponse, ownerRequest)
	if ownerResponse.Code != http.StatusOK {
		t.Fatalf("owner should access account, got %d", ownerResponse.Code)
	}

	foreignClaims := validClaims()
	foreignClaims["sub"] = "different-user"
	foreignRequest := httptest.NewRequest(http.MethodGet, "/v1/banking/accounts/"+account.ID, nil)
	foreignRequest.Header.Set("Authorization", "Bearer "+signTestJWT(t, secret, foreignClaims))
	foreignResponse := httptest.NewRecorder()
	handler.ServeHTTP(foreignResponse, foreignRequest)
	if foreignResponse.Code != http.StatusNotFound {
		t.Fatalf("foreign subject must not access account, got %d", foreignResponse.Code)
	}

	otherTenantClaims := validClaims()
	otherTenantClaims["tenant"] = "tenant-b"
	tenantRequest := httptest.NewRequest(http.MethodGet, "/v1/banking/accounts/"+account.ID, nil)
	tenantRequest.Header.Set("Authorization", "Bearer "+signTestJWT(t, secret, otherTenantClaims))
	tenantResponse := httptest.NewRecorder()
	handler.ServeHTTP(tenantResponse, tenantRequest)
	if tenantResponse.Code != http.StatusNotFound {
		t.Fatalf("foreign tenant must not access account, got %d", tenantResponse.Code)
	}
}

func TestCreateAccountIgnoresClientSuppliedOwner(t *testing.T) {
	secret := "test-secret-that-is-long-enough-for-hmac"
	cfg := &config.Config{JWTSecret: secret, JWTIssuer: "veridian", JWTAudience: "veridian-api"}
	accounts := service.NewAccountService()
	server := New(cfg, accounts, nil)
	mux := http.NewServeMux()
	mux.HandleFunc("POST /v1/banking/accounts", server.createAccount)
	handler := server.authMiddleware(mux)

	body := strings.NewReader(`{"customer_id":"attacker-controlled","type":"checking","currency":"USD"}`)
	request := httptest.NewRequest(http.MethodPost, "/v1/banking/accounts", body)
	request.Header.Set("Authorization", "Bearer "+signTestJWT(t, secret, validClaims()))
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)
	if response.Code != http.StatusCreated {
		t.Fatalf("expected account creation, got %d: %s", response.Code, response.Body.String())
	}

	created := accounts.ListAccounts("tenant-a:test-user")
	if len(created) != 1 {
		t.Fatalf("account must be bound to token subject and tenant, got %d", len(created))
	}
	if len(accounts.ListAccounts("attacker-controlled")) != 0 {
		t.Fatal("client-supplied customer_id must be ignored")
	}
}

func TestRateLimitMiddlewareBoundsActiveIPState(t *testing.T) {
	server := New(&config.Config{RateLimitPerMin: 10}, nil, nil)
	now := time.Now()
	for i := 0; i < maxRateWindowEntries; i++ {
		server.rateWindows[strconv.Itoa(i)] = rateWindow{started: now, count: 1}
	}
	handler := server.rateLimitMiddleware(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))
	request := httptest.NewRequest(http.MethodGet, "/private", nil)
	request.RemoteAddr = "198.51.100.200:12345"
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)

	if response.Code != http.StatusServiceUnavailable {
		t.Fatalf("new IP should be rejected when active limiter state is full, got %d", response.Code)
	}
	if len(server.rateWindows) != maxRateWindowEntries {
		t.Fatalf("rate limiter state should remain capped at %d entries, got %d", maxRateWindowEntries, len(server.rateWindows))
	}
}

func TestRateLimitMiddlewareReclaimsExpiredIPStateAtCapacity(t *testing.T) {
	server := New(&config.Config{RateLimitPerMin: 10}, nil, nil)
	expired := time.Now().Add(-2 * time.Minute)
	for i := 0; i < maxRateWindowEntries; i++ {
		server.rateWindows[strconv.Itoa(i)] = rateWindow{started: expired, count: 1}
	}
	handler := server.rateLimitMiddleware(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))
	request := httptest.NewRequest(http.MethodGet, "/private", nil)
	request.RemoteAddr = "198.51.100.201:12345"
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)

	if response.Code != http.StatusNoContent {
		t.Fatalf("expired state should be reclaimed for a new IP, got %d", response.Code)
	}
	if len(server.rateWindows) != 1 {
		t.Fatalf("expired entries should be reclaimed, leaving one active entry, got %d", len(server.rateWindows))
	}
}


func TestDecodeSingleJSONRejectsTrailingValuesAndGarbage(t *testing.T) {
	tests := []struct {
		name    string
		body    string
		wantErr bool
	}{
		{name: "single object", body: `{"amount":10}`},
		{name: "trailing whitespace", body: "{\"amount\":10} \n\t"},
		{name: "second JSON object", body: `{"amount":10}{"amount":20}`, wantErr: true},
		{name: "trailing scalar", body: `{"amount":10} true`, wantErr: true},
		{name: "trailing garbage", body: `{"amount":10} trailing`, wantErr: true},
		{name: "empty body", body: "", wantErr: true},
		{name: "truncated trailing value", body: `{"amount":10} {"x":`, wantErr: true},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			request := httptest.NewRequest(http.MethodPost, "/v1/banking/transfers", strings.NewReader(test.body))
			var decoded struct {
				Amount int64 `json:"amount"`
			}
			err := decodeSingleJSON(request, &decoded)
			if (err != nil) != test.wantErr {
				t.Fatalf("decodeSingleJSON() error = %v, wantErr %v", err, test.wantErr)
			}
			if !test.wantErr && decoded.Amount != 10 {
				t.Fatalf("decoded amount = %d, want 10", decoded.Amount)
			}
		})
	}
}


func TestDecodeSingleJSONRejectsDuplicateKeysAtEveryObjectDepth(t *testing.T) {
	for _, body := range []string{
		`{"amount":10,"amount":20}`,
		`{"outer":{"value":1,"value":2}}`,
		`{"items":[{"id":"a","id":"b"}]}`,
	} {
		t.Run(body, func(t *testing.T) {
			request := httptest.NewRequest(http.MethodPost, "/", strings.NewReader(body))
			var decoded map[string]interface{}
			if err := decodeSingleJSON(request, &decoded); err == nil {
				t.Fatal("duplicate object keys must be rejected")
			}
		})
	}
}

func TestDecodeSingleJSONBoundsNestingTokensAndBodyBytes(t *testing.T) {
	deep := strings.Repeat("[", maxJSONNestingDepth+1) + "0" + strings.Repeat("]", maxJSONNestingDepth+1)
	manyTokens := "[" + strings.Repeat("0,", maxJSONTokens+1) + "0]"
	oversized := strings.Repeat(" ", int(maxRequestBodyBytes)+1)
	for name, body := range map[string]string{
		"deep nesting": deep,
		"token count": manyTokens,
		"body bytes": oversized,
	} {
		t.Run(name, func(t *testing.T) {
			request := httptest.NewRequest(http.MethodPost, "/", strings.NewReader(body))
			var decoded interface{}
			if err := decodeSingleJSON(request, &decoded); err == nil {
				t.Fatal("over-budget JSON must be rejected")
			}
		})
	}
}


func TestDecodeSingleJSONRequiresAnObjectRoot(t *testing.T) {
	for _, body := range []string{"null", "[]", "true", "42", `"text"`} {
		t.Run(body, func(t *testing.T) {
			request := httptest.NewRequest(http.MethodPost, "/", strings.NewReader(body))
			var decoded map[string]interface{}
			if err := decodeSingleJSON(request, &decoded); err == nil {
				t.Fatal("non-object JSON root must be rejected")
			}
		})
	}
}


func TestDecodeSingleJSONRejectsInvalidUTF8(t *testing.T) {
	body := append([]byte(`{"name":"`), 0xff)
	body = append(body, []byte(`"}`)...)
	request := httptest.NewRequest(http.MethodPost, "/", strings.NewReader(string(body)))
	var decoded map[string]interface{}
	if err := decodeSingleJSON(request, &decoded); err == nil {
		t.Fatal("invalid UTF-8 must be rejected instead of normalized by encoding/json")
	}
}
