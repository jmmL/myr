package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// restrLifePainScen: Untaidake, the Cloud Keeper ("{T}, Pay 2 life: Add {C}{C}",
// spend only on legendary spells), a Scabland, two Islands and a Plains, with
// Spider-Man, Peter Parker ({3}{W}{W}, legendary) in hand at the given life.
// The printed sources make four mana and the second white pip is the Scabland's
// {W}, which deals 1 damage: the only plan is the Keeper's 2 life plus that 1.
func restrLifePainScen(t *testing.T, life int16) (sc *scen, spider Obj) {
	t.Helper()
	deck := []cardset.Entry{{Name: "Untaidake, the Cloud Keeper", Count: 1}, {Name: "Spider-Man, Peter Parker", Count: 1},
		{Name: "Scabland", Count: 1}, {Name: "Island", Count: 2}, {Name: "Plains", Count: 10}}
	tbl, _, _, err := cardsettest.Set(t, "restrictedlifepain").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for c := range tbl.Cards {
		if _, ok := id[tbl.Cards[c].Name]; !ok {
			id[tbl.Cards[c].Name] = CardID(c)
		}
	}
	cfg := LockstepConfig(SurfaceAutopay)
	cfg.NoElide = true
	sc = newScenTableLib(t, tbl, id["Plains"], cfg)
	for _, n := range []string{"Untaidake, the Cloud Keeper", "Scabland", "Island", "Island", "Plains"} {
		sc.perm(id[n], 0)
	}
	for sl := range sc.s.perms {
		sc.s.perms[sl].flags &^= pfTapped // both enter-tapped lands are ready
	}
	spider = sc.hand(id["Spider-Man, Peter Parker"], 0)
	sc.s.pl[0].life = life
	return sc, spider
}

// CR 119.4, 120.3, 605.3a: the Keeper's 2 life is a cost and needs the life;
// the Scabland's 1 damage is an effect, so it may take the last of it. At 3
// life the only plan pays 2 and then takes 1: lethal, and still a legal cast
// (0 life loses at the next state-based check, CR 704.5a). At 1 life the 2
// cannot be paid (tail-73-c000 pair 92, decision 358 of the autopay game).
func TestRestrictedLifeUnitPainlandLethalOffered(t *testing.T) {
	for life, want := range map[int16]bool{4: true, 3: true, 1: false} {
		sc, spider := restrLifePainScen(t, life)
		if got := offersCast(sc.s, spider); got != want {
			t.Errorf("at %d life the cast is offered: %v, want %v", life, got, want)
		}
	}
}
