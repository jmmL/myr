package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// sacScen is offerScen with nothing tapped or just arrived.
func sacScen(t *testing.T, board, hand []string) (*scen, map[string]CardID) {
	t.Helper()
	cfg := PlayAllConfig()
	cfg.NoElide = true
	sc, id := offerScen(t, cfg, board, hand, nil)
	for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
		sc.s.perms[m.first()].flags &^= pfTapped | pfSick
	}
	return sc, id
}

// sacQuestion plays the option of card c and returns the names of the permanents it asks about, nil when it asks for none.
func sacQuestion(t *testing.T, sc *scen, c CardID, kind ActionKind) (d Decision, names []string) {
	t.Helper()
	a, ok := offeredAction(sc.s, &d, func(a Action) bool {
		return a.Kind() == kind && a.Source() != 0xff && int(a.Source()) < MaxObj && sc.s.objs[Obj(a.Source())].card == c
	})
	if !ok {
		t.Fatalf("%s isn't offered", sc.k.t.Cards[c].Name)
	}
	sc.s.Apply(a)
	sc.s.StepInto(&d)
	if d.Kind == DkChoose && d.Sub == ChCostSacrifice {
		for _, a := range d.Options[:d.N] {
			names = append(names, sc.k.t.Cards[sc.s.objs[Obj(a.Source())].card].Name)
		}
		slices.Sort(names)
	}
	return d, names
}

// pickNamed answers d with the permanent called name.
func pickNamed(t *testing.T, sc *scen, d *Decision, name string) {
	t.Helper()
	for _, a := range d.Options[:d.N] {
		if sc.k.t.Cards[sc.s.objs[Obj(a.Source())].card].Name == name {
			sc.s.Apply(a)
			sc.s.StepInto(d)
			return
		}
	}
	t.Fatalf("%s isn't an option", name)
}

// gone lists p0's named cards that are no longer on the battlefield.
func gone(sc *scen, board []string, id map[string]CardID) (out []string) {
	for _, n := range board {
		here := false
		for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
			here = here || sc.s.cardAt(m.first()) == id[n]
		}
		if !here && !slices.Contains(out, n) {
			out = append(out, n)
		}
	}
	slices.Sort(out)
	return out
}

// TestTowerAsksWhichCreature: Phyrexian Tower's "{T}, Sacrifice a creature: Add {B}{B}" sacrifices the creature its player chooses
// (CR 602.2b, 701.21a). Nethergoyf's {B} has no other source here; any of the three creatures pays it.
func TestTowerAsksWhichCreature(t *testing.T) {
	board := []string{"Serra Angel", "Savannah Lions", "Burglar Rat", "Phyrexian Tower", "Plains"}
	for _, pick := range board[:3] {
		sc, id := sacScen(t, board, []string{"Nethergoyf"})
		d, names := sacQuestion(t, sc, id["Nethergoyf"], AkCast)
		if want := []string{"Burglar Rat", "Savannah Lions", "Serra Angel"}; !slices.Equal(names, want) {
			t.Fatalf("asked about %v, want %v", names, want)
		}
		pickNamed(t, sc, &d, pick)
		if g := gone(sc, board, id); !slices.Equal(g, []string{pick}) || sc.s.sp != 1 {
			t.Errorf("chose %s: %v left, %d on the stack", pick, g, sc.s.sp)
		}
	}
}

// TestTowerSparesTheCreatures: with a Swamp to pay, nothing is asked and nothing is sacrificed.
func TestTowerSparesTheCreatures(t *testing.T) {
	board := []string{"Serra Angel", "Phyrexian Tower", "Swamp"}
	sc, id := sacScen(t, board, []string{"Nethergoyf"})
	if _, names := sacQuestion(t, sc, id["Nethergoyf"], AkCast); names != nil {
		t.Fatalf("asked about %v", names)
	}
	if g := gone(sc, board, id); len(g) != 0 || sc.s.sp != 1 {
		t.Errorf("%v left, %d on the stack", g, sc.s.sp)
	}
}

// TestVaultWithTowerKeepsTheTarget: Spymaster's Vault's "{B}, {T}: Target creature you control connives X". Its {B} comes from
// Tower, and the player chooses who is sacrificed, so either creature can be the one that connives. The target is chosen before the
// mana is made (CR 601.2c, 601.2g, 602.2b), so the one sacrificed can be named too.
func TestVaultWithTowerKeepsTheTarget(t *testing.T) {
	if DebugSolver {
		t.Skip("the target is asked for first: TestSolverVaultWithTower")
	}
	board := []string{"Serra Angel", "Savannah Lions", "Spymaster's Vault", "Phyrexian Tower"}
	for i, pick := range board[:2] {
		sc, id := sacScen(t, board, nil)
		d, names := sacQuestion(t, sc, id["Spymaster's Vault"], AkActivate)
		if want := []string{"Savannah Lions", "Serra Angel"}; !slices.Equal(names, want) {
			t.Fatalf("asked about %v, want %v", names, want)
		}
		pickNamed(t, sc, &d, pick)
		if d.Kind != DkPriority { // the target, asked even when there is one
			n := slices.IndexFunc(d.Options[:d.N], func(a Action) bool { return sc.s.objs[Obj(a.Target())].card == id[board[1-i]] })
			if d.N != 2 || n < 0 {
				t.Fatalf("sacrificed %s: %d targets", pick, d.N)
			}
			sc.s.Apply(d.Options[n])
			sc.s.StepInto(&d)
		}
		if g := gone(sc, board, id); !slices.Equal(g, []string{pick}) || sc.s.sp != 1 {
			t.Errorf("chose %s: %v left, %d on the stack", pick, g, sc.s.sp)
		}
	}
}

