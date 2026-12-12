package config

import "testing"

func setProductionEnv(t *testing.T) {
	t.Helper()
	t.Setenv("BANK_ENV", "production")
	t.Setenv("BANK_PORT", "8080")
	t.Setenv("BANK_RATE_LIMIT", "120")
	t.Setenv("BANK_FRAUD_BLOCK_THRESHOLD", "0.8")
	t.Setenv("BANK_FRAUD_REVIEW_THRESHOLD", "0.5")
	t.Setenv("BANK_DB_URL", "postgres://user:pass@db.example/banking?sslmode=require")
	t.Setenv("BANK_TLS_CERT_FILE", "")
	t.Setenv("BANK_TLS_KEY_FILE", "")
	t.Setenv("BANK_TRUST_PROXY_TLS", "true")
	t.Setenv("VERIDIAN_JWT_SECRET", "")
}

func TestProductionConfigRejectsWeakJWTSecret(t *testing.T) {
	setProductionEnv(t)
	t.Setenv("BANK_JWT_SECRET", "weak")
	if _, err := Load(); err == nil {
		t.Fatal("expected weak production JWT secret to be rejected")
	}
}

func TestProductionConfigRequiresDatabaseTLS(t *testing.T) {
	setProductionEnv(t)
	t.Setenv("BANK_JWT_SECRET", "a-unique-production-secret-with-more-than-32-bytes")
	t.Setenv("BANK_DB_URL", "postgres://user:pass@db.example/banking?sslmode=disable")
	if _, err := Load(); err == nil {
		t.Fatal("expected production database without TLS to be rejected")
	}
}

func TestProductionConfigRequiresTLSOrTrustedProxy(t *testing.T) {
	setProductionEnv(t)
	t.Setenv("BANK_JWT_SECRET", "a-unique-production-secret-with-more-than-32-bytes")
	t.Setenv("BANK_TRUST_PROXY_TLS", "false")
	if _, err := Load(); err == nil {
		t.Fatal("expected missing TLS configuration to be rejected")
	}
}

func TestProductionConfigAcceptsExplicitTrustedProxy(t *testing.T) {
	setProductionEnv(t)
	t.Setenv("BANK_JWT_SECRET", "a-unique-production-secret-with-more-than-32-bytes")
	cfg, err := Load()
	if err != nil {
		t.Fatalf("expected valid production configuration, got %v", err)
	}
	if !cfg.TrustProxyTLS {
		t.Fatal("expected trusted proxy TLS setting")
	}
}
