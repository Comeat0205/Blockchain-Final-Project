package gateway

import (
	"context"
	"errors"
	"github.com/hyperledger/fabric-gateway/pkg/client"
	gp "github.com/hyperledger/fabric-protos-go-apiv2/gateway"
	pb "github.com/hyperledger/fabric-protos-go-apiv2/peer"
	"google.golang.org/grpc/status"
	"strconv"
	"strings"
	"time"
	"tracerag/blockchain/ledger"
)

type Fabric struct{ Contract *client.Contract }

func failure(err error) error {
	for cause := err; cause != nil; cause = errors.Unwrap(cause) {
		switch cause.(type) {
		case *client.SubmitError, *client.CommitStatusError:
			return ledger.Unknown
		}
	}
	messages := []string{err.Error()}
	for _, d := range status.Convert(err).Details() {
		if detail, ok := d.(*gp.ErrorDetail); ok {
			messages = append(messages, detail.Message)
		}
	}
	for _, msg := range messages {
		for _, e := range []error{ledger.Invalid, ledger.Missing, ledger.Conflict, ledger.Reused} {
			if strings.HasSuffix(msg, e.Error()) {
				return e
			}
		}
	}
	return ledger.Unavailable
}
func (f Fabric) Call(ctx context.Context, r ledger.Request, body []byte) ([]byte, error) {
	args := client.WithArguments(r.Target.ID, strconv.FormatInt(r.Target.Version, 10), string(body))
	if !r.IsWrite() {
		ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
		defer cancel()
		data, e := f.Contract.EvaluateWithContext(ctx, r.Action, args)
		if e != nil {
			return nil, failure(e)
		}
		return data, nil
	}
	ctx, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	for attempt := 0; attempt < 3; attempt++ {
		data, e := f.Contract.SubmitWithContext(ctx, r.Action, args)
		if e == nil {
			return data, nil
		}
		ce, ok := e.(*client.CommitError)
		if !ok || ce.Code != pb.TxValidationCode_MVCC_READ_CONFLICT {
			return nil, failure(e)
		}
		// Re-endorse against the committed head, checking operation ID before version.
	}
	return nil, ledger.Conflict
}
