package aline

import (
	"math/rand/v2"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/search"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// servedGames plays random games as the seat answers them (walk), and calls
// visit with the served position at every decision and before every kernel pick.
func servedGames(t *testing.T, n int, names map[string]int, pick func(game int, s *dirac.State, d *dirac.Decision) dirac.Action) {
	t.Helper()
	reg := testutil.CorpusRegistry(t)
	e, err := adapter.New([]string{"fdnblbmh3"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	var deck []*cards.Card
	for name, k := range names {
		c, ok := reg.Lookup(name)
		if !ok {
			t.Fatalf("no card %q in the corpus", name)
		}
		for range k {
			deck = append(deck, c)
		}
	}
	for i := range n {
		gm, err := e.New(game.Config{Seed: uint64(4100 + i), Names: []string{"p0", "p1"}, Mulligans: 1, Decks: [][]*cards.Card{deck, deck}, AutoTrample: true})
		if err != nil {
			t.Fatal(err)
		}
		g := gm.(*adapter.Game)
		for k := 0; g.Pending() != nil && k < 1500; k++ {
			d := *g.Pending()
			in, err := walk(g, &d, func(s *dirac.State, kd *dirac.Decision) (dirac.Action, error) {
				return pick(i, s, kd), nil
			})
			if err == nil {
				err = g.Submit(in)
			}
			if err != nil {
				if in, err = fallback(g, &d); err != nil {
					t.Fatal(err)
				}
			}
		}
	}
}

// seenDeck scries, surveils, digs, searches a library and shuffles it, and takes
// a card from a revealed hand.
var seenDeck = map[string]int{"Lightshell Duo": 8, "Uncharted Voyage": 6, "Pilfer": 8, "Serum Visionary": 6, "Evolving Wilds": 8, "Island": 12, "Swamp": 12}

// hiddenSeen is what each seat knows of each player's hand and library.
func hiddenSeen(s *dirac.State) (out [2][2][]dirac.Obj) {
	var o [dirac.MaxObj]dirac.Obj
	var c [dirac.MaxObj]dirac.CardID
	for p := range uint8(2) {
		for seat := range uint8(2) {
			out[p][seat] = slices.Clone(o[:s.SeenHidden(p, seat, o[:], c[:])])
		}
	}
	return out
}

// TestServedGameMarksWhatMatchesMark: at every decision of a served game each
// seat knows the hidden cards it knows in the match engine, which marks them
// with organic.NoteSeen after every kernel step.
func TestServedGameMarksWhatMatchesMark(t *testing.T) {
	var ref dirac.State
	var rd dirac.Decision
	last, marks, r := -1, 0, rand.New(rand.NewPCG(3, 7))
	servedGames(t, 12, seenDeck, func(gm int, s *dirac.State, d *dirac.Decision) dirac.Action {
		if gm != last {
			last = gm
			ref.CopyFrom(s)
		}
		ref.StepInto(&rd)
		organic.NoteSeen(&ref, &rd)
		if rd.Kind != d.Kind || rd.Player != d.Player || rd.N != d.N {
			t.Fatalf("the two games parted: %v of player %d, %v of player %d", d.Kind, d.Player, rd.Kind, rd.Player)
		}
		got, want := hiddenSeen(s), hiddenSeen(&ref)
		for p := range want {
			for seat := range want[p] {
				marks += len(want[p][seat])
				if !slices.Equal(got[p][seat], want[p][seat]) {
					t.Fatalf("game %d turn %d: of player %d's hidden cards seat %d has seen %v, in the match engine %v", gm, s.Turn(), p, seat, got[p][seat], want[p][seat])
				}
			}
		}
		i := r.IntN(int(d.N))
		ref.Apply(rd.Options[i])
		return d.Options[i]
	})
	if marks == 0 {
		t.Fatal("no game showed a hidden card")
	}
}

// TestServedGameSeenCardsStayWithTheirSeat: what a choice shows one seat is kept
// in the worlds dealt for that seat and re-dealt in the other's, and is
// forgotten once the library is shuffled.
func TestServedGameSeenCardsStayWithTheirSeat(t *testing.T) {
	opts := search.DefaultOptions()
	opts.KeepSeen = true
	dealer := search.NewSearcher(opts, nil, nil)
	r := rand.New(rand.NewPCG(5, 7))
	var world, plain dirac.State
	var viewer map[dirac.Obj]uint8 // hidden cards a choice showed one seat, by this test's own book-keeping
	var both map[dirac.Obj]bool    // cards that have lain in a public zone since their library's last shuffle: both seats know them
	var searched [2]bool           // a library search is being resolved; a shuffle ends it
	last, ownTop, oppHand, private, shuffles := -1, 0, 0, 0, 0
	servedGames(t, 12, seenDeck, func(gm int, s *dirac.State, d *dirac.Decision) dirac.Action {
		if gm != last {
			last, viewer, both, searched = gm, map[dirac.Obj]uint8{}, map[dirac.Obj]bool{}, [2]bool{}
		}
		me := d.Player
		searching := d.Kind == dirac.DkChoose && d.Sub == dirac.ChGenSearch
		looking := d.Kind == dirac.DkChoose && (d.Sub == dirac.ChScry || d.Sub == dirac.ChSurveil || d.Sub == dirac.ChArrange)
		for p := range uint8(2) {
			if !searched[p] || searching && me == p {
				continue
			}
			searched[p] = false
			if looking {
				continue
			}
			shuffles++
			for o := range dirac.Obj(dirac.MaxObj) {
				if s.ObjZone(o) == kop.ZoneLibrary && s.ObjOwner(o) == p && (s.Known(o, 0) || s.Known(o, 1)) {
					t.Fatalf("game %d: a card of player %d's shuffled library still counts as seen", gm, p)
				}
			}
		}
		if searching {
			searched[me] = true
			for o := range dirac.Obj(dirac.MaxObj) {
				if s.ObjZone(o) == kop.ZoneLibrary && s.ObjOwner(o) == me {
					delete(viewer, o)
					delete(both, o)
				}
			}
		}
		for o := range dirac.Obj(dirac.MaxObj) {
			if z := s.ObjZone(o); z != kop.ZoneNone && z != kop.ZoneLibrary && z != kop.ZoneHand {
				delete(viewer, o)
				both[o] = true
			}
		}
		for _, a := range d.Options[:d.N] {
			if a.Kind() != dirac.AkChoose || int(a.Source()) >= dirac.MaxObj {
				continue
			}
			o := dirac.Obj(a.Source())
			switch {
			case looking && s.ObjZone(o) == kop.ZoneLibrary && !both[o]:
				viewer[o] = me
			case d.Sub == dirac.ChDiscard && s.ObjZone(o) == kop.ZoneHand && s.ObjOwner(o) != me:
				for _, h := range s.HandObjs(s.ObjOwner(o)) {
					viewer[h] = me // the whole hand is revealed; its owner knows it as well
				}
			}
		}
		for o, seat := range viewer {
			owner := s.ObjOwner(o)
			if !s.Known(o, seat) {
				t.Fatalf("game %d turn %d: seat %d was shown a card of player %d's and it isn't marked", gm, s.Turn(), seat, owner)
			}
			if owner != seat || s.ObjZone(o) == kop.ZoneLibrary {
				a, b := r.Uint64(), r.Uint64()
				world.CopyFrom(s)
				dealer.DealWorld(&world, seat, a, b)
				if world.ObjCard(o) != s.ObjCard(o) {
					t.Fatalf("game %d turn %d: a world for seat %d lost a card it was shown", gm, s.Turn(), seat)
				}
				if owner == seat {
					ownTop++
				} else {
					oppHand++
				}
			}
			if owner != seat {
				continue
			}
			// only its owner has seen it: to the other seat the mark must not exist
			if s.Known(o, 1-seat) {
				t.Fatalf("game %d turn %d: seat %d knows a card only seat %d was shown", gm, s.Turn(), 1-seat, seat)
			}
			a, b := r.Uint64(), r.Uint64()
			world.CopyFrom(s)
			plain.CopyFrom(s)
			plain.SeenForget(o)
			dealer.DealWorld(&world, 1-seat, a, b)
			dealer.DealWorld(&plain, 1-seat, a, b)
			for q := range dirac.Obj(dirac.MaxObj) {
				if world.ObjZone(q) != kop.ZoneNone && world.ObjCard(q) != plain.ObjCard(q) {
					t.Fatalf("game %d turn %d: seat %d's look changed a world dealt for seat %d", gm, s.Turn(), seat, 1-seat)
				}
			}
			private++
		}
		return d.Options[r.IntN(int(d.N))]
	})
	t.Logf("worlds with a seen card kept: %d in the own library, %d in the opponent's hand; worlds blind to the other's look: %d; shuffles: %d",
		ownTop, oppHand, private, shuffles)
	if ownTop == 0 || oppHand == 0 || private == 0 || shuffles == 0 {
		t.Fatal("the games never came to one of these")
	}
}
