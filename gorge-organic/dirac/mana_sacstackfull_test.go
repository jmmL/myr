package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// TestSacPaymentFillsStack: 32 Eldrazi Spawn sacrificed for Kozilek's Command
// beside 32 Idol of False Gods queue exactly MaxPending dies triggers, one
// more than the stack holds below the Command. The game ends at that named
// capacity; it does not panic with "stack full" (exp 249's offer sweep,
// fdnblbmh3 game 1677).
func TestSacPaymentFillsStack(t *testing.T) {
	const spawnName, play = "c_0_1_eldrazi_spawn_sac", "Kozilek's Command"
	deck := []cardset.Entry{{Name: "Idol of False Gods", Count: 1}, {Name: play, Count: 1}, {Name: "Swamp", Count: 30}}
	tbl, _, _, err := cardsettest.Set(t, "fdnblbmh3").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for c := range tbl.Cards {
		if _, ok := id[tbl.Cards[c].Name]; !ok {
			id[tbl.Cards[c].Name] = CardID(c)
		}
	}
	sc := newScenTableLib(t, tbl, id["Swamp"], Config{NoElide: true, GorgeLowering: true})
	for i := 0; i < 32; i++ {
		sc.perm(id["Idol of False Gods"], 0)
	}
	for i := 0; i < MaxPending/32; i++ {
		sc.s.objs[sc.perm(id[spawnName], 0)].of |= ofToken
	}
	card := sc.hand(id[play], 0)
	s := sc.s
	var d Decision
	cast := false
	for n := 0; n < 200; n++ {
		s.StepInto(&d)
		if d.Kind == DkNone {
			break
		}
		a := d.Options[d.N-1] // the largest X
		if d.Kind == DkPriority {
			if cast {
				t.Fatalf("priority with %d on the stack: the payment did not fill it", s.sp)
			}
			if !castOffered(&d, card) {
				t.Fatal("Kozilek's Command is not offered")
			}
			for _, o := range d.Options[:d.N] {
				if o.Kind() == AkCast && Obj(o.Source()) == card {
					a, cast = o, true
				}
			}
		}
		s.Apply(a)
	}
	if !cast || !s.over || s.g.stalled != StallStack {
		t.Fatalf("cast %v, over %v, stalled %d: want the game ended at StallStack", cast, s.over, s.g.stalled)
	}
}
