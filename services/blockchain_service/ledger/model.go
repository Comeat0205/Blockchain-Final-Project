package ledger

import (
	"bytes"
	"encoding/json"
	"errors"
	"net/url"
	"regexp"
	"sort"
	"unicode/utf8"
)

const Max = 9007199254740991

var (
	Invalid     = errors.New("INVALID_REQUEST")
	Missing     = errors.New("NOT_FOUND")
	Conflict    = errors.New("VERSION_CONFLICT")
	Reused      = errors.New("OPERATION_CONFLICT")
	Unknown     = errors.New("COMMIT_UNKNOWN")
	Unavailable = errors.New("DEPENDENCY_UNAVAILABLE")
	doc         = regexp.MustCompile("^[A-Za-z0-9_-]{1,64}$")
	op          = regexp.MustCompile("^[A-Za-z0-9_-]{1,128}$")
	digest      = regexp.MustCompile("^[0-9a-f]{64}$")
)

type Key struct {
	ID      string `json:"doc_id"`
	Version int64  `json:"version"`
}
type Source struct {
	Title string  `json:"title"`
	URI   *string `json:"uri"`
}
type Publish struct {
	Op           string `json:"operation_id"`
	Expected     *int64 `json:"expected_version"`
	Hash         string `json:"content_hash"`
	Source       Source `json:"source"`
	Dependencies []Key  `json:"depends_on"`
}
type Revoke struct {
	Op     string `json:"operation_id"`
	Reason string `json:"reason"`
}
type Resolve struct {
	At *int64 `json:"as_of_revision"`
}
type Record struct {
	Key          Key     `json:"key"`
	Hash         string  `json:"content_hash"`
	Source       Source  `json:"source"`
	Previous     *int64  `json:"previous_version"`
	Dependencies []Key   `json:"depends_on"`
	Revision     int64   `json:"published_revision"`
	Tx           *string `json:"publication_tx_id"`
}
type Event struct {
	Kind     string  `json:"kind"`
	Revision int64   `json:"revision"`
	Record   Record  `json:"record"`
	Tx       *string `json:"tx_id"`
	Reason   *string `json:"reason"`
}
type Write struct {
	Mode  string `json:"mode"`
	Event Event  `json:"event"`
}
type History struct {
	Mode   string  `json:"mode"`
	Events []Event `json:"events"`
}
type Snapshot struct {
	Mode     string   `json:"mode"`
	Revision int64    `json:"ledger_revision"`
	Records  []Record `json:"records"`
}
type Request struct {
	Actor     string
	Endorsers string
	Action    string
	Target    Key
	Publish   Publish
	Revoke    Revoke
	Resolve   Resolve
}

func validVersion(v int64) bool { return v > 0 && v <= Max }
func (k Key) valid() bool       { return doc.MatchString(k.ID) && validVersion(k.Version) }
func (r Request) IsWrite() bool { return r.Action == "publish" || r.Action == "revoke" }

// Compare the JSON shape with the typed form to enforce required nullable
// fields and exact casing, including nested objects.
func decode(b []byte, v any) bool {
	if !utf8.Valid(b) || json.Unmarshal(b, v) != nil {
		return false
	}
	typed, _ := json.Marshal(v)
	var raw any
	d := json.NewDecoder(bytes.NewReader(b))
	d.UseNumber()
	if d.Decode(&raw) != nil {
		return false
	}
	actual, _ := json.Marshal(raw)
	d = json.NewDecoder(bytes.NewReader(typed))
	d.UseNumber()
	if d.Decode(&raw) != nil {
		return false
	}
	canonical, _ := json.Marshal(raw)
	return bytes.Equal(actual, canonical)
}
func Parse(action, id string, version int64, b []byte) (Request, error) {
	r := Request{Action: action, Target: Key{id, version}}
	if action != "resolve" && !doc.MatchString(id) || action != "revoke" && version != 0 {
		return r, Invalid
	}
	switch action {
	case "history", "policy":
		if len(b) != 0 {
			return r, Invalid
		}
	case "resolve":
		if id != "" || !decode(b, &r.Resolve) || r.Resolve.At != nil && (*r.Resolve.At < 0 || *r.Resolve.At > Max) {
			return r, Invalid
		}
	case "revoke":
		if !r.Target.valid() || !decode(b, &r.Revoke) || !op.MatchString(r.Revoke.Op) || r.Revoke.Reason == "" || utf8.RuneCountInString(r.Revoke.Reason) > 1000 {
			return r, Invalid
		}
	case "publish":
		p := &r.Publish
		if !decode(b, p) || !op.MatchString(p.Op) || !digest.MatchString(p.Hash) || p.Expected != nil && !validVersion(*p.Expected) || p.Dependencies == nil || len(p.Dependencies) > 100 || p.Source.Title == "" || utf8.RuneCountInString(p.Source.Title) > 256 {
			return r, Invalid
		}
		if s := p.Source.URI; s != nil {
			u, e := url.Parse(*s)
			if e != nil || !u.IsAbs() || utf8.RuneCountInString(*s) > 2048 {
				return r, Invalid
			}
		}
		deps := p.Dependencies
		sort.Slice(deps, func(i, j int) bool {
			if deps[i].ID == deps[j].ID {
				return deps[i].Version < deps[j].Version
			}
			return deps[i].ID < deps[j].ID
		})
		for i, k := range deps {
			if !k.valid() || i > 0 && k == deps[i-1] {
				return r, Invalid
			}
		}
	default:
		return r, Invalid
	}
	return r, nil
}
