package dirac

import (
	"errors"
	"fmt"
	"slices"
	"sync"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// stressCards are the cards whose plays PlayAllConfig adds or pays in unusual
// ways: escape, retrace, improvise, convoke, affinity, emerge, granted
// abilities, sources that sacrifice, and filters.
var stressCards = []string{"Fishing Pole", "Fiend Artisan", "Kappa Cannoneer", "Solar Transformer", "Glimpse the Impossible",
	"Basking Broodscale", "Drossclaw", "Llanowar Elves", "Phlage, Titan of Fire's Fury", "Six", "Fledgling Dragon",
	"Archway of Innovation", "Party Thrasher", "Path of Annihilation", "Idol of False Gods", "Nadier's Nightblade",
	"Writhing Chrysalis", "Eldrazi Repurposer", "Fanatic of Rhonas", "Consign to Memory", "Inventor's Axe", "Junk Diver",
	"Spawn-Gang Commander", "Chthonian Nightmare", "Clement, the Worrywort", "Three Tree Mascot", "Phyrexian Tower",
	"Muldrotha, the Gravetide", "Frogmite", "Goldvein Pick", "Barkform Harvester", "Manifold Mouse", "Solemn Simulacrum",
	"Twisted Riddlekeeper", "Drowner of Truth", "Flare of Denial", "Deep Analysis", "Etherium Pteramander", "Urza's Incubator",
	"Blasphemous Edict", "Charitable Levy", "Flare of Malice", "Flare of Duplication", "Metastatic Evangelist", "Frogmyr Enforcer",
	"Cruelclaw's Heist", "Abstruse Appropriation", "Wrath of the Skies", "Nyxborn Hydra", "Paradise Druid", "Bloom Tender"}

type stressStats struct {
	games, dec, added, lines, back int
	bad                            []string
}

// TestOfferStress plays decks of four copies of a few stressCards. Every play
// PlayAllConfig adds is played out ten times with random answers: none may
// panic, and none may be taken back once begun (the values and taps no payment
// covers are not offered). A menu may not change when the cards its player
// cannot see are dealt again. Half of the games elide forced decisions, as the
// bot environment does. COVER_GAMES sizes it.
func TestOfferStress(t *testing.T) {
	games := coverEnv("COVER_GAMES", 1000)
	if testing.Short() {
		games = min(games, 100)
	}
	workers := coverEnv("COVER_WORKERS", 4)
	for _, pool := range []string{"fdn", "fdnblbmh3"} {
		t.Run(pool, func(t *testing.T) {
			set, names := coverPool(t, pool, "")
			var cards []string
			for _, n := range stressCards {
				if slices.Contains(names, n) {
					cards = append(cards, n)
				}
			}
			if pool == "fdn" { // the pool has few of them: any cards beside Fishing Pole and Fiend Artisan
				cards = names
			}
			var all stressStats
			var mu sync.Mutex
			var wg sync.WaitGroup
			for wk := 0; wk < workers; wk++ {
				wg.Add(1)
				go func() {
					defer wg.Done()
					var st stressStats
					for g := wk; g < games; g += workers {
						stressGame(set, cards, g, &st)
					}
					mu.Lock()
					defer mu.Unlock()
					all.games += st.games
					all.dec += st.dec
					all.added += st.added
					all.lines += st.lines
					all.back += st.back
					all.bad = append(all.bad, st.bad...)
				}()
			}
			wg.Wait()
			t.Logf("%d games, %d priority decisions, %d added plays, %d lines, %d taken back", all.games, all.dec, all.added, all.lines, all.back)
			slices.Sort(all.bad)
			for i, b := range all.bad {
				if i == 20 {
					t.Errorf("and %d more", len(all.bad)-i)
					break
				}
				t.Error(b)
			}
		})
	}
}

func stressDeck(r *coverRNG, set cardset.Set, cards []string) []cardset.Entry {
	basics := [5]string{"Plains", "Island", "Swamp", "Mountain", "Forest"}
	need := [5]int{}
	var e []cardset.Entry
	for len(e) < 7 {
		n := cards[r.n(len(cards))]
		if len(e) == 0 && r.n(2) == 0 {
			n = "Fishing Pole"
		}
		if len(e) == 1 && r.n(3) == 0 {
			n = "Fiend Artisan"
		}
		if slices.ContainsFunc(e, func(x cardset.Entry) bool { return x.Name == n }) {
			continue
		}
		i, _ := set.Lookup(n)
		if set.Def(i).Types&kop.TBasic != 0 {
			continue
		}
		for c := range need {
			need[c] += int(set.Def(i).Cost.Pips[c])
		}
		e = append(e, cardset.Entry{Name: n, Count: 3})
	}
	for k := 0; k < 3; k++ { // the three colours asked for most
		best := 0
		for c := range need {
			if need[c] > need[best] {
				best = c
			}
		}
		e = append(e, cardset.Entry{Name: basics[best], Count: 7 - k})
		need[best] = -1
	}
	return e
}

func stressGame(set cardset.Set, cards []string, g int, st *stressStats) {
	r := coverRNG(0x777000 + g)
	var tbl *kop.Table
	var a, b []CardID
	for err := error(errors.New("no decks yet")); err != nil; {
		tbl, a, b, err = set.Matchup(stressDeck(&r, set, cards), stressDeck(&r, set, cards))
	}
	defer ReleaseTable(tbl)
	cfg := PlayAllConfig()
	cfg.NoElide = g%2 == 0
	s, w := new(State), new(State)
	s.Init(tbl, a, b, uint64(g), cfg)
	st.games++
	n, what := 0, "the game"
	s0 := new(State)
	defer func() {
		if x := recover(); x != nil {
			func() {
				defer func() {
					if recover() != nil {
						what += " (also with OfferAll off)"
					}
				}()
				s0.offerM = 0
				var d Decision
				s0.StepInto(&d)
			}()
			st.bad = append(st.bad, fmt.Sprintf("game %d step %d: %s: %v", g, n, what, x))
		}
	}()
	var d, f Decision
	for ; n < coverMaxSteps; n++ {
		what = "the game"
		s0.CopyFrom(s)
		s.StepInto(&d)
		if d.Kind == DkNone {
			return
		}
		p := d.Player
		if d.Kind == DkPriority {
			st.dec++
			w.CopyFrom(s)
			w.offerM = 0
			w.SetPlanFees(false)
			w.StepInto(&f)
			plain := coverOpts(&f)
			for _, x := range d.Options[:d.N] {
				if plain[x] {
					continue
				}
				st.added++
				name := tbl.Cards[s.objs[Obj(x.Source())].card].Name
				what = "playing out " + name
				for try := 0; try < 10; try++ {
					st.lines++
					w.CopyFrom(s)
					w.cfg |= cfgNoElide
					undos := w.undos
					w.Apply(x)
					trail := ""
					for i := 0; i < 80 && w.undos == undos; i++ {
						w.StepInto(&f)
						if f.Kind == DkPriority || f.Kind == DkNone {
							break
						}
						y := f.Options[r.n(int(f.N))]
						trail += fmt.Sprintf(" %d/%d:%d(%d)m%d", f.Sub, f.N, y.Kind(), y.Source(), y.Mode())
						w.Apply(y)
					}
					// StallRetraceGrant is the kernel's own stop once a card it
					// can't retrace lies in the graveyard beside Six, however
					// it got there (here: sacrificed for a cost)
					if w.undos != undos || w.g.stalled != 0 && w.g.stalled != StallRetraceGrant {
						st.back++
						st.bad = append(st.bad, fmt.Sprintf("game %d step %d: %s kind %d mode %d taken back or stopped (stall %d):%s\n      own board: %s",
							g, n, name, x.Kind(), x.Mode(), w.g.stalled, trail, coverBoard(s, p)))
						break
					}
				}
			}
			what = "the menu after a new deal"
			if n%4 == 0 {
				// the menu to compare with counts something as changed, as the
				// deal does: a play held back for having been reversed twice
				// with nothing changed since is listed again
				w.CopyFrom(s)
				var pool [MaxDeck + 8]CardID
				k := w.HiddenCards(1-p, pool[:])
				w.touchN++
				var same Decision
				w.StepInto(&same)
				w.CopyFrom(s)
				rr := coverRNG(uint64(g)<<20 + uint64(n))
				for i := k - 1; i > 0; i-- {
					j := rr.n(i + 1)
					pool[i], pool[j] = pool[j], pool[i]
				}
				w.DealHiddenOrdered(1-p, pool[:k])
				own := NewRand(uint64(g), uint64(n))
				w.RedealOwnLibrary(p, &own)
				w.touchN++ // with nothing hidden the deal writes nothing
				w.StepInto(&f)
				if !slices.Equal(f.Options[:f.N], same.Options[:same.N]) {
					st.bad = append(st.bad, fmt.Sprintf("game %d step %d: the menu depends on hidden cards: %v against %v\n      own board: %s\n      other board: %s", g, n, coverDiff(&same, &f, s), coverDiff(&f, &same, s), coverBoard(s, p), coverBoard(s, 1-p)))
				}
			}
		}
		i := r.n(int(d.N))
		if d.Kind == DkPriority {
			for j, o := range d.Options[:d.N] {
				if o.Kind() == AkPlayLand && r.n(4) > 0 {
					i = j
					break
				}
			}
		}
		s.Apply(d.Options[i])
	}
}

// coverDiff names the options of a that b lacks.
func coverDiff(a, b *Decision, s *State) (out []string) {
	for _, x := range a.Options[:a.N] {
		if !slices.Contains(b.Options[:b.N], x) {
			out = append(out, fmt.Sprintf("%s|%d|%d>%d", s.k().t.Cards[s.objs[Obj(x.Source())].card].Name, x.Kind(), x.Mode(), x.Target()))
		}
	}
	return out
}
