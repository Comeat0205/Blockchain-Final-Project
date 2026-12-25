package ledger

import (
	"encoding/json"
	"fmt"
	"reflect"
	"sort"
)

// State is a single Fabric transaction. Writes are committed atomically by the peer.
type State interface {
	GetState(string) ([]byte, error)
	PutState(string, []byte) error
	GetTxID() string
}
type head struct {
	Record Record
	Status string
}
type operation struct {
	Request Request
	Result  Write
}

func versionKey(k Key) string { return fmt.Sprintf("version:%s:%d", k.ID, k.Version) }
func eventKey(n int64) string { return fmt.Sprintf("event:%d", n) }
func read(s State, key string, out any) (bool, error) {
	b, e := s.GetState(key)
	if e != nil || b == nil {
		return false, e
	}
	return true, json.Unmarshal(b, out)
}
func save(s State, key string, v any) error {
	b, e := json.Marshal(v)
	if e != nil {
		return e
	}
	return s.PutState(key, b)
}
func Execute(s State, r Request) (any, error) {
	var rev int64
	if _, e := read(s, "revision", &rev); e != nil {
		return nil, e
	}
	if !r.IsWrite() {
		return query(s, r, rev)
	}
	opID := r.Publish.Op
	if r.Action == "revoke" {
		opID = r.Revoke.Op
	}
	opKey := "operation:" + opID
	var old operation
	if exists, e := read(s, opKey, &old); e != nil {
		return nil, e
	} else if exists {
		if !reflect.DeepEqual(old.Request, r) {
			return nil, Reused
		}
		return old.Result, nil
	}
	if rev >= Max {
		return nil, Conflict
	}
	rev++
	var current head
	key := "head:" + r.Target.ID
	found, e := read(s, key, &current)
	if e != nil {
		return nil, e
	}
	tx := s.GetTxID()
	var txID *string
	mode := "mock"
	if tx != "" {
		mode = "fabric"
		txID = &tx
	}
	ev := Event{Kind: r.Action, Revision: rev, Tx: txID}
	last := current.Record.Key.Version
	if r.Action == "revoke" {
		if !found || r.Target.Version > last {
			return nil, Missing
		}
		if last != r.Target.Version || current.Status != "active" {
			return nil, Conflict
		}
		current.Status = "revoked"
		ev.Reason = &r.Revoke.Reason
	} else {
		p := r.Publish
		if found != (p.Expected != nil) || found && *p.Expected != last {
			return nil, Conflict
		}
		for _, dep := range p.Dependencies {
			b, e := s.GetState(versionKey(dep))
			if e != nil {
				return nil, e
			}
			if b == nil {
				return nil, Missing
			}
		}
		if found {
			ev.Kind = "update"
			if current.Status == "active" {
				current.Status = "superseded"
				if e := save(s, versionKey(current.Record.Key), current); e != nil {
					return nil, e
				}
			}
		}
		current = head{Record{Key{r.Target.ID, last + 1}, p.Hash, p.Source, p.Expected, p.Dependencies, rev, txID}, "active"}
	}
	ev.Record = current.Record
	result := Write{mode, ev}
	for _, item := range []struct {
		k string
		v any
	}{
		{key, current}, {versionKey(current.Record.Key), current}, {"revision", rev}, {eventKey(rev), ev}, {opKey, operation{r, result}},
	} {
		if e := save(s, item.k, item.v); e != nil {
			return nil, e
		}
	}
	return result, nil
}

// Only append-only events at or before the pinned revision enter the view.
func query(s State, r Request, rev int64) (any, error) {
	if at := r.Resolve.At; at != nil {
		if *at > rev {
			return nil, Invalid
		}
		rev = *at
	}
	mode := "mock"
	if s.GetTxID() != "" {
		mode = "fabric"
	}
	h := History{Mode: mode}
	active := map[string]Record{}
	for n := int64(1); n <= rev; n++ {
		var ev Event
		if ok, e := read(s, eventKey(n), &ev); e != nil || !ok || ev.Revision != n {
			return nil, Unavailable
		}
		id := ev.Record.Key.ID
		if r.Action == "history" {
			if id == r.Target.ID {
				h.Events = append(h.Events, ev)
			}
		} else if ev.Kind == "revoke" {
			delete(active, id)
		} else {
			active[id] = ev.Record
		}
	}
	if r.Action == "history" {
		if len(h.Events) == 0 {
			return nil, Missing
		}
		return h, nil
	}
	out := Snapshot{mode, rev, make([]Record, 0, len(active))}
	for _, rec := range active {
		out.Records = append(out.Records, rec)
	}
	sort.Slice(out.Records, func(i, j int) bool { return out.Records[i].Key.ID < out.Records[j].Key.ID })
	return out, nil
}
