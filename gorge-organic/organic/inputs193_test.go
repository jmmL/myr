package organic

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Input layout 2 (exp 193): random self-play rows read "I started" from the real starting seat (layout 1: seat 0
// in every game), the kicked flag of the spell being cast lands in summary float 22 (16 before exp 245) (layout 1: always 0), and a menu
// of more than Options options keeps its final Pass/Done (layout 1 lost it).
func TestInputsLayout2(t *testing.T) {
	kw := func(s *dirac.State) func(dirac.Obj) kop.KwMask {
		return func(o dirac.Obj) kop.KwMask { k, _ := s.FeatKeywords(o); return k }
	}
	const B = 64
	for _, lay := range []int{0, 2} {
		e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 80), Batch: B, Seed: 9, Mulligans: 2, Inputs: lay})
		actions := make([]int32, B)
		var rng uint64 = 23
		var rows, seat1Starts, casts, kickedSeen int
		for step := 0; step < 1500; step++ {
			for i := range actions {
				actions[i] = 0
				if b.Active[i] != 1 {
					continue
				}
				sl := e.slots[i]
				me := uint8(b.Seat[i])
				got := b.GloF[i*GloNF+3]
				start := sl.s.StartingPlayer()
				want := b2f(me == 0)
				if lay >= InputsV2 {
					want = b2f(me == start)
				}
				if got != want {
					t.Fatalf("layout %d: seat %d of a game started by seat %d reads I-started %v", lay, me, start, got)
				}
				rows++
				if start == 1 {
					seat1Starts++
				}
				kicked, _, building := sl.s.BuildingCast()
				if building {
					casts++
					if kicked {
						kickedSeen++
					}
					wantK := b2f(lay >= InputsV2 && kicked)
					if k := b.GloF[i*GloNF+22]; k != wantK {
						t.Fatalf("layout %d: kicked %v encodes %v", lay, kicked, k)
					}
					// the same row with the flag flipped: layout 2 reads it, layout 1 does not
					card, ab, _, _ := sl.s.Building()
					var st Stats
					cast := &CastContext{Card: card, Ability: ab, TargetSlot: -1, Kicked: true}
					sl.s.Project(&sl.p)
					e.encodeProjection(sl, &sl.p, &sl.d, i, &st, cast, kw(&sl.s))
					if k := b.GloF[i*GloNF+22]; k != b2f(lay >= InputsV2) {
						t.Fatalf("layout %d: a kicked cast encodes %v", lay, k)
					}
					e.encodeAt(sl, &sl.s, &sl.d, i, &st) // restore the real row
				}
				rng = splitmix(rng)
				actions[i] = int32(rng % uint64(b.NOpt[i]))
			}
			if err := e.Step(actions); err != nil {
				t.Fatal(err)
			}
		}
		t.Logf("layout %d: %d rows (%d in games seat 1 started), %d mid-cast rows (%d kicked)", lay, rows, seat1Starts,
			casts, kickedSeen)
		if seat1Starts == 0 || seat1Starts == rows || casts == 0 {
			t.Fatalf("layout %d: the games never exercised both starters and a cast", lay)
		}

		// A menu of Options+2 options ending in Pass: layout 2 keeps the Pass, layout 1 drops it.
		i := 0
		for b.Active[i] != 1 {
			i++
		}
		sl := e.slots[i]
		O := e.Config().Options
		var d dirac.Decision
		d.Kind, d.Player = dirac.DkPriority, uint8(b.Seat[i])
		for k := 0; k < O+1; k++ {
			d.Options[k] = dirac.MakeAction(dirac.AkMode, 0, 0, uint8(k))
		}
		d.Options[O+1] = dirac.MakeAction(dirac.AkPass, 0, 0, 0)
		d.N = uint16(O + 2)
		var st Stats
		sl.s.Project(&sl.p)
		e.encodeProjection(sl, &sl.p, &d, i, &st, nil, kw(&sl.s))
		kept := sl.optMap[len(sl.optMap)-1] == O+1
		if len(sl.optMap) != O || kept != (lay >= InputsV2) {
			t.Fatalf("layout %d: a %d-option menu ending in Pass maps %d options, Pass kept %v", lay, d.N, len(sl.optMap), kept)
		}
		if st.OptTrunc != 1 {
			t.Fatalf("layout %d: OptTrunc %d", lay, st.OptTrunc)
		}
	}
}
