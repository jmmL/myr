package dirac

import (
	"fmt"
	"math/rand"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Ward and "unless you pay" fees under Config.PlanFees (mana_feeplan.go), against an enumeration of every way to activate the
// board's mana abilities that is written here from the cards' text and calls no engine code.

// feeAb is one printed mana ability: {T}, the fee, and what it makes. A fee is one mana of any of the kinds in feeOf.
type feeAb struct {
	feeOf string
	makes []string
	pain  int
	only  bool // its mana can't pay a fee
}

var feeCards = map[string][]feeAb{
	"Plains":             {{makes: []string{"W"}}},
	"Island":             {{makes: []string{"U"}}},
	"Swamp":              {{makes: []string{"B"}}},
	"Mountain":           {{makes: []string{"R"}}},
	"Forest":             {{makes: []string{"G"}}},
	"Thornwood Falls":    {{makes: []string{"G", "U"}}},
	"Rugged Highlands":   {{makes: []string{"R", "G"}}},
	"Jungle Hollow":      {{makes: []string{"B", "G"}}},
	"Cephalid Coliseum":  {{makes: []string{"U"}, pain: 1}},
	"Secluded Courtyard": {{makes: []string{"C"}}, {makes: []string{"W", "U", "B", "R", "G"}, only: true}},
	"Hidden Grotto":      {{makes: []string{"C"}}, {feeOf: "WUBRGC", makes: []string{"W", "U", "B", "R", "G"}}},
	"Fetid Heath":        {{makes: []string{"C"}}, {feeOf: "WB", makes: []string{"WW", "WB", "BB"}}},
	"Mossfire Valley":    {{feeOf: "WUBRGC", makes: []string{"RG"}}},
	"Orzhov Signet":      {{feeOf: "WUBRGC", makes: []string{"WB"}}},
}

type feePool [kop.NumManaKinds]int

func feeKind(c byte) int {
	for i := range "WUBRGC" {
		if "WUBRGC"[i] == c {
			return i
		}
	}
	panic(c)
}

func feeCovers(p feePool, c kop.ManaCost) bool {
	left := 0
	for i := range p {
		if p[i] < int(c.Pips[i]) {
			return false
		}
		left += p[i] - int(c.Pips[i])
	}
	return left >= int(c.Generic)
}

// feeWays reports whether the fee can be paid, and the fewest sources that do it: with life left if that is possible, else
// with damage that takes the last (CR 120.3, 704.5a).
func feeWays(board []string, float feePool, life int, fee kop.ManaCost) (ok bool, fewest int) {
	if ok, fewest = feeWaysAt(board, float, life, fee); !ok {
		ok, fewest = feeWaysAt(board, float, 1000, fee)
	}
	return ok, fewest
}

func feeWaysAt(board []string, float feePool, life int, fee kop.ManaCost) (ok bool, fewest int) {
	fewest = len(board) + 1
	used := make([]bool, len(board))
	var walk func(p feePool, life, n int)
	walk = func(p feePool, life, n int) {
		if n >= fewest {
			return
		}
		if feeCovers(p, fee) {
			ok, fewest = true, n
			return
		}
		for i, name := range board {
			if used[i] {
				continue
			}
			used[i] = true
			for _, ab := range feeCards[name] {
				if ab.only || life <= ab.pain {
					continue
				}
				for _, m := range ab.makes {
					q := p
					for j := range m {
						q[feeKind(m[j])]++
					}
					if ab.feeOf == "" {
						walk(q, life-ab.pain, n+1)
						continue
					}
					for j := range ab.feeOf {
						if c := feeKind(ab.feeOf[j]); p[c] > 0 {
							r := q
							r[c]--
							walk(r, life-ab.pain, n+1)
						}
					}
				}
			}
			used[i] = false
		}
	}
	walk(float, life, 0)
	return ok, fewest
}

func feeScen(t *testing.T, set string, plan bool, names ...string) (*scen, map[string]CardID) {
	t.Helper()
	deck := []cardset.Entry{{Name: "Plains", Count: 1}}
	seen := map[string]bool{"Plains": true}
	for _, n := range names {
		if !seen[n] {
			seen[n] = true
			deck = append(deck, cardset.Entry{Name: n, Count: 1})
		}
	}
	sc, id := newSetScenTweak(t, set, deck, nil)
	sc.s.SetPlanFees(plan)
	return sc, id
}

func feeBoard(t *testing.T, set string, plan bool, board []string) (*scen, []Obj) {
	sc, id := feeScen(t, set, plan, board...)
	var os []Obj
	for _, n := range board {
		o := sc.perm(id[n], 0)
		sc.s.perms[sc.slot(o)].flags &^= pfTapped | pfSick
		os = append(os, o)
	}
	return sc, os
}

// checkFee pays fee on the board and holds the outcome to feeWays.
func checkFee(t *testing.T, sc *scen, os []Obj, board []string, float feePool, life int, fee kop.ManaCost) (paid bool, taps int) {
	t.Helper()
	sc.s.pl[0].life = int16(life)
	for c, n := range float {
		sc.s.pl[0].pool[c] = uint8(n)
	}
	want, fewest := feeWays(board, float, life, fee)
	if got := sc.s.feePayable(sc.k, 0, &fee, true); got != want {
		t.Errorf("%v float %v life %d fee %+v: offered %v, want %v", board, float, life, fee, got, want)
	}
	before := new(State)
	before.CopyFrom(sc.s)
	paused, short := sc.s.payWindowAsk(sc.k, 0, &fee, winPay)
	if paused || short == want {
		t.Errorf("%v float %v life %d fee %+v: paused %v paid %v, want %v", board, float, life, fee, paused, !short, want)
		return false, 0
	}
	if short {
		if !sc.s.SameGame(before) {
			t.Errorf("%v float %v life %d fee %+v: unpaid, and the game changed", board, float, life, fee)
		}
		return false, 0
	}
	taps = tappedN(sc, os)
	if living, _ := feeWaysAt(board, float, life, fee); living && sc.s.pl[0].life <= 0 {
		t.Errorf("%v life %d fee %+v: paid with the last life", board, life, fee)
	}
	var plain []string // a payment the planner of casts finds, with no filter, is taken as it is
	for _, n := range board {
		if a := feeCards[n]; a[len(a)-1].feeOf == "" {
			plain = append(plain, n)
		}
	}
	if ok, n := feeWaysAt(plain, float, life, fee); ok {
		fewest = n
	}
	if taps > fewest {
		t.Errorf("%v float %v fee %+v: %d sources tapped, %d are enough", board, float, fee, taps, fewest)
	}
	return true, taps
}

func TestFeePlanFixtures(t *testing.T) {
	const j, c = "fdnblbmh3", "dsv1-casual"
	for _, tc := range []struct {
		set   string
		board []string
		float string
		life  int
		fee   kop.ManaCost
		paid  bool
	}{
		{j, []string{"Thornwood Falls", "Forest"}, "", 20, cost(0, kop.G, kop.U), true},
		{j, []string{"Forest", "Thornwood Falls"}, "", 20, cost(0, kop.G, kop.U), true},
		{j, []string{"Thornwood Falls"}, "", 20, cost(0, kop.G, kop.U), false},
		{j, []string{"Forest"}, "", 20, cost(0, kop.G, kop.U), false},
		{c, []string{"Swamp", "Fetid Heath"}, "", 20, cost(1, kop.B), true},
		{c, []string{"Fetid Heath", "Swamp"}, "", 20, cost(1, kop.B), true},
		{c, []string{"Fetid Heath", "Swamp"}, "", 20, cost(0, kop.W, kop.B), true},
		{c, []string{"Fetid Heath", "Swamp"}, "", 20, cost(0, kop.W, kop.W), true},
		{c, []string{"Fetid Heath", "Swamp"}, "", 20, cost(0, kop.B, kop.C), true},
		{c, []string{"Fetid Heath", "Swamp"}, "", 20, cost(1, kop.B, kop.B), false}, // the input counts once
		{c, []string{"Fetid Heath"}, "", 20, cost(1, kop.B), false},
		{c, []string{"Fetid Heath"}, "", 20, cost(0, kop.C), true},
		{j, []string{"Island", "Island", "Island", "Forest"}, "", 20, cost(1, kop.G), true},
		{j, []string{"Secluded Courtyard", "Island"}, "", 20, cost(1, kop.G), false}, // {G} for creature spells only
		{j, []string{"Secluded Courtyard", "Island"}, "", 20, cost(1, kop.U), true},
		{j, []string{"Cephalid Coliseum", "Forest"}, "", 2, cost(0, kop.G, kop.U), true},
		{j, []string{"Cephalid Coliseum", "Forest"}, "", 1, cost(0, kop.G, kop.U), true}, // the damage may take the last life
		{j, []string{"Cephalid Coliseum", "Forest", "Island"}, "", 1, cost(0, kop.G, kop.U), true},
		{j, []string{"Forest"}, "UG", 20, cost(1, kop.G), true},
		{j, []string{"Forest", "Island"}, "RR", 20, cost(1, kop.G), true},
	} {
		sc, os := feeBoard(t, tc.set, true, tc.board)
		var f feePool
		for i := range tc.float {
			f[feeKind(tc.float[i])]++
		}
		life := int(sc.s.pl[0].life)
		_ = life
		if paid, _ := checkFee(t, sc, os, tc.board, f, tc.life, tc.fee); paid != tc.paid {
			t.Errorf("%v fee %+v: paid %v, want %v", tc.board, tc.fee, paid, tc.paid)
		}
	}
}

const feeSeed = 1

// TestFeePlanRandomBoards holds random boards, floating mana and life totals to the enumeration, and counts what the window alone
// gets wrong on the same boards: the test would say nothing if that were zero.
func TestFeePlanRandomBoards(t *testing.T) {
	r := rand.New(rand.NewSource(feeSeed))
	missed, more, paidN := 0, 0, 0
	for _, pool := range [][]string{
		{"fdnblbmh3", "Plains", "Island", "Swamp", "Mountain", "Forest", "Thornwood Falls", "Rugged Highlands", "Jungle Hollow", "Cephalid Coliseum", "Secluded Courtyard", "Hidden Grotto"},
		{"dsv1-casual", "Plains", "Island", "Swamp", "Mountain", "Forest", "Fetid Heath", "Mossfire Valley", "Orzhov Signet"},
	} {
		set, names := pool[0], pool[1:]
		for range 1500 {
			board := make([]string, 1+r.Intn(5))
			for i := range board {
				board[i] = names[r.Intn(len(names))]
			}
			fee := kop.ManaCost{Generic: uint8(r.Intn(3))}
			for range 1 + r.Intn(2) {
				fee.Pips[r.Intn(5)]++
			}
			var float feePool
			if r.Intn(4) == 0 {
				float[r.Intn(6)] = 1
			}
			life := 1 + r.Intn(3)
			sc, os := feeBoard(t, set, true, board)
			paid, taps := checkFee(t, sc, os, board, float, life, fee)
			if !paid {
				continue
			}
			paidN++
			old, oldOs := feeBoard(t, set, false, board)
			old.s.pl[0].life = int16(life)
			for c, n := range float {
				old.s.pl[0].pool[c] = uint8(n)
			}
			if _, short := old.s.payWindowAsk(old.k, 0, &fee, winPay); short {
				missed++
			} else if tappedN(old, oldOs) > taps {
				more++
			}
		}
	}
	t.Logf("%d payable fees; in battlefield order %d go unpaid and %d tap more than they need", paidN, missed, more)
	if missed == 0 || more == 0 {
		t.Error("the window alone gets none of these wrong: the boards test nothing")
	}
}

// TestFeePlanNantuko plays the whole ask: Springheart Nantuko's "you may pay {1}{G}" with three Islands before a Forest taps two
// lands and copies; declined, it taps none.
func TestFeePlanNantuko(t *testing.T) {
	for _, pay := range []bool{true, false} {
		sc, id := feeScen(t, "fdnblbmh3", true, "Springheart Nantuko", "Llanowar Elves", "Island", "Forest", "Swamp")
		host := sc.perm(id["Llanowar Elves"], 0)
		sc.s.perms[sc.slot(host)].flags |= pfTapped
		sc.wear(id["Springheart Nantuko"], host)
		var lands []Obj
		for _, n := range []string{"Island", "Island", "Island", "Forest"} {
			lands = append(lands, sc.perm(id[n], 0))
		}
		drop := sc.hand(id["Swamp"], 0)
		asked := false
		sc.stepTo(t, 25, func() bool { return asked && sc.s.sp == 0 && !sc.s.res.active }, func(d *Decision) (Action, bool) {
			for _, a := range d.Options[:d.N] {
				if a.Kind() == AkPlayLand && a.Source() == TCode(uint8(drop)) {
					return a, true
				}
				if d.Kind == DkChoose && (d.Sub == ChGenPay || d.Sub == ChGenPayMode) && (a.Mode() == 1) == pay {
					asked = true
					return a, true
				}
			}
			return d.Options[0], true
		})
		elves := 0
		for sl := range sc.s.perms {
			if sc.s.occ.has(Slot(sl)) && sc.s.cardAt(Slot(sl)) == id["Llanowar Elves"] {
				elves++
			}
		}
		want := fmt.Sprint(true, 1, 0)
		if pay {
			want = fmt.Sprint(true, 2, 2)
		}
		if got := fmt.Sprint(asked, elves, tappedN(sc, lands)); got != want {
			t.Errorf("pay %v: asked, Elves, lands tapped = %s, want %s", pay, got, want)
		}
	}
}
