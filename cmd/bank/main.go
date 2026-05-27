package main

import (
	"log"

	"deus-oculus-bank/cmd/bank/server"
	"deus-oculus-bank/internal/config"
)

func main() {
	cfg, err := config.Load()
	if err != nil {
		log.Fatalf("Failed to load config: %v", err)
	}

	srv := server.New(cfg)
	if err := srv.Run(); err != nil {
		log.Fatalf("Server failed: %v", err)
	}
}
