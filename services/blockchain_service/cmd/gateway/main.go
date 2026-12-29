package main

import (
	"crypto/x509"
	"github.com/hyperledger/fabric-gateway/pkg/client"
	"github.com/hyperledger/fabric-gateway/pkg/identity"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"log"
	"net/http"
	"os"
	"time"
	"tracerag/blockchain/gateway"
)

func required(name string) string {
	v := os.Getenv(name)
	if v == "" {
		log.Fatal("missing ", name)
	}
	return v
}
func must[T any](v T, e error) T {
	if e != nil {
		log.Fatal(e)
	}
	return v
}
func read(name string) []byte { return must(os.ReadFile(required(name))) }
func main() {
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(read("FABRIC_TLS_CERT_PATH")) {
		log.Fatal("invalid peer CA")
	}
	conn := must(grpc.NewClient(required("FABRIC_PEER_ENDPOINT"), grpc.WithTransportCredentials(credentials.NewClientTLSFromCert(roots, os.Getenv("FABRIC_TLS_SERVER_NAME")))))
	defer conn.Close()
	id := must(identity.NewX509Identity(required("FABRIC_MSP_ID"), must(identity.CertificateFromPEM(read("FABRIC_CERT_PATH")))))
	sign := must(identity.NewPrivateKeySign(must(identity.PrivateKeyFromPEM(read("FABRIC_KEY_PATH")))))
	gw := must(client.Connect(id, client.WithSign(sign), client.WithClientConnection(conn)))
	defer gw.Close()
	c := gw.GetNetwork(required("FABRIC_CHANNEL")).GetContract(required("FABRIC_CHAINCODE"))
	addr := os.Getenv("TRACERAG_LISTEN")
	if addr == "" {
		addr = "127.0.0.1:8081"
	}
	adapter := gateway.Fabric{Contract: c, Writes: make(chan struct{}, 1)}
	if os.Getenv("TRACERAG_MULTI") == "1" {
		adapter.MSP = required("FABRIC_MSP_ID")
	}
	server := http.Server{Addr: addr, Handler: gateway.NewHandler(required("TRACERAG_GATEWAY_TOKEN"), adapter), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 55 * time.Second}
	log.Println("Fabric gateway listening on", addr)
	if e := server.ListenAndServe(); e != nil {
		log.Print(e)
	}
}
