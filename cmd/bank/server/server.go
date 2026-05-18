package server

import (
	"log"
	"net/http"
	"strconv"

	"deus-oculus-bank/internal/banking/api"
	"deus-oculus-bank/internal/banking/ledger"
	"deus-oculus-bank/internal/banking/service"
	"deus-oculus-bank/internal/config"
)

type Server struct {
	cfg    *config.Config
	apiSrv *api.Server
}

func New(cfg *config.Config) *Server {
	accSvc := service.NewAccountService()
	ldgr := ledger.NewLedger()
	txSvc := service.NewTransactionService(accSvc, ldgr)

	return &Server{
		cfg:    cfg,
		apiSrv: api.New(cfg, accSvc, txSvc),
	}
}

func (s *Server) Run() error {
	log.Printf("Starting banking server on %s", s.cfg.Addr())
	log.Printf("Health check: http://%s/v1/banking/health", s.cfg.Addr())
	return s.apiSrv.Run()
}

func (s *Server) HealthCheck() error {
	resp, err := http.Get("http://" + s.cfg.Addr() + "/v1/banking/health")
	if err != nil {
		return err
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return &httpError{code: resp.StatusCode}
	}
	return nil
}

type httpError struct {
	code int
}

func (e *httpError) Error() string {
	return "unexpected status code: " + strconv.Itoa(e.code)
}
