package api

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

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
