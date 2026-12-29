package ledger

import (
	"fmt"
	"reflect"
	"strings"
	"testing"
)

type counted struct {
	memory
	reads int
}

func (s *counted) GetState(k string) ([]byte, error) { s.reads++; return s.memory.GetState(k) }

func TestIndexedMatchesReplay(t *testing.T) {
	m := memory{}
	s := &counted{memory: m}
	for n := 1; n <= 1000; n++ {
		id := fmt.Sprintf("d%d", (n-1)%25)
		v := int64((n - 1) / 25)
		p := Publish{Op: fmt.Sprint("op", n), Source: Source{Title: id}, Hash: strings.Repeat("a", 64), Dependencies: []Key{}}
		if v > 0 {
			p.Expected = &v
		}
		m.run(t, "publish", id, 0, p)
		if n == 32 || n == 33 || n == 50 || n == 100 || n == 500 || n == 1000 {
			for _, action := range []string{"history", "resolve"} {
				req := Request{Action: action, Target: Key{ID: "d0"}}
				s.reads = 0
				baseline, err := replay(s, req, int64(n), "mock", false)
				if err != nil {
					t.Fatal(err)
				}
				reads := s.reads
				s.reads = 0
				got, err := query(s, req, int64(n))
				if err != nil || !reflect.DeepEqual(baseline, got) || s.reads >= reads {
					t.Fatal(n, action, err)
				}
				t.Logf("%d %s reads %d -> %d", n, action, reads, s.reads)
			}
		}
	}
	for _, n := range []int64{0, 1, 31, 32, 33, 64, 997} {
		req := Request{Action: "resolve", Resolve: Resolve{At: &n}}
		baseline, _ := replay(m, req, n, "mock", false)
		got, err := query(m, req, 1000)
		if err != nil || !reflect.DeepEqual(got, baseline) {
			t.Fatal(n, err)
		}
	}
}
func TestLegacyAndRevokeBoundary(t *testing.T) {
	m := memory{}
	for n := 1; n <= 31; n++ {
		id := fmt.Sprintf("d%d", n)
		m.run(t, "publish", id, 0, Publish{Op: id, Source: Source{Title: id}, Hash: strings.Repeat("b", 64), Dependencies: []Key{}})
	}
	delete(m, "history:d1")
	delete(m, previousKey(1))
	m.run(t, "revoke", "d1", 1, Revoke{"withdraw", "test"})
	h := m.run(t, "history", "d1", 0, nil).(History)
	if len(h.Events) != 2 || h.Events[0].Revision != 1 || h.Events[1].Revision != 32 {
		t.Fatal(h)
	}
	if len(m.run(t, "resolve", "", 0, Resolve{}).(Snapshot).Records) != 30 {
		t.Fatal("checkpoint missed revoke")
	}
	delete(m, checkpointKey(32))
	if len(m.run(t, "resolve", "", 0, Resolve{}).(Snapshot).Records) != 30 {
		t.Fatal("fallback")
	}
}

func TestBind(t *testing.T) {
	for _, tc := range []struct {
		actor, orgs string
		want        error
	}{
		{"Org4MSP", "", Forbidden}, {"Org1MSP", "Org2MSP", Forbidden},
		{"Org1MSP", "Org1MSP,Org1MSP", Invalid}, {"Org1MSP", "Org1MSP,Org9MSP", Invalid},
		{"Org1MSP", "Org3MSP,Org1MSP", nil},
	} {
		r := Request{Action: "publish"}
		if err := r.Bind(tc.actor, tc.orgs); err != tc.want {
			t.Fatal(tc, err)
		}
		if tc.want == nil && r.Endorsers != "Org1MSP,Org3MSP" {
			t.Fatal(r)
		}
	}
}

// BenchmarkViews compares identical ledger data, excluding HTTP and consensus.
func BenchmarkViews(b *testing.B) {
	m := memory{}
	for n := 1; n <= 1000; n++ {
		id := fmt.Sprintf("d%d", (n-1)%25)
		v := int64((n - 1) / 25)
		p := Publish{Op: fmt.Sprint("op", n), Source: Source{Title: id}, Hash: strings.Repeat("a", 64), Dependencies: []Key{}}
		if v > 0 {
			p.Expected = &v
		}
		if _, err := Execute(m, Request{Action: "publish", Target: Key{ID: id}, Publish: p}); err != nil {
			b.Fatal(err)
		}
		if n != 50 && n != 100 && n != 500 && n != 1000 {
			continue
		}
		for _, action := range []string{"history", "resolve"} {
			req := Request{Action: action, Target: Key{ID: "d0"}}
			for _, version := range []string{"scan", "index"} {
				b.Run(fmt.Sprintf("%s/%d/%s", action, n, version), func(b *testing.B) {
					for i := 0; i < b.N; i++ {
						var err error
						if version == "scan" {
							_, err = replay(m, req, int64(n), "mock", false)
						} else {
							_, err = query(m, req, int64(n))
						}
						if err != nil {
							b.Fatal(err)
						}
					}
				})
			}
		}
	}
}
