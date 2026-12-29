package ledger

import (
	"fmt"
	"sort"
)

// Limit read amplification on small course ledgers. Legacy event-only
// histories still work until the next write builds their index.
const interval int64 = 32

func checkpointKey(n int64) string { return fmt.Sprintf("checkpoint:%d", n) }

type historyIndex struct {
	Last  int64
	Count int64
}

func previousKey(n int64) string { return fmt.Sprintf("previous:%d", n) }

func updateIndexes(s State, ev Event, existed bool) error {
	id := ev.Record.Key.ID
	key := "history:" + id
	var idx historyIndex
	ok, e := read(s, key, &idx)
	if e != nil {
		return e
	}
	if !ok && existed {
		// Upgrade a pre-index ledger lazily, retaining every historical event.
		old, e := replay(s, Request{Action: "history", Target: Key{ID: id}}, ev.Revision-1, "", false)
		if e != nil {
			return e
		}
		for _, item := range old.(History).Events {
			if e := save(s, previousKey(item.Revision), idx.Last); e != nil {
				return e
			}
			idx = historyIndex{item.Revision, idx.Count + 1}
		}
	}
	if e := save(s, previousKey(ev.Revision), idx.Last); e != nil {
		return e
	}
	if e := save(s, key, historyIndex{ev.Revision, idx.Count + 1}); e != nil {
		return e
	}
	if ev.Revision%interval != 0 {
		return nil
	}
	// Fabric GetState cannot see pending writes. Fold the new event explicitly.
	v, e := query(s, Request{Action: "resolve"}, ev.Revision-1)
	if e != nil {
		return e
	}
	cp := v.(Snapshot)
	cp.Revision = ev.Revision
	i := sort.Search(len(cp.Records), func(i int) bool { return cp.Records[i].Key.ID >= id })
	present := i < len(cp.Records) && cp.Records[i].Key.ID == id
	if ev.Kind == "revoke" {
		if !present {
			return Unavailable
		}
		cp.Records = append(cp.Records[:i], cp.Records[i+1:]...)
	} else if present {
		cp.Records[i] = ev.Record
	} else {
		cp.Records = append(cp.Records, Record{})
		copy(cp.Records[i+1:], cp.Records[i:])
		cp.Records[i] = ev.Record
	}
	return save(s, checkpointKey(cp.Revision), cp)
}

func indexedHistory(s State, mode, id string, idx historyIndex, rev int64) (History, error) {
	h := History{Mode: mode}
	if idx.Count < 1 || idx.Count > rev {
		return h, Unavailable
	}
	for n := idx.Last; n != 0; {
		var ev Event
		var prev int64
		if ok, e := read(s, eventKey(n), &ev); !ok || e != nil || ev.Record.Key.ID != id || ev.Revision != n || n > rev {
			return h, Unavailable
		}
		if ok, e := read(s, previousKey(n), &prev); !ok || e != nil || prev >= n || prev < 0 {
			return h, Unavailable
		}
		h.Events = append(h.Events, ev)
		n = prev
	}
	if int64(len(h.Events)) != idx.Count {
		return h, Unavailable
	}
	for i, j := 0, len(h.Events)-1; i < j; i, j = i+1, j-1 {
		h.Events[i], h.Events[j] = h.Events[j], h.Events[i]
	}
	return h, nil
}
