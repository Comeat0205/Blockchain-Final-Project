package ledger

import (
	"encoding/json"
	"os"
	"reflect"
	"strings"
	"testing"
)

type memory map[string][]byte

func (m memory) GetState(k string) ([]byte, error) { return m[k], nil }
func (m memory) PutState(k string, v []byte) error { m[k] = v; return nil }
func (m memory) GetTxID() string                   { return "" }

func (m memory) run(t *testing.T, action, id string, version int64, body any) any {
	t.Helper()
	var b []byte
	if body != nil {
		b, _ = json.Marshal(body)
	}
	r, err := Parse(action, id, version, b)
	if err != nil {
		t.Fatal(err)
	}
	out, err := Execute(m, r)
	if err != nil {
		t.Fatal(err)
	}
	return out
}
func TestSnapshots(t *testing.T) {
	data, err := os.ReadFile("../tests/snapshots.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct{ Snapshots []Snapshot }
	if err = json.Unmarshal(data, &fixture); err != nil {
		t.Fatal(err)
	}
	m := memory{}
	for i := 1; i <= 2; i++ {
		rec := fixture.Snapshots[i].Records[0]
		m.run(t, "publish", rec.Key.ID, 0, Publish{Op: rec.Hash, Hash: rec.Hash, Expected: rec.Previous, Source: rec.Source, Dependencies: rec.Dependencies})
	}
	m.run(t, "revoke", "course-notice", 2, Revoke{"withdraw", "withdrawn"})
	for _, want := range fixture.Snapshots {
		got := m.run(t, "resolve", "", 0, Resolve{&want.Revision})
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("got %+v want %+v", got, want)
		}
	}
}
func TestDependenciesAndReplay(t *testing.T) {
	m := memory{}
	p := Publish{Source: Source{Title: "ref"}, Hash: strings.Repeat("1", 64), Dependencies: []Key{}}
	for _, id := range []string{"b", "a"} {
		p.Op = id
		m.run(t, "publish", id, 0, p)
	}
	p.Op = "downstream"
	p.Dependencies = []Key{{"b", 1}, {"a", 1}}
	first := m.run(t, "publish", "c", 0, p)
	m.run(t, "revoke", "a", 1, Revoke{"withdraw", "withdrawn"})
	p.Dependencies = []Key{{"a", 1}, {"b", 1}}
	if !reflect.DeepEqual(first, m.run(t, "publish", "c", 0, p)) {
		t.Fatal("replay changed")
	}
	view := m.run(t, "resolve", "", 0, Resolve{}).(Snapshot)
	if view.Revision != 4 || len(view.Records) != 2 || view.Records[0].Key.ID != "b" || view.Records[1].Key.ID != "c" {
		t.Fatal(view)
	}
	if !reflect.DeepEqual(view.Records[1].Dependencies, p.Dependencies) {
		t.Fatal("lost provenance")
	}
}
func TestInvalid(t *testing.T) {
	for _, raw := range []string{`{}`, `null`, `{"as_of_revision":-1}`, `{"as_of_revision":9007199254740992}`, `{"as_of_revision":null,"extra":1}`, `{"as_of_revision":0}{}`} {
		if _, e := Parse("resolve", "", 0, []byte(raw)); e != Invalid {
			t.Fatal(raw)
		}
	}
}