// towerUp activates Phyrexian Tower's sacrifice by itself with the creature called pick; false when it isn't on the menu.
func towerUp(t *testing.T, sc *scen, id map[string]CardID, pick string) bool {
	t.Helper()
	a, ok := playAt(sc.s, id["Phyrexian Tower"], AkActivate)
	if !ok {
		return false
	}
	sc.s.Apply(a)
	var d Decision
	if sc.s.StepInto(&d); d.Kind == DkChoose {
		pickNamed(t, sc, &d, pick)
	}
	return true
}

// maxXOf casts the card and returns the largest X on offer.
func maxXOf(t *testing.T, sc *scen, c CardID) int {
	t.Helper()
	a, ok := playAt(sc.s, c, AkCast)
	if !ok {
		t.Fatal("not offered")
	}
	sc.s.Apply(a)
	var d Decision
	for sc.s.StepInto(&d); d.Kind != DkPriority; sc.s.StepInto(&d) {
		if d.Sub == ChX && d.Kind == DkChoose {
			return int(d.Options[d.N-1].Mode())
		}
		sc.s.Apply(d.Options[0])
	}
	return -1
}

// TestTowerForACostThatCanBeLess: an {X}, a pip 2 life may pay and a dearer either-or part never need the sacrifice, so Tower's
// ability is on the menu by itself (CR 605.3a): {B}{B} floats and the player casts the spell with it.
func TestTowerForACostThatCanBeLess(t *testing.T) {
	if DebugSolver {
		t.Skip("every amount is asked with the Tower in the count")
	}
	board := []string{"Serra Angel", "Savannah Lions", "Phyrexian Tower", "Swamp", "Swamp"}
	for _, up := range []bool{false, true} {
		sc, id := sacScen(t, board, []string{"Exsanguinate"}) // {X}{B}{B}
		if up && !towerUp(t, sc, id, "Savannah Lions") {
			t.Fatal("Tower's sacrifice isn't offered beside Exsanguinate")
		}
		want := 1
		if up {
			want = 2
		}
		if x := maxXOf(t, sc, id["Exsanguinate"]); x != want {
			t.Errorf("sacrificed %v: largest X %d, want %d", up, x, want)
		}
		if g := gone(sc, board, id); up && !slices.Equal(g, []string{"Savannah Lions"}) || !up && len(g) != 0 {
			t.Errorf("%v left", g)
		}
	}
	// nothing else to spend it on: not offered
	for _, hand := range [][]string{nil, {"Nethergoyf"}, {"Serra Angel"}} {
		sc, id := sacScen(t, board, hand)
		if towerUp(t, sc, id, "Savannah Lions") {
			t.Errorf("the sacrifice is offered beside %v", hand)
		}
	}
	// Eaten Alive: sacrifice a creature or pay {3}{B}. Tower and three lands pay {3}{B} and {B}.
	sc, id := sacScen(t, []string{"Savannah Lions", "Serra Angel", "Phyrexian Tower", "Swamp", "Mountain", "Island"}, []string{"Eaten Alive"})
	if !towerUp(t, sc, id, "Savannah Lions") {
		t.Error("Tower's sacrifice isn't offered beside Eaten Alive")
	}
	// Vampire Nighthawk's {1}{B}{B} beside K'rrik: with one Forest, 4 life or Tower
	sc, id = sacScen(t, []string{"Savannah Lions", "Phyrexian Tower", "Forest", "K'rrik, Son of Yawgmoth"}, []string{"Vampire Nighthawk"})
	if !towerUp(t, sc, id, "Savannah Lions") {
		t.Error("Tower's sacrifice isn't offered beside K'rrik")
	}
}

// TestTowerTakesATappedCreature: Llanowar Elves makes {G} and is then sacrificed (CR 605.3a, 701.21a): {G}{B}{B} from two
// permanents and a Swamp pay Vampire Nighthawk and a {G} more.
func TestTowerTakesATappedCreature(t *testing.T) {
	sc, id := sacScen(t, []string{"Llanowar Elves", "Phyrexian Tower"}, []string{"Vampire Nighthawk"})
	if _, names := sacQuestion(t, sc, id["Vampire Nighthawk"], AkCast); names != nil {
		t.Fatalf("asked about %v", names)
	}
	if sc.s.sp != 1 || sc.s.ctrlM[0].count() != 1 {
		t.Errorf("%d on the stack, %d permanents left", sc.s.sp, sc.s.ctrlM[0].count())
	}
}

