package gateway

import (
	"context"
	"github.com/hyperledger/fabric-gateway/pkg/client"
	"net/http/httptest"
	"strings"
	"testing"
	"tracerag/blockchain/ledger"
)

type failing struct{ err error }

func (f failing) Call(context.Context, ledger.Request, []byte) ([]byte, error) { return nil, f.err }
func TestFailures(t *testing.T) {
	for _, e := range []error{failure(&client.CommitStatusError{}), failure(&client.SubmitError{}), ledger.Unavailable} {
		req := httptest.NewRequest("POST", "/internal/v1/documents/doc/versions/1/revoke", strings.NewReader(`{"operation_id":"op","reason":"withdrawn"}`))
		req.Header.Set("Authorization", "Bearer test")
		w := httptest.NewRecorder()
		NewHandler("test", failing{e}).ServeHTTP(w, req)
		if w.Code != 503 || !strings.Contains(w.Body.String(), e.Error()) {
			t.Fatal(w.Body.String())
		}
	}
	if failure(&client.CommitStatusError{}) != ledger.Unknown || failure(&client.SubmitError{}) != ledger.Unknown {
		t.Fatal("lost uncertain commit")
	}
}

type unicodeBackend struct{}

func (unicodeBackend) Call(context.Context, ledger.Request, []byte) ([]byte, error) {
	return []byte(`{"title":"中文联调公告"}`), nil
}

func TestUTF8Response(t *testing.T) {
	req := httptest.NewRequest("GET", "/internal/v1/documents/doc/history", nil)
	req.Header.Set("Authorization", "Bearer test")
	w := httptest.NewRecorder()
	NewHandler("test", unicodeBackend{}).ServeHTTP(w, req)
	if w.Header().Get("Content-Type") != "application/json; charset=utf-8" || !strings.Contains(w.Body.String(), "中文联调公告") {
		t.Fatal(w.Header(), w.Body.String())
	}
}
