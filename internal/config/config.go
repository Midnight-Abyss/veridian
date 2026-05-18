package config

import (
	"os"
	"strconv"
	"time"
)

type Config struct {
	Host            string
	Port            int
	DBURL           string
	JWTSecret       string
	RateLimitPerMin int
	FraudBlockThreshold float64
	FraudReviewThreshold float64
	KeyRotationDays int
	AuditRetentionDays int
}

func Load() (*Config, error) {
	port, _ := strconv.Atoi(getEnv("BANK_PORT", "8080"))
	rateLimit, _ := strconv.Atoi(getEnv("BANK_RATE_LIMIT", "120"))
	blockThreshold, _ := strconv.ParseFloat(getEnv("BANK_FRAUD_BLOCK_THRESHOLD", "0.8"), 64)
	reviewThreshold, _ := strconv.ParseFloat(getEnv("BANK_FRAUD_REVIEW_THRESHOLD", "0.5"), 64)
	keyRotation, _ := strconv.Atoi(getEnv("BANK_KEY_ROTATION_DAYS", "90"))
	auditRetention, _ := strconv.Atoi(getEnv("BANK_AUDIT_RETENTION_DAYS", "2555"))

	return &Config{
		Host:               getEnv("BANK_HOST", "0.0.0.0"),
		Port:               port,
		DBURL:              getEnv("BANK_DB_URL", "postgres://localhost:5432/banking?sslmode=disable"),
		JWTSecret:          getEnv("BANK_JWT_SECRET", "dev-jwt-secret-change-in-production"),
		RateLimitPerMin:    rateLimit,
		FraudBlockThreshold: blockThreshold,
		FraudReviewThreshold: reviewThreshold,
		KeyRotationDays:    keyRotation,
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
