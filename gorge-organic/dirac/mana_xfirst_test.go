package dirac

import (
	"fmt"
	"slices"
	"testing"
)

// xAnswers casts option a on a copy of s, answering every other question at random, once for each X on offer. It returns the X
// offered, the permanents tapped or gone when X is asked, and what went wrong.
func xAnswers(s *State, a Action, seed uint64) (xs []int, spent int, bad string) {
	defer func() {
		if e := recover(); e != nil {
			bad = fmt.Sprint(a.Kind(), " x ", xs, " panics: ", e)
		}
	}()
	untapped := func(s *State) (n int) {
		for m := s.ctrlM[0]; m.any(); m = m.rest() {
			if s.perms[m.first()].flags&pfTapped == 0 {
				n++
			}
		}
		return n
	}
	for i := 0; i == 0 || i < len(xs); i++ {
		w, q := new(State), coverRNG(seed)
		w.CopyFrom(s)
		before, undos := untapped(w), w.undos
		w.Apply(a)
		var d Decision
		x := -1
		for range 60 {
			if w.StepInto(&d); d.Kind == DkPriority || d.Kind == DkNone || d.Player != 0 {
				break
			}
			b := d.Options[q.n(int(d.N))]
			if d.Kind == DkChoose && d.Sub == ChX {
				if i == 0 {
					for _, o := range d.Options[:d.N] {
						xs = append(xs, int(o.Mode()))
					}
					spent = before - untapped(w)
				}
				b = d.Options[i]
				x = int(b.Mode())
			}
			w.Apply(b)
		}
		if w.undos != undos || w.g.stalled != 0 {
			return xs, spent, fmt.Sprintf("%v mode %d: X = %d of %v is taken back (stall %d)", a.Kind(), a.Mode(), x, xs, w.g.stalled)
		}
	}
	return xs, spent, ""
}

// TestXIsChosenFirst: an {X} spell asks for X with nothing tapped (CR 601.2b, 601.2g), offers every X it offers when all the
// mana is made first, and can be paid at each of them. Boards are random, sources with costs of their own included.
func TestXIsChosenFirst(t *testing.T) {
	spells := []string{"Nyxborn Hydra", "Wrath of the Skies", "Decree of Justice", "Kozilek's Command", "Meltdown", "Exsanguinate",
		"Genesis Wave", "Wildwood Scourge", "Goblin Negotiation", "Mockingbird", "Stargaze", "For the Common Good"}
	srcs := []string{"Forest", "Forest", "Plains", "Swamp", "Mountain", "Island", "Worn Powerstone", "Solar Transformer", offerTreasure, "c_0_1_eldrazi_spawn_sac",
		"Barbarian Ring", "Phyrexian Tower", "Llanowar Elves", "Path of Annihilation", "Fanatic of Rhonas", "Archway of Innovation", "Dismal Backwater", "Serra Angel"}
	r := coverRNG(7)
	cast := map[string]int{}
	defer func() { DebugXTapsFirst = false }()
	for g := range coverEnv("X_BOARDS", 2000) {
		spell := spells[g%len(spells)]
		var board []string
		hand, grave := []string{spell}, []string(nil)
		if g%3 == 0 && slices.Contains([]string{"Nyxborn Hydra", "Wildwood Scourge", "Mockingbird"}, spell) {
			board, hand, grave = []string{"Muldrotha, the Gravetide"}, nil, hand // cast from the graveyard
		}
		for range 2 + r.n(7) {
			board = append(board, srcs[r.n(len(srcs))])
		}
		life, energy := 2+r.n(20), uint8(r.n(4))
		var xs [2][][]int
		for i, first := range []bool{true, false} {
			DebugXTapsFirst = first
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, board, hand, grave)
			s := sc.s
			s.pl[0].life, s.g.energy[0] = int16(life), energy
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			var d Decision
			s.StepInto(&d)
			for _, a := range slices.Clone(d.Options[:d.N]) {
				if a.Kind() == AkPass || a.Kind() == AkPlayLand || a.Kind() == AkActivate || s.objs[Obj(a.Source())].card != id[spell] {
					continue
				}
				x, spent, bad := xAnswers(s, a, uint64(g))
				xs[i] = append(xs[i], x)
				if first {
					continue
				}
				if bad != "" {
					t.Errorf("%s, %v at %d life, %d energy: %s", spell, board, life, energy, bad)
				} else if len(x) != 0 {
					cast[spell]++
					// (a coloured pip only a second mana ability pays is made before the spell is cast)
					if spent != 0 && !(energy != 0 && slices.Contains(board, "Solar Transformer") || slices.Contains(board, "Phyrexian Tower")) {
						t.Errorf("%s, %v: %d sources are spent when X is asked", spell, board, spent)
					}
				}
			}
		}
		for i, x := range xs[0] {
			for _, v := range x {
				if i >= len(xs[1]) || !slices.Contains(xs[1][i], v) {
					t.Errorf("%s, %v at %d life, %d energy: X %v, all mana first %v", spell, board, life, energy, xs[1], xs[0])
					break
				}
			}
		}
	}
	for _, n := range spells {
		if cast[n] < 10 {
			t.Errorf("%s was cast %d times", n, cast[n])
		}
	}
}

// TestBestowXNeedsNoPrefix: Path of Annihilation lets two Writhing Chrysalis and two Eldrazi Spawns tap for any colour, which pays
// Nyxborn Hydra's bestow ({X}{G}{G}) up to X = 2 with the creature it enchants among those tapped (CR 601.2c, 601.2g). The search for
// mana made before a cast gives up on that many colours, and the cast needs none.
func TestBestowXNeedsNoPrefix(t *testing.T) {
	defer func() { DebugXNeedsSearch = false }()
	for _, search := range []bool{false, true} {
		DebugXNeedsSearch = search
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			if notSolver(cfg, search) {
				continue
			}
			sc, id := offerScen(t, cfg, []string{"Path of Annihilation", "Writhing Chrysalis", "Writhing Chrysalis", offerSpawn, offerSpawn}, []string{"Nyxborn Hydra"}, nil)
			s := sc.s
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				s.perms[m.first()].flags &^= pfTapped | pfSick
			}
			a, ok := playAt(s, id["Nyxborn Hydra"], AkBestow)
			if ok == search {
				t.Errorf("offerAll %d, searched %v: offered %v", cfg.OfferAll, search, ok)
			}
			if ok && !finishPlay(s, a) {
				t.Errorf("offerAll %d: taken back", cfg.OfferAll)
			}
		}
	}
}
