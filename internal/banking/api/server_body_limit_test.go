package api

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestRequestBodyLimitMiddlewareBoundsPayloads(t *testing.T) {
	handler := requestBodyLimitMiddleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, err := io.ReadAll(r.Body)
		if err != nil {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		w.WriteHeader(http.StatusNoContent)
	}))

	tooLarge := httptest.NewRequest(http.MethodPost, "/", strings.NewReader(strings.Repeat("x", int(maxRequestBodyBytes)+1)))
	tooLargeResponse := httptest.NewRecorder()
	handler.ServeHTTP(tooLargeResponse, tooLarge)
	if tooLargeResponse.Code != http.StatusBadRequest {
		t.Fatalf("oversized payload should be rejected by the handler, got %d", tooLargeResponse.Code)
	}

	bounded := httptest.NewRequest(http.MethodPost, "/", strings.NewReader("small"))
	boundedResponse := httptest.NewRecorder()
	handler.ServeHTTP(boundedResponse, bounded)
	if boundedResponse.Code != http.StatusNoContent {
		t.Fatalf("small payload should pass, got %d", boundedResponse.Code)
	}
}
