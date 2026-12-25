// Package gateway owns the HTTP application adapter for Fabric.
package gateway

import "net/http"

// NewHandler is the entry point for the HTTP gateway. D wires the Fabric client
// and registers the routes defined in contracts/gateway.openapi.json here.
func NewHandler() http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusNotImplemented)
		_, _ = w.Write([]byte(`{"code":"NOT_IMPLEMENTED","message":"Fabric gateway skeleton"}`))
	})
}
