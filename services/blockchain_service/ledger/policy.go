package ledger

import (
	"errors"
	"sort"
	"strings"

	"github.com/hyperledger/fabric-chaincode-go/v2/pkg/statebased"
)

var Forbidden = errors.New("FORBIDDEN")
var groups = []string{"Org1MSP", "Org2MSP", "Org3MSP"}

type Policy struct {
	Owner    string   `json:"owner_msp"`
	Required []string `json:"required_endorsers"`
}

type validationState interface {
	State
	SetStateValidationParameter(string, []byte) error
}

func policyFor(s State, id string) (Policy, error) {
	var p Policy
	ok, e := read(s, "policy:"+id, &p)
	if e != nil {
		return p, e
	}
	if !ok {
		return p, Missing
	}
	return p, nil
}

func validMSP(org string) bool {
	for _, known := range groups {
		if known == org {
			return true
		}
	}
	return false
}

// The caller supplies only the requested peer set. Actor comes from the signed proposal.
func (r *Request) Bind(actor, requested string) error {
	if !validMSP(actor) {
		return Forbidden
	}
	r.Actor = actor
	if requested == "" {
		return nil
	}
	if r.Action != "publish" || r.Publish.Expected != nil {
		return Invalid
	}
	orgs := strings.Split(requested, ",")
	sort.Strings(orgs)
	ownerIncluded := false
	for i, org := range orgs {
		if !validMSP(org) || i > 0 && orgs[i-1] == org {
			return Invalid
		}
		if org == actor {
			ownerIncluded = true
		}
	}
	if !ownerIncluded {
		return Forbidden
	}
	if len(orgs) > 1 {
		r.Endorsers = strings.Join(orgs, ",")
	}
	return nil
}

func endorsement(orgs []string) ([]byte, error) {
	ep, e := statebased.NewStateEP(nil)
	if e != nil {
		return nil, e
	}
	if e = ep.AddOrgs(statebased.RoleTypePeer, orgs...); e != nil {
		return nil, e
	}
	return ep.Policy()
}

// Validation parameters apply only to subsequent writes. Seed all seven
// nonempty sets before accepting publications on a fresh consortium ledger.
func Bootstrap(s validationState) error {
	for mask := 1; mask < 1<<len(groups); mask++ {
		var orgs []string
		for i, org := range groups {
			if mask&(1<<i) != 0 {
				orgs = append(orgs, org)
			}
		}
		key := "guard:" + strings.Join(orgs, ",")
		b, e := s.GetState(key)
		if e != nil {
			return e
		}
		if b != nil {
			continue
		}
		policy, e := endorsement(orgs)
		if e != nil {
			return e
		}
		if e = s.PutState(key, []byte("ready")); e != nil {
			return e
		}
		if e = s.SetStateValidationParameter(key, policy); e != nil {
			return e
		}
	}
	return nil
}

func authorize(s State, r Request, found bool) error {
	id := r.Target.ID
	if found {
		p, e := policyFor(s, id)
		if e != nil || p.Owner != r.Actor {
			return Forbidden
		}
		return nil
	}
	if r.Action == "revoke" {
		return Missing
	}
	vs, ok := s.(validationState)
	if !ok {
		return Unavailable
	}
	required := r.Endorsers
	if required == "" {
		required = r.Actor
	}
	guard := "guard:" + required
	b, e := s.GetState(guard)
	if e != nil || string(b) != "ready" {
		return Unavailable
	}
	// Force the pre-existing AND policy into this transaction's write set.
	if e = s.PutState(guard, b); e != nil {
		return e
	}
	p := Policy{r.Actor, strings.Split(required, ",")}
	policy, e := endorsement(p.Required)
	if e != nil {
		return e
	}
	if e = save(s, "policy:"+id, p); e != nil {
		return e
	}
	return vs.SetStateValidationParameter("head:"+id, policy)
}
