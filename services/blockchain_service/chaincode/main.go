package main

import (
	"encoding/json"
	"github.com/hyperledger/fabric-chaincode-go/v2/pkg/cid"
	"github.com/hyperledger/fabric-chaincode-go/v2/shim"
	pb "github.com/hyperledger/fabric-protos-go-apiv2/peer"
	"log"
	"os"
	"strconv"
	"tracerag/blockchain/ledger"
)

type contract struct{}

func (contract) Init(shim.ChaincodeStubInterface) *pb.Response { return shim.Success(nil) }
func (contract) Invoke(s shim.ChaincodeStubInterface) *pb.Response {
	f, a := s.GetFunctionAndParameters()
	multi := os.Getenv("TRACERAG_MULTI") == "1"
	if multi && f == "Bootstrap" {
		if e := ledger.Bootstrap(s); e != nil {
			return shim.Error(e.Error())
		}
		return shim.Success(nil)
	}
	if len(a) != 3 && !(multi && len(a) == 4) {
		return shim.Error(ledger.Invalid.Error())
	}
	v, e := strconv.ParseInt(a[1], 10, 64)
	if e != nil {
		return shim.Error(ledger.Invalid.Error())
	}
	req, e := ledger.Parse(f, a[0], v, []byte(a[2]))
	if e != nil {
		return shim.Error(e.Error())
	}
	if multi && req.IsWrite() {
		actor, err := cid.GetMSPID(s)
		if err != nil {
			return shim.Error(ledger.Forbidden.Error())
		}
		requested := ""
		if len(a) == 4 {
			requested = a[3]
		}
		if err = req.Bind(actor, requested); err != nil {
			return shim.Error(err.Error())
		}
	}
	out, e := ledger.Execute(s, req)
	if e != nil {
		return shim.Error(e.Error())
	}
	data, e := json.Marshal(out)
	if e != nil {
		return shim.Error(ledger.Unavailable.Error())
	}
	return shim.Success(data)
}
func main() {
	if id := os.Getenv("CHAINCODE_ID"); id != "" {
		server := shim.ChaincodeServer{CCID: id, Address: ":9999", CC: contract{}, TLSProps: shim.TLSProperties{Disabled: true}}
		log.Fatal(server.Start())
	}
	log.Fatal(shim.Start(contract{}))
}
