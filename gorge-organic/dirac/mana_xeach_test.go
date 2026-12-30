package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestXCountsBloomTender: Bloom Tender makes one mana of each colour among its controller's permanents, and all of it can pay for X
// (CR 107.3, 601.2f-h). Every value of X on offer completes the spell or ability, however the other questions are answered.
func TestXCountsBloomTender(t *testing.T) {
	const tender = "Bloom Tender"
	for _, tc := range []struct {
		card  string
		zone  string
		board []string
		want  int
	}{
		{"Wildwood Scourge", "hand", []string{"Forest", "Plains", "Plains", tender, "Felidar Savior"}, 4},
		{"Goblin Negotiation", "hand", []string{"Mountain", "Mountain", "Forest", tender}, 2},
		{"Kozilek's Command", "hand", []string{"Snow-Covered Wastes", "Snow-Covered Wastes", "Plains", tender, "Felidar Savior"}, 3},
		{"Wildwood Scourge", "hand", []string{"Forest", "Plains", tender, tender, "Felidar Savior"}, 5},
		{"Wildwood Scourge", "hand", []string{"Forest", "Plains", "Plains", "Felidar Savior"}, 2},
		// from exile with Party Thrasher's convoke, nothing tapped for it
		{"Goblin Negotiation", "exile", []string{"Mountain", "Mountain", "Forest", tender, "Plains", "Party Thrasher"}, 4},
		{"Prismatic Ending", "exile", []string{"Plains", "Forest", "Mountain", tender, "Felidar Savior", "Party Thrasher"}, 5},
		{"Fiend Artisan", "", []string{"Forest", "Forest", "Plains", tender, "Felidar Savior"}, 5},
	} {
		most := func() (x int) {
			board := tc.board
			if tc.zone == "" {
				board = append([]string{tc.card}, board...)
			}
			sc, id, o := aeScen(t, PlayAllConfig(), board, tc.zone, tc.card)
			if tc.zone == "exile" { // it may be played from there, and Party Thrasher gives it convoke
				s := sc.s
				*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
				s.g.nmay++
			}
			kind := AkCast
			if tc.zone == "" {
				kind = AkActivate
				for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
					if sc.s.cardAt(m.first()) == id[tc.card] {
						o = sc.s.perms[m.first()].obj
					}
				}
			}
			x = -1
			w := new(State)
			w.CopyFrom(sc.s)
			var d Decision
			w.StepInto(&d)
			for _, a := range d.Options[:d.N] {
				if a.Kind() != kind || a.Source() != TCode(o) {
					continue
				}
				f := new(State)
				f.CopyFrom(w)
				f.Apply(a)
				var e Decision
				for f.StepInto(&e); e.Kind != DkPriority && !(e.Kind == DkChoose && e.Sub == ChX); f.StepInto(&e) {
					f.Apply(e.Options[0])
				}
				if e.Kind == DkPriority {
					continue
				}
				for _, y := range e.Options[:e.N] {
					x = max(x, int(y.Mode()))
					for seed := range uint64(10) {
						g, q := new(State), coverRNG(seed+1)
						g.CopyFrom(f)
						g.Apply(y)
						var r Decision
						for g.StepInto(&r); r.Kind != DkPriority; g.StepInto(&r) {
							g.Apply(r.Options[q.n(int(r.N))])
						}
						if g.sp != 1 || int(g.stack[0].x) != int(y.Mode()) {
							t.Fatalf("%s beside %v: X=%d is taken back", tc.card, tc.board, y.Mode())
						}
					}
				}
			}
			return x
		}
		if x := most(); x != tc.want {
			t.Errorf("%s beside %v: X up to %d, want %d", tc.card, tc.board, x, tc.want)
		}
		if DebugSolver {
			continue // the solver counts the Tender itself
		}
		DebugXWithoutEach = true
		if x, has := most(), tc.board[2] == tender || tc.board[3] == tender; has == (x == tc.want) {
			t.Errorf("%s beside %v without Bloom Tender's mana: X up to %d", tc.card, tc.board, x)
		}
		DebugXWithoutEach = false
	}
}
