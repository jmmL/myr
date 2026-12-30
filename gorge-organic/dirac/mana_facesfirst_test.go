package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// castHybrid casts the first castable card, answers every hybrid pip with colour col, and every other question with the first
// option; it returns the names of the sources tapped by the cast.
func castHybrid(t *testing.T, cfg Config, col int, board []string, card string, sick bool) map[string]int {
	t.Helper()
	sc, id := offerScen(t, cfg, board, []string{card}, nil)
	s := sc.s
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		sl := m.first()
		s.perms[sl].flags &^= pfTapped | pfSick
		if s.isCreature(sc.k, sl) && sick {
			s.perms[sl].flags |= pfSick
		}
	}
	var d Decision
	s.StepInto(&d)
	cast, o := Action(0), NoObj
	for _, a := range d.Options[:d.N] {
		if a.Kind() == AkCast && s.objs[Obj(a.Source())].card == id[card] {
			cast, o = a, Obj(a.Source())
		}
	}
	if cast == 0 {
		t.Fatalf("%s is not offered from %v", card, board)
	}
	s.Apply(cast)
	pips := 0
	for s.StepInto(&d); d.Kind != DkPriority; s.StepInto(&d) {
		x := d.Options[0]
		if d.Kind == DkChoose && d.Sub == ChGenPip {
			pips++
			for _, a := range d.Options[:d.N] {
				if int(a.Mode()) == col {
					x = a
				}
			}
		}
		s.Apply(x)
	}
	if pips == 0 || s.objs[o].zone == kop.ZoneHand {
		t.Fatalf("%s: %d hybrid pips asked, and the card is in zone %d", card, pips, s.objs[o].zone)
	}
	tapped := map[string]int{}
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		if s.perms[m.first()].flags&pfTapped != 0 {
			tapped[sc.k.t.Cards[s.cardAt(m.first())].Name]++
		}
	}
	return tapped
}

// TestHybridFacesBeforeMana: Revitalizing Repast costs {B/G}, one mana. Its colour is announced before mana is produced
// (CR 601.2b, 601.2g), so whichever colour is named, one land that makes it is tapped and the other stays up.
func TestHybridFacesBeforeMana(t *testing.T) {
	people := PlayConfig()
	people.KeepBest = 1
	for name, cfg := range map[string]Config{"every play": PlayAllConfig(), "a person": people} {
		for _, board := range [][]string{{"Forest", "Swamp", "Llanowar Elves"}, {"Swamp", "Forest", "Llanowar Elves"}, {"Forest", "Forest", "Swamp", "Swamp", "Llanowar Elves"}} {
			for col, land := range map[int]string{kop.B: "Swamp", kop.G: "Forest"} {
				if got := castHybrid(t, cfg, col, board, "Revitalizing Repast", true); len(got) != 1 || got[land] != 1 {
					t.Errorf("%s, %v: colour %d taps %v, want one %s", name, board, col, got, land)
				}
			}
		}
	}
	if DebugSolver {
		return
	}
	DebugFacesAfterMana = true
	defer func() { DebugFacesAfterMana = false }()
	if got := castHybrid(t, PlayAllConfig(), kop.G, []string{"Forest", "Swamp", "Llanowar Elves"}, "Revitalizing Repast", true); got["Forest"] != 1 || got["Swamp"] != 1 {
		t.Errorf("the mutation taps %v: the case no longer shows the fault", got)
	}
}

// TestSickSpawnPaysNoColour: Path of Annihilation gives an Eldrazi "{T}: Add one mana of any color". A Spawn that came this turn
// can't pay that {T} (CR 302.6) in any configuration, so {G} announced beside a Swamp taps the Forest listed after it.
func TestSickSpawnPaysNoColour(t *testing.T) {
	board := []string{"Swamp", "Path of Annihilation", offerSpawn, offerSpawn, "Forest"}
	for name, cfg := range map[string]Config{"lockstep": LockstepConfig(SurfaceFull), "play": PlayConfig(), "every play": PlayAllConfig()} {
		got := castHybrid(t, cfg, kop.G, board, "Revitalizing Repast", true)
		if got[offerSpawn] != 0 || got["Forest"] != 1 {
			t.Errorf("%s: %v tapped, want the Forest and no Spawn that came this turn", name, got)
		}
	}
}

