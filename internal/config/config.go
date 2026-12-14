package config

import (
	"fmt"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"
)

type Config struct {
	Host                string
	Port                int
	DBURL               string
	JWTSecret           string
	JWTIssuer           string
	JWTAudience         string
	Environment         string
	AllowedOrigins      []string
	TLSCertFile         string
	TLSKeyFile          string
	TrustProxyTLS       bool
	RateLimitPerMin     int
	FraudBlockThreshold float64
	FraudReviewThreshold float64
	KeyRotationDays     int
	AuditRetentionDays  int
}

func Load() (*Config, error) {
	port, err := strconv.Atoi(getEnv("BANK_PORT", "8080"))
	if err != nil || port < 1 || port > 65535 {
		return nil, fmt.Errorf("BANK_PORT must be between 1 and 65535")
	}
	rateLimit, err := strconv.Atoi(getEnv("BANK_RATE_LIMIT", "120"))
	if err != nil || rateLimit < 1 {
		return nil, fmt.Errorf("BANK_RATE_LIMIT must be a positive integer")
	}
	blockThreshold, err := strconv.ParseFloat(getEnv("BANK_FRAUD_BLOCK_THRESHOLD", "0.8"), 64)
	if err != nil || blockThreshold <= 0 || blockThreshold > 1 {
		return nil, fmt.Errorf("BANK_FRAUD_BLOCK_THRESHOLD must be in (0,1]")
	}
	reviewThreshold, err := strconv.ParseFloat(getEnv("BANK_FRAUD_REVIEW_THRESHOLD", "0.5"), 64)
	if err != nil || reviewThreshold < 0 || reviewThreshold >= blockThreshold {
		return nil, fmt.Errorf("BANK_FRAUD_REVIEW_THRESHOLD must be >= 0 and below block threshold")
	}
	keyRotation, _ := strconv.Atoi(getEnv("BANK_KEY_ROTATION_DAYS", "90"))
	auditRetention, _ := strconv.Atoi(getEnv("BANK_AUDIT_RETENTION_DAYS", "2555"))

	environment := strings.ToLower(getEnv("BANK_ENV", "development"))
	dbURL := getEnv("BANK_DB_URL", "postgres://localhost:5432/banking?sslmode=disable")
	jwtSecret := getEnv("BANK_JWT_SECRET", getEnv("VERIDIAN_JWT_SECRET", "dev-jwt-secret"))
	tlsCert := getEnv("BANK_TLS_CERT_FILE", "")
	tlsKey := getEnv("BANK_TLS_KEY_FILE", "")
	trustProxyTLS := strings.EqualFold(getEnv("BANK_TRUST_PROXY_TLS", "false"), "true")
	if (tlsCert == "") != (tlsKey == "") {
		return nil, fmt.Errorf("BANK_TLS_CERT_FILE and BANK_TLS_KEY_FILE must be configured together")
	}
	if environment == "production" {
		return nil, fmt.Errorf("production startup is disabled: the legacy Go banking server uses in-memory account and ledger state; use the separately validated persistent banking entrypoint")
	}
	if environment == "production" {
		if len(jwtSecret) < 32 || jwtSecret == "dev-jwt-secret" {
			return nil, fmt.Errorf("BANK_JWT_SECRET must be a unique secret of at least 32 bytes in production")
		}
		if !hasVerifiedPostgresTLS(dbURL) {
			return nil, fmt.Errorf("BANK_DB_URL must use sslmode=verify-full for CA and hostname validation")
		}
		if tlsCert == "" && !trustProxyTLS {
			return nil, fmt.Errorf("configure BANK_TLS_CERT_FILE/BANK_TLS_KEY_FILE or explicitly trust a TLS-terminating proxy")
		}
	}

	origins := []string{}
	for _, origin := range strings.Split(getEnv("BANK_ALLOWED_ORIGINS", "http://localhost:3000"), ",") {
		if trimmed := strings.TrimSpace(origin); trimmed != "" {
			origins = append(origins, trimmed)
		}
	}

	return &Config{
		Host: getEnv("BANK_HOST", "0.0.0.0"),
		Port: port,
		DBURL: dbURL,
		JWTSecret: jwtSecret,
		JWTIssuer: getEnv("BANK_JWT_ISSUER", getEnv("VERIDIAN_JWT_ISSUER", "veridian")),
		JWTAudience: getEnv("BANK_JWT_AUDIENCE", getEnv("VERIDIAN_JWT_AUDIENCE", "veridian-api")),
		Environment: environment,
		AllowedOrigins: origins,
		TLSCertFile: tlsCert,
		TLSKeyFile: tlsKey,
		TrustProxyTLS: trustProxyTLS,
		RateLimitPerMin: rateLimit,
		FraudBlockThreshold: blockThreshold,
		FraudReviewThreshold: reviewThreshold,
		KeyRotationDays: keyRotation,
		AuditRetentionDays: auditRetention,
	}, nil
}

func (c *Config) Addr() string {
	return c.Host + ":" + strconv.Itoa(c.Port)
}

func getEnv(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

func (c *Config) SessionTimeout() time.Duration {
	return 30 * time.Minute
}

func (c *Config) IdleTimeout() time.Duration {
	return 15 * time.Minute
}

func (c *Config) MaxConcurrentSessions() int {
	return 3
}


func hasVerifiedPostgresTLS(databaseURL string) bool {
	parsed, err := url.Parse(databaseURL)
	if err != nil {
		return false
	}
	modes := parsed.Query()["sslmode"]
	return len(modes) == 1 && strings.EqualFold(strings.TrimSpace(modes[0]), "verify-full")
}
