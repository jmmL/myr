package organic

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/search"
)

// TestSeenCardsStayInWorlds (exp 193, search worlds): random self-play on the sample decks; at every real decision,
// for both seats, a dealt world keeps each hidden card the seat has seen (a scried or surveilled card kept on top, a
// card it put back, a card it watched go to a hand or library) where it lies, while the cards it has not seen are still
// re-dealt; and a choice that names library cards (scry, surveil, dig) can be played in every world (no PoMiss).
// The old dealer (the default; Options.KeepSeen off) loses seen cards, which is what the test would catch.
func TestSeenCardsStayInWorlds(t *testing.T) {
	const B = 64
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 80), Batch: B, Seed: 5, Mulligans: 2})
	newOpts := search.DefaultOptions()
	newOpts.KeepSeen = true
	newDealer := search.NewSearcher(newOpts, nil, nil)
	oldDealer := search.NewSearcher(search.DefaultOptions(), nil, nil)
	var w dirac.State
	var wd dirac.Decision
	actions := make([]int32, B)
	var rng uint64 = 17
	var known, ownLib, oppHand, kept, oldLost, moved, libChoices, misses, oldMisses int
	for step := 0; step < 1500; step++ {
		for i := range actions {
			actions[i] = 0
			if b.Active[i] != 1 {
				continue
			}
			s, d := e.SlotState(i)
			libChoice := d.Kind == dirac.DkChoose && (d.Sub == dirac.ChScry || d.Sub == dirac.ChSurveil || d.Sub == dirac.ChArrange)
			for seat := uint8(0); seat < 2; seat++ {
				for _, old := range []bool{false, true} {
					dl := newDealer
					if old {
						dl = oldDealer
					}
					rng = splitmix(rng)
					w.CopyFrom(s)
					dl.DealWorld(&w, seat, rng, splitmix(rng))
					for o := dirac.Obj(0); o < dirac.MaxObj; o++ {
						z := s.ObjZone(o)
						if z != kop.ZoneLibrary && z != kop.ZoneHand {
							continue
						}
						if z == kop.ZoneHand && s.ObjOwner(o) == seat {
							continue // the seat's own hand is never re-dealt
						}
						same := w.ObjCard(o) == s.ObjCard(o)
						if !s.Known(o, seat) {
							if !same && !old {
								moved++
							}
							continue
						}
						if old {
							if !same {
								oldLost++
							}
							continue
						}
						known++
						if z == kop.ZoneLibrary && s.ObjOwner(o) == seat {
							ownLib++
						}
						if z == kop.ZoneHand {
							oppHand++
						}
						if !same {
							t.Fatalf("step %d slot %d seat %d: seen %v card %d became %d in a world", step, i, seat, z,
								s.ObjCard(o), w.ObjCard(o))
						}
						kept++
					}
					if libChoice && seat == d.Player {
						w.StepInto(&wd)
						for _, a := range d.Options[:d.N] {
							if _, ok := matchMove(s, &w, &wd, a); !ok {
								if old {
									oldMisses++
								} else {
									misses++
								}
							}
						}
						if !old {
							libChoices++
						}
					}
				}
			}
			rng = splitmix(rng)
			actions[i] = int32(rng % uint64(b.NOpt[i]))
		}
		if err := e.Step(actions); err != nil {
			t.Fatal(err)
		}
	}
	t.Logf("seen hidden cards checked %d (own library %d, opponent's hand %d), kept %d; unseen re-dealt %d; "+
		"library choices %d, misses %d (old dealer: %d misses, %d seen cards lost)", known, ownLib, oppHand, kept, moved,
		libChoices, misses, oldMisses, oldLost)
	if ownLib == 0 || oppHand == 0 || libChoices == 0 {
		t.Fatalf("the sample games never exercised seen cards (own library %d, opponent hand %d, library choices %d)",
			ownLib, oppHand, libChoices)
	}
	if moved == 0 {
		t.Fatal("worlds re-dealt nothing the seat has not seen")
	}
	if misses != 0 {
		t.Fatalf("%d library-choice options could not be played in a world", misses)
	}
	if oldLost == 0 {
		t.Fatal("the old dealer kept every seen card: the test cannot tell the two apart")
	}
}