// TestFacesFirstKeepsTheTarget: Strength of the Harvest ({2}{G/W}, an Aura) with two Forests and two Eldrazi Spawns must sacrifice
// a Spawn for mana. The lands are tapped before the target is chosen, so the Aura enchants the Spawn that is left.
func TestFacesFirstKeepsTheTarget(t *testing.T) {
	sc, id := offerScen(t, PlayAllConfig(), []string{"Forest", "Forest", offerSpawn, offerSpawn}, []string{"Strength of the Harvest"}, nil)
	s := sc.s
	var d Decision
	s.StepInto(&d)
	for _, a := range d.Options[:d.N] {
		if a.Kind() == AkCast {
			s.Apply(a)
			break
		}
	}
	for s.StepInto(&d); d.Kind != DkPriority || s.sp != 0; s.StepInto(&d) {
		s.Apply(sparing(s, &d))
	}
	auras := 0
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		if s.cardAt(m.first()) == id["Strength of the Harvest"] {
			auras++
		}
	}
	if auras != 1 {
		t.Errorf("%d Auras on the battlefield, want 1: the payment sacrificed its target", auras)
	}
}

// TestSearchedPaymentKeepsTheOnlyTarget: For the Common Good's only target is the Treasure, which would pay its {G}. A Plains
// pays Three Tree Mascot's {1} for the {G} instead, so the cast is offered (CR 601.2c, 601.2g).
func TestSearchedPaymentKeepsTheOnlyTarget(t *testing.T) {
	sc, id := offerScen(t, PlayAllConfig(), []string{"Plains", "Three Tree Mascot", offerTreasure}, []string{"For the Common Good"}, nil)
	var d Decision
	sc.s.StepInto(&d)
	if !slices.ContainsFunc(d.Options[:d.N], func(a Action) bool {
		return a.Kind() == AkCast && sc.s.objs[Obj(a.Source())].card == id["For the Common Good"]
	}) {
		t.Errorf("the cast is not offered: %v", d.Options[:d.N])
	}
}

// TestFacesFirstBesideAFilter: under Path of Annihilation one Eldrazi Spawn taps for any colour. With a Forest or Plains and a filter
// land's own mana that pays Strength of the Harvest ({2}{G/W}), and the Spawn stays to be enchanted (CR 601.2c, 601.2g). The filter
// land's paid ability is needed for neither colour, so it doesn't bring back the sacrifice before the target. With the old order
// the payment keeps the only target by itself since the joined round 4 fixes, so both orders make the cast.
func TestFacesFirstBesideAFilter(t *testing.T) {
	for _, off := range []bool{false, true} {
		DebugFacesNoFilter = off
		for _, lands := range [][]string{{"Forest", "Hidden Grotto"}, {"Forest", "Arena of Glory"}, {"Plains", "Arena of Glory"}} {
			for _, col := range []int{kop.G, kop.W} {
				cfg := PlayAllConfig()
				cfg.NoElide = true // (the Aura is still on the stack when its caster has priority)
				sc, id := offerScen(t, cfg, append([]string{offerSpawn, "Path of Annihilation"}, lands...), []string{"Strength of the Harvest"}, nil)
				s := sc.s
				for m := s.ctrlM[0]; m.any(); m = m.rest() {
					s.perms[m.first()].flags &^= pfTapped | pfSick
				}
				a, ok := playAt(s, id["Strength of the Harvest"], AkCast)
				if !ok {
					t.Fatalf("%v: not offered", lands)
				}
				undos := s.undos
				var d Decision
				for s.Apply(a); ; s.Apply(a) {
					s.StepInto(&d)
					if d.Kind == DkPriority || d.Kind == DkNone {
						break
					}
					a = d.Options[0]
					for _, x := range d.Options[:d.N] {
						if d.Sub == ChGenPip && int(x.Mode()) == col {
							a = x
						}
					}
				}
				if made := s.undos == undos && s.sp == 1; !made {
					t.Errorf("%v, colour %d (old order %v): made %v", lands, col, off, made)
				}
			}
		}
	}
	DebugFacesNoFilter = false
}
