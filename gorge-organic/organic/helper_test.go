package organic

import (
	"bytes"
	"fmt"
	"os"
	"runtime"
	"slices"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// These need the files of Battlesphere's bots (a folder with the paths of its play/battlesphere.json) and the engine's cards:
//
//	HELPER_DATA=<folder> go test ./organic -run Helper

func helperArena(t *testing.T, set string, helper bool) *Arena {
	t.Helper()
	data := os.Getenv("HELPER_DATA")
	if data == "" {
		t.Skip("HELPER_DATA not set")
	}
	cards := os.Getenv("HELPER_CARDS")
	if cards == "" {
		cards = testutil.CorpusDirOrSkip(t)
	}
	ac := ArenaConfig{CardsDir: cards, GoThreads: 1, PlayoutTau: 0.0067, StopZ: 2, StopEq: 0.005, StopStep: 8, LookTau: 0.03,
		LookK: 1, CacheMB: 4, LookCacheMB: 4, PlayoutBatch: true, CacheKey128: true, DropZ: 2, FairShare: 1}
	ac.BottomRule = data + "/organic/runs/200-mulligan/bottom_fit/bottom_rule.json"
	if set == "mh3" { // the MH3 bot of battlesphere.json, K2
		ac.UnbiasedDeal, ac.SeenWorlds, ac.StallSkip = true, true, true
		ac.Set, ac.CardsCompat, ac.PlCtr, ac.PartialBelief = "fdnblbmh3", "fdn,fdnblb", true, true
		ac.Playout, ac.LookBatch = 64, true
		pool := data + "/draft-zero/data/gorge-mh3"
		ac.Belief, ac.BeliefPool, ac.Deck = 40, pool+"/pool.tsv", pool+"/decks/MH3_top_00022_WU.json"
		ac.GoNet = data + "/organic/runs/301-mh3-joint-more/K2/final.orgw"
		ac.OpenRule = data + "/organic/runs/313-mh3-opening/mh3-k2/open_rule_3950f871bf45.json"
	} else { // the Foundations bot, a10, but for its limit on network asks (asksBoth)
		ac.Playout = 56
		pool := data + "/draft-zero/data/gorge"
		ac.Belief, ac.BeliefPool, ac.Deck = 400, pool+"/pool.tsv", pool+"/decks/FDN_top_00004_RG.json"
		ac.GoNet = data + "/organic/runs/305-crown-206/final/net.orgw"
		ac.OpenRule = data + "/organic/runs/305-crown-206/final/open_rule_23bb195e9fd2.json"
		ac.UnbiasedDeal, ac.LookExt, ac.LookExtCombatCap = true, true, 4
		ac.LookExtRule = map[string]float64{"priority": 0.95, "attackers": 0.95, "blockers": 0.95, "target": 0.95, "choose": 0.95}
	}
	if helper {
		ac.PlayoutRows = 64
	}
	net, err := LoadGoNet(ac.GoNet)
	if err != nil {
		t.Fatal(err)
	}
	a, err := NewArena(ac, &netEval{n: net})
	if err != nil {
		t.Fatal(err)
	}
	return a
}

type netEval struct {
	n  *GoNet
	sc GoScratch
}

func (g *netEval) Eval(r Row, logits []float32) (float32, error) {
	return g.n.ForwardDeck(&g.sc, r.TokF, r.TokI, r.NTok, r.GloF, r.GloI, r.OptI, r.OptF, r.NOpt, r.DeckI, r.DeckN, logits), nil
}

// helperMoves plays searches of one fixed game with a, and gives each search's choice and exact score sums.
func helperMoves(t *testing.T, a *Arena, searches int) (moves []string) {
	t.Helper()
	bel := a.Belief()
	var tbl *kop.Table
	var ids [][]kop.CardID
	var err error
	for n := len(bel); ; n /= 2 { // MH3's lists do not all fit one table
		if tbl, ids, err = a.e.set.MatchupN(bel[:n]); err == nil {
			break
		}
		if n < 2 {
			t.Fatal(err)
		}
	}
	dirac.Register(tbl)
	var g [2]*ArenaGame
	for p := range g {
		if g[p], err = a.NewGame(tbl, 1, uint64(5+p)); err != nil {
			t.Fatal(err)
		}
		if !g[p].Searched {
			t.Fatal("the seat does not search")
		}
	}
	a.e.pickHook = func(_ int, act dirac.Action, q []float64) {
		moves = append(moves, fmt.Sprintf("%v %x", act, q))
	}
	var s dirac.State
	var d dirac.Decision
	s.Init(tbl, ids[0], ids[1], 245, dirac.Config{NoElide: true, Mulligans: 2})
	for len(moves) < searches {
		if s.StepInto(&d); d.Kind == dirac.DkNone || s.Over() {
			break
		}
		act, err := g[d.Player].Pick(&s, &d)
		if err != nil {
			t.Fatal(err)
		}
		s.Apply(act)
		time.Sleep(time.Millisecond) // the helper's answer about the table arrives between moves
	}
	return moves
}

// helped gives a a helper whose messages to a pass through change (nil: dropped).
func helped(t *testing.T, a, b *Arena, change func([]byte) []byte) *Helper {
	var main, side *Link
	main = NewLink(func(m []byte) { side.Receive(bytes.Clone(m)) })
	side = NewLink(func(m []byte) {
		if m = change(bytes.Clone(m)); m != nil {
			main.Receive(m)
		}
	})
	h := a.UseHelper(main, "x")
	go b.ServeHelper(side, "x", runtime.Gosched, func() bool { return healthy })
	time.Sleep(50 * time.Millisecond)
	return h
}

var healthy = true

func as(m []byte) []byte { return m }

// TestHelperSameMoves: with a helper every search ends with the same choice and the same score sums, to the last bit.
func TestHelperSameMoves(t *testing.T) {
	for _, set := range []string{"fdn", "mh3"} {
		t.Run(set, func(t *testing.T) {
			t.Parallel()
			a, b := helperArena(t, set, false), helperArena(t, set, true)
			n := map[string]int{"fdn": 40, "mh3": 12}[set] // MH3's are slow natively
			alone := helperMoves(t, a, n)
			h := helped(t, a, b, as)
			both := helperMoves(t, a, n)
			if !slices.Equal(alone, both) {
				t.Fatal("different moves or scores")
			}
			if h.State() != "on" || h.St.Lates != 0 || h.St.Helped < int64(len(both))-5 || h.St.Remote*5 < h.St.Jobs*2 {
				t.Fatalf("%d searches: state %q, %+v", len(both), h.State(), h.St)
			}
			t.Logf("%d searches, %+v", len(both), h.St)
		})
	}
}

// TestHelperFails: whatever goes wrong with the helper, the moves are those of one engine and it is given up.
func TestHelperFails(t *testing.T) {
	a := helperArena(t, "fdn", false)
	b := helperArena(t, "fdn", true)
	alone := helperMoves(t, a, 12)
	results := 0
	var l *Link
	for name, change := range map[string]func([]byte) []byte{
		"silent": func(m []byte) []byte {
			if m[0] == msgResults {
				if results++; results > 3 {
					return nil
				}
			}
			return m
		},
		"wrong": func(m []byte) []byte {
			if m[0] == msgResults {
				if results++; results > 3 {
					for i := 5; i+13 <= len(m); i += 13 {
						m[i+5] ^= 1 // the last bit of every score
					}
				}
			}
			return m
		},
		"gone": func(m []byte) []byte {
			if m[0] == msgResults {
				if results++; results > 3 {
					l.Close()
					return nil
				}
			}
			return m
		},
		"unhealthy": as,
		"other version": func(m []byte) []byte {
			if m[0] == msgHello {
				m[1] ^= 1
			}
			return m
		},
	} {
		t.Run(name, func(t *testing.T) {
			results, healthy = 0, name != "unhealthy"
			defer func() { healthy = true }()
			h := helped(t, a, b, change)
			l = h.l
			told := ""
			h.Dropped = func(why string) { told = why }
			if !slices.Equal(alone, helperMoves(t, a, 12)) {
				t.Error("different moves or scores")
			}
			if h.off == "" || told != h.off {
				t.Errorf("still in use: %+v", h.St)
			}
			t.Log(h.off)
		})
		b = helperArena(t, "fdn", true) // the last one still serves its link
	}
}

// TestAsksBoth: the limit on asks counts the helper's games at this engine's price, and is exact without a helper.
func TestAsksBoth(t *testing.T) {
	po := &playout{workers: []*poWorker{{}}}
	po.workers[0].st.GoEvals = 900
	for _, c := range []struct {
		all, here int
		want      int64
	}{{0, 0, 900}, {40, 40, 900}, {40, 20, 1800}, {40, 21, 1714}} {
		if po.jobsAll, po.jobsHere = c.all, c.here; po.asksBoth() != c.want {
			t.Errorf("%d games, %d here: %d asks, want %d", c.all, c.here, po.asksBoth(), c.want)
		}
	}
}

// TestHelperRefusesRubbish: cut or altered messages never panic, and a position of another table is refused.
func TestHelperRefusesRubbish(t *testing.T) {
	b := helperArena(t, "fdn", true)
	h := &helperServer{a: b, l: NewLink(func([]byte) {}), yield: runtime.Gosched, healthy: func() bool { return true }, done: map[jobKey]bool{}}
	tbl, ids, err := b.e.set.MatchupN(b.Belief()[:2])
	if err != nil {
		t.Fatal(err)
	}
	var s dirac.State
	s.Init(tbl, ids[0], ids[1], 1, dirac.Config{})
	raw := s.AppendRaw(nil)
	var back dirac.State
	if err := back.LoadRaw(tbl, raw); err != nil || !back.SameGame(&s) {
		t.Fatalf("a position does not come back the same: %v", err)
	}
	for _, n := range []int{0, 5, 12, len(raw) - 1} {
		if back.LoadRaw(tbl, raw[:n]) == nil {
			t.Errorf("%d of %d bytes accepted", n, len(raw))
		}
	}
	for _, k := range []byte{msgGame, msgSearch, msgQueue, msgStop, 'z'} {
		for _, n := range []int{0, 3, 8, 40} {
			h.handle(append([]byte{k}, make([]byte, n)...))
			h.work()
		}
	}
}
