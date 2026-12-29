package gateway

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"io"
	"net/http"
	"strconv"
	"tracerag/blockchain/ledger"
)

type Backend interface {
	Call(context.Context, ledger.Request, []byte) ([]byte, error)
}

func fail(w http.ResponseWriter, e error) {
	code := http.StatusServiceUnavailable
	switch e {
	case ledger.Forbidden:
		code = 403
	case ledger.Invalid:
		code = 400
	case ledger.Missing:
		code = 404
	case ledger.Conflict, ledger.Reused:
		code = 409
	case ledger.Unknown:
	default:
		e = ledger.Unavailable
	}
	w.WriteHeader(code)
	json.NewEncoder(w).Encode(map[string]string{"code": e.Error(), "message": e.Error()})
}
func NewHandler(token string, backend Backend) http.Handler {
	mux := http.NewServeMux()
	handle := func(action string) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			var version int64
			if action == "revoke" {
				raw := r.PathValue("version")
				v, e := strconv.ParseInt(raw, 10, 64)
				if e != nil || strconv.FormatInt(v, 10) != raw {
					fail(w, ledger.Invalid)
					return
				}
				version = v
			}
			b, e := io.ReadAll(http.MaxBytesReader(w, r.Body, 128<<10))
			if e != nil {
				fail(w, ledger.Invalid)
				return
			}
			req, e := ledger.Parse(action, r.PathValue("doc_id"), version, b)
			if e != nil {
				fail(w, e)
				return
			}
			if values := r.Header.Values("X-Trace-Endorsers"); len(values) > 0 {
				if len(values) != 1 || values[0] == "" || action != "publish" {
					fail(w, ledger.Invalid)
					return
				}
				req.Endorsers = values[0]
			}
			result, e := backend.Call(r.Context(), req, b)
			if e != nil {
				fail(w, e)
				return
			}
			if action == "publish" {
				w.WriteHeader(201)
			}
			w.Write(result)
		}
	}
	const root = "/internal/v1/documents/{doc_id}/"
	mux.HandleFunc("POST "+root+"versions", handle("publish"))
	mux.HandleFunc("POST "+root+"versions/{version}/revoke", handle("revoke"))
	mux.HandleFunc("GET "+root+"policy", handle("policy"))
	mux.HandleFunc("GET "+root+"history", handle("history"))
	mux.HandleFunc("POST /internal/v1/versions/resolve", handle("resolve"))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		if token == "" || subtle.ConstantTimeCompare([]byte(r.Header.Get("Authorization")), []byte("Bearer "+token)) != 1 {
			w.WriteHeader(401)
			io.WriteString(w, `{"code":"UNAUTHORIZED","message":"Bearer token required"}`)
			return
		}
		mux.ServeHTTP(w, r)
	})
}