// TestTowerWithLandAndDryad: a {B}-or-{G} land, Nightshade Dryad and Phyrexian Tower make four mana for {3}{G}.
func TestTowerWithLandAndDryad(t *testing.T) {
	sc, id := sacScen(t, []string{"Jungle Hollow", "Nightshade Dryad", "Phyrexian Tower"}, []string{"Temperamental Oozewagg"})
	if _, names := sacQuestion(t, sc, id["Temperamental Oozewagg"], AkCast); names != nil || sc.s.sp != 1 {
		t.Errorf("asked about %v, %d on the stack", names, sc.s.sp)
	}
}

// TestTowerBesideASacrificeCost: Lethal Throwdown ("As an additional cost to cast this spell, sacrifice a creature", {B}). The creature
// that makes the {B} is not the one the cost takes (CR 601.2h).
func TestTowerBesideASacrificeCost(t *testing.T) {
	for _, tc := range []struct {
		name  string
		board []string
		want  bool
		left  int // creatures p0 has after the cast
	}{
		{"one creature and a Swamp", []string{"Savannah Lions", "Phyrexian Tower", "Swamp"}, true, 0},
		{"one creature, Tower the only {B}", []string{"Savannah Lions", "Phyrexian Tower"}, false, 1},
		{"a creature each", []string{"Savannah Lions", "Serra Angel", "Phyrexian Tower"}, true, 0},
	} {
		sc, id := sacScen(t, tc.board, []string{"Lethal Throwdown"})
		sc.perm(id["Savannah Lions"], 1)
		a, ok := playAt(sc.s, id["Lethal Throwdown"], AkCast)
		if ok != tc.want {
			t.Errorf("%s: offered %v, want %v", tc.name, ok, tc.want)
		}
		if !ok {
			continue
		}
		sc.s.Apply(a)
		var d Decision
		for sc.s.StepInto(&d); d.Kind != DkPriority; sc.s.StepInto(&d) {
			sc.s.Apply(d.Options[0])
		}
		n := 0
		for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
			if sc.s.isCreature(sc.k, m.first()) {
				n++
			}
		}
		if sc.s.sp != 1 || n != tc.left {
			t.Errorf("%s: %d on the stack, %d creatures left, want %d", tc.name, sc.s.sp, n, tc.left)
		}
	}
}

// TestAltarAsksWhichCreature: Phyrexian Altar ("Sacrifice a creature: Add one mana of any color") pays {1}{B}{B} beside a Swamp
// with two of three creatures, the player's choice; with three Swamps it takes none.
func TestAltarAsksWhichCreature(t *testing.T) {
	deck := []cardset.Entry{{Name: "Phyrexian Altar", Count: 1}, {Name: "Swamp", Count: 4}, {Name: "Plains", Count: 1}, {Name: "Llanowar Elves", Count: 1},
		{Name: "Elvish Mystic", Count: 1}, {Name: "Fyndhorn Elves", Count: 1}, {Name: "Phyrexian Arena", Count: 1}}
	for _, swamps := range []int{1, 3} {
		sc, id := newSetScenTweak(t, "hosted-cmdr", deck, nil)
		sc.s.SetPlanFees(true)
		var elves []Obj
		for _, n := range []string{"Llanowar Elves", "Elvish Mystic", "Fyndhorn Elves"} {
			o := sc.perm(id[n], 0)
			sc.s.perms[sc.slot(o)].flags |= pfTapped
			elves = append(elves, o)
		}
		sc.perm(id["Phyrexian Altar"], 0)
		for range swamps {
			sc.perm(id["Swamp"], 0)
		}
		sc.hand(id["Phyrexian Arena"], 0)
		a, ok := playAt(sc.s, id["Phyrexian Arena"], AkCast)
		if !ok {
			t.Fatalf("%d Swamps: not offered", swamps)
		}
		sc.s.Apply(a)
		var d Decision
		sc.s.StepInto(&d)
		asked := 0
		for d.Kind == DkChoose && d.Sub == ChCostSacrifice {
			asked++
			sc.s.Apply(d.Options[d.N-1]) // the last in battlefield order, which no search would pick
			sc.s.StepInto(&d)
		}
		want := 0
		if swamps == 1 {
			want = 2
		}
		if asked != want || sc.s.sp != 1 || want == 2 && sc.s.objs[elves[0]].zone != kop.ZoneBattlefield {
			t.Errorf("%d Swamps: %d questions, want %d; %d on the stack; the first Elf in zone %d", swamps, asked, want, sc.s.sp, sc.s.objs[elves[0]].zone)
		}
	}
}
