package aline

import (
	"bufio"
	"encoding/json"
	"fmt"
	"math/rand/v2"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/server/protocol"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

type zeroEval struct{}

func (zeroEval) Eval(organic.Row, []float32) (float32, error) { return 0, nil }

func envInt(k string, def int) int {
	if v, err := strconv.Atoi(os.Getenv(k)); err == nil {
		return v
	}
	return def
}

// teachRig loads a saved game (TEACH_REC, without extension; TEACH_DECKS), a network (TEACH_NET) and a closed list (TEACH_POOL).
type teachRig struct {
	eng  *adapter.Engine
	cfg  game.Config
	ins  []decision.Intent
	seat uint8
	a    *organic.Arena
	deck string
}

func newTeachRig(t *testing.T, rows int) *teachRig {
	rec := os.Getenv("TEACH_REC")
	if rec == "" {
		t.Skip("TEACH_REC not set")
	}
	var sc struct {
		Seed         uint64
		Names        []string
		Decks        []string
		Mulligans    int
		KeepBest     uint8 `json:"keep_best"`
		OpenDivide   uint8 `json:"open_divide"`
		HandTap      uint8 `json:"hand_tap"`
		AutoTrample  bool  `json:"auto_trample"`
		HandSmoother uint8 `json:"hand_smoother"`
		Seats        []struct{ Human bool }
	}
	b, err := os.ReadFile(rec + ".json")
	if err == nil {
		err = json.Unmarshal(b, &sc)
	}
	if err != nil {
		t.Fatal(err)
	}
	r := &teachRig{}
	f, err := os.Open(rec + ".intents")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	s := bufio.NewScanner(f)
	s.Buffer(make([]byte, 1<<20), 1<<24)
	for s.Scan() {
		var in decision.Intent
		if err := json.Unmarshal(s.Bytes(), &in); err != nil {
			t.Fatal(err)
		}
		r.ins = append(r.ins, in)
	}
	for i, x := range sc.Seats {
		if x.Human {
			r.seat = uint8(i)
		}
	}
	reg := testutil.CorpusRegistry(t)
	var decks [][]*cards.Card
	for _, id := range sc.Decks {
		_, d, err := deck.Load(reg, filepath.Join(os.Getenv("TEACH_DECKS"), id+".json"))
		if err != nil {
			t.Fatal(err)
		}
		decks = append(decks, d)
	}
	r.deck = filepath.Join(os.Getenv("TEACH_DECKS"), sc.Decks[0]+".json")
	ac := organic.ArenaConfig{Deck: r.deck, CardsDir: testutil.CorpusDirOrSkip(t), Set: "fdnblbmh3", CardsCompat: "fdn,fdnblb", PlCtr: true, Belief: 6625,
		BeliefPool: os.Getenv("TEACH_POOL"), PartialBelief: true, Playout: 1, PlayoutRows: rows, GoNet: os.Getenv("TEACH_NET"), GoThreads: 1,
		UnbiasedDeal: true, SeenWorlds: true}
	if os.Getenv("TEACH_SET") == "fdn" {
		ac.Set, ac.CardsCompat, ac.PlCtr, ac.Belief, ac.PartialBelief = "fdn", "", false, 28366, false
	}
	r.a, err = organic.NewArena(ac, zeroEval{})
	if err != nil {
		t.Fatal(err)
	}
	cs, err := cardset.ByName(ac.Set)
	if err != nil {
		t.Fatal(err)
	}
	extra := r.a.Belief()
	if fit := os.Getenv("TEACH_FIT"); ac.PartialBelief && fit != "" { // what CompatibleDecks takes a minute to find (webapp/go/fit)
		var idx []int
		b, err := os.ReadFile(fit)
		if err == nil {
			err = json.Unmarshal(b, &idx)
		}
		if err != nil {
			t.Fatal(err)
		}
		var some [][]cardset.Entry
		for _, i := range idx {
			some = append(some, extra[i])
		}
		extra = some
	} else if ac.PartialBelief {
		extra = adapter.CompatibleDecks(cs, nil, extra)
	}
	adapter.ExtraDecksBySet = map[string][][]cardset.Entry{ac.Set: extra}
	if r.eng, err = adapter.New([]string{"fdn", "fdnblbmh3"}, reg, dirac.SurfacePlay); err != nil {
		t.Fatal(err)
	}
	r.cfg = game.Config{Seed: sc.Seed, Names: sc.Names, Decks: decks, Mulligans: sc.Mulligans, KeepBest: sc.KeepBest, OpenDivide: sc.OpenDivide,
		HandTap: sc.HandTap, AutoTrample: sc.AutoTrample, HandSmoother: sc.HandSmoother}
	return r
}

func (r *teachRig) start(t *testing.T) *adapter.Game {
	gm, err := r.eng.New(r.cfg)
	if err != nil {
		t.Fatal(err)
	}
	return gm.(*adapter.Game)
}

// bots are K2 as Battlesphere has it, for both seats (TEACH_BOT is the folder of its opening rules; unset: the network alone).
func (r *teachRig) bots(t *testing.T) (out [2]*Seat) {
	dir := os.Getenv("TEACH_BOT")
	if dir == "" {
		return
	}
	a, err := organic.NewArena(organic.ArenaConfig{Deck: r.deck, CardsDir: testutil.CorpusDirOrSkip(t), Set: "fdnblbmh3", CardsCompat: "fdn,fdnblb", PlCtr: true,
		Belief: 6625, BeliefPool: os.Getenv("TEACH_POOL"), PartialBelief: true, Playout: 64, GoNet: os.Getenv("TEACH_NET"), GoThreads: 4,
		StopZ: 2, StopEq: 0.005, StopStep: 8, PlayoutTau: 0.0067, LookTau: 0.03, LookK: 1, CacheMB: 4, LookCacheMB: 4, PlayoutBatch: true, LookBatch: true,
		CacheKey128: true, DropZ: 2, FairShare: 1, UnbiasedDeal: true, SeenWorlds: true, StallSkip: true,
		OpenRule: filepath.Join(dir, "open_rule.json"), BottomRule: filepath.Join(dir, "bottom_rule.json")}, zeroEval{})
	if err != nil {
		t.Fatal(err)
	}
	for i := range out {
		out[i] = &Seat{name: "k2", arena: a, sims: 1, seed: r.cfg.Seed}
	}
	return
}

// words are a line's moves by card name.
func words(g *adapter.Game, l []organic.TeachMove) string {
	var out []string
	for _, m := range l {
		w := fmt.Sprintf("%d/%d", m.Kind, m.Mode)
		if int(m.Src) < len(g.Table().Cards) {
			w += " " + g.Table().CardName(m.Src)
		}
		if int(m.Tgt) < len(g.Table().Cards) {
			w += " -> " + g.Table().CardName(m.Tgt)
		} else if m.TgtObj >= 0 && m.Kind == dirac.AkTarget {
			w += fmt.Sprint(" -> ", m.TgtObj)
		}
		if m.Kind == dirac.AkPass {
			w = "pass"
		}
		out = append(out, w)
	}
	return strings.Join(out, " | ")
}

// The choices keep the game's card table: a server drops the game itself long before the search is over.
func TestTeachChoicesKeepTheTable(t *testing.T) {
	rig := newTeachRig(t, 4)
	cs, err := TeachChoices(rig.start(t), rig.ins, rig.seat)
	if err != nil {
		t.Fatal(err)
	}
	have := dirac.RegisteredTables()
	for range 5 {
		runtime.GC()
		time.Sleep(20 * time.Millisecond) // cleanups run on their own goroutine
	}
	if n := dirac.RegisteredTables(); n != have {
		t.Fatalf("%d of %d tables left", n, have)
	}
	runtime.KeepAlive(cs)
}

func playStart(kinds []decision.Kind, players []state.PlayerID, at int) int {
	for i := at; i >= 0; i-- {
		if NewPlay(kinds[i]) && players[i] == players[at] {
			return i
		}
	}
	return at
}

// tapByHand is an answer's cast paid for as a person does, one land at a time: the answers that do it, given to g. An answer without a cast, or
// from a seat that is not asked for its lands, is given as it is.
func tapByHand(t *testing.T, g *adapter.Game, in decision.Intent) []decision.Intent {
	t.Helper()
	give := func(in decision.Intent) decision.Intent {
		if err := g.Submit(in); err != nil {
			t.Fatal(err)
		}
		return in
	}
	if in.Payment == nil {
		return []decision.Intent{give(in)}
	}
	out := []decision.Intent{give(decision.Intent{Seq: in.Seq, Player: in.Player, Announce: &decision.AnnounceSelection{ActionID: in.Payment.ActionID}})}
	for d := g.Pending(); d != nil && d.ManaPayment != nil; d = g.Pending() {
		pick := slices.IndexFunc(d.Options, func(o decision.Option) bool { return o.Kind == "mana" })
		if pick < 0 {
			pick = slices.IndexFunc(d.Options, func(o decision.Option) bool { return o.Kind == decision.OptAutoFill })
		}
		out = append(out, give(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{pick}}))
	}
	return out
}

// benchGame starts games of two bench decks, seat 0 a person who may tap lands by hand.
func benchGame(t *testing.T) (start func(seed uint64) *adapter.Game) {
	t.Helper()
	reg := testutil.CorpusRegistry(t)
	eng, err := adapter.New([]string{"fdn"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	files, err := filepath.Glob("../../dirac/testdata/bench/fdn/*.json")
	if err != nil || len(files) < 2 {
		t.Fatal("no bench decks")
	}
	var decks [][]*cards.Card
	for _, f := range files[:2] {
		_, d, err := deck.Load(reg, f)
		if err != nil {
			t.Fatal(err)
		}
		decks = append(decks, d)
	}
	return func(seed uint64) *adapter.Game {
		g, err := eng.New(game.Config{Seed: seed, Names: []string{"p0", "p1"}, Decks: decks, Mulligans: 1, KeepBest: 1, HandTap: 1})
		if err != nil {
			t.Fatal(err)
		}
		return g.(*adapter.Game)
	}
}

// landThenCast plays a land, else a spell, else whatever comes first.
func landThenCast(_ *dirac.State, d *dirac.Decision) (dirac.Action, error) {
	for _, k := range []dirac.ActionKind{dirac.AkPlayLand, dirac.AkCast} {
		for _, a := range d.Options[:d.N] {
			if a.Kind() == k {
				return a, nil
			}
		}
	}
	return d.Options[0], nil
}

// A line's move that is not on offer is waited for while something is on the stack, ends the line when nothing is, and is never played in a later turn.
func TestTeachLineWaitsForTheStack(t *testing.T) {
	start := benchGame(t)
	var g *adapter.Game
	var waited, ended bool
	for n := 0; n < 6000 && !(waited && ended); n++ {
		if g == nil || g.Pending() == nil {
			g = start(uint64(n))
		}
		d := g.Pending().Clone()
		if d.Player == 0 && d.Kind == decision.KPriority {
			var s dirac.State
			var kd dirac.Decision
			g.CopyState(&s)
			s.StepInto(&kd)
			never := organic.TeachMove{Kind: dirac.AkCast, Src: 1, SrcObj: 1}
			l := organic.TeachLine{Moves: []organic.TeachMove{never}, Turn: int(s.Turn())}
			i := l.Pick(&s, &kd)
			switch {
			case kd.N < 2:
			case s.StackLen() > 0:
				waited = true
				if i < 0 || kd.Options[i].Kind() != dirac.AkPass || !l.On(&s) || len(l.Left()) != 1 {
					t.Fatalf("with a stack: option %d, %+v", i, l)
				}
			default:
				ended = true
				if i >= 0 || l.On(&s) || l.Left() != nil {
					t.Fatalf("with no stack: option %d, %+v", i, l)
				}
			}
			if kd.N > 1 {
				late := organic.TeachLine{Moves: []organic.TeachMove{organic.NewTeachMove(&s, kd.Options[0])}, Turn: int(s.Turn()) - 1}
				if i := late.Pick(&s, &kd); i >= 0 || !late.Broke {
					t.Fatalf("a turn later: option %d, %+v", i, late)
				}
			}
		}
		in, err := walk(g, d, landThenCast)
		if err != nil {
			if in, err = fallback(g, d); err != nil {
				t.Fatal(err)
			}
		}
		if err := g.Submit(in); err != nil {
			t.Fatal(err)
		}
	}
	if !waited || !ended {
		t.Fatalf("met a stack: %v, none: %v", waited, ended)
	}
}

// A play whose lands the person taps begins where they had the choice: before the first tap, at a question that offers everything else as well.
func TestTeachChoicesOfHandPaidCasts(t *testing.T) {
	start := benchGame(t)
	g := start(7)
	var ins []decision.Intent
	begun := map[int]bool{} // the answers where a hand-paid cast began
	for n := 0; g.Pending() != nil && n < 400 && len(begun) < 6; n++ {
		d := g.Pending().Clone()
		in, err := walk(g, d, landThenCast)
		if err != nil {
			if in, err = fallback(g, d); err != nil {
				t.Fatal(err)
			}
		}
		if in.Payment == nil || d.Player != 0 {
			if err := g.Submit(in); err != nil {
				t.Fatal(err)
			}
			ins = append(ins, in)
			continue
		}
		at := len(ins)
		label := ""
		again := func(g *adapter.Game) bool { // the same card's cast at g's question: its name there is another one
			for _, a := range g.Pending().PaymentActions {
				if a.Label == label {
					in = decision.Intent{Seq: g.Pending().Seq, Player: d.Player, Payment: &decision.PaymentSelection{ActionID: a.ID}}
					return true
				}
			}
			return false
		}
		for _, a := range d.PaymentActions {
			if a.ID == in.Payment.ActionID {
				label = a.Label
			}
		}
		switch len(begun) % 3 {
		case 1: // a land tapped before the cast is named
			i := slices.IndexFunc(d.Options, func(o decision.Option) bool { return strings.HasPrefix(o.Label, "Tap ") })
			tap := decision.Intent{Seq: d.Seq, Player: d.Player, Choices: []int{i}}
			h := g.Fork().(*adapter.Game)
			if i < 0 || h.Submit(tap) != nil || !again(h) {
				break
			}
			ins = append(ins, tap)
			if err := g.Submit(tap); err != nil {
				t.Fatal(err)
			}
		case 2: // named, then called off
			a := decision.Intent{Seq: in.Seq, Player: in.Player, Announce: &decision.AnnounceSelection{ActionID: in.Payment.ActionID}}
			if err := g.Submit(a); err != nil {
				t.Fatal(err)
			}
			w := g.Pending()
			off := decision.Intent{Seq: w.Seq, Player: w.Player, Choices: []int{len(w.Options) - 1}}
			if err := g.Submit(off); err != nil {
				t.Fatal(err)
			}
			ins = append(ins, a, off)
			if !again(g) {
				t.Fatal("a cast that was called off is not offered again")
			}
		}
		begun[at] = true
		ins = append(ins, tapByHand(t, g, in)...)
	}
	if len(begun) < 6 {
		t.Fatalf("%d casts came up", len(begun))
	}
	cs, err := TeachChoices(start(7), ins, 0)
	if err != nil {
		t.Fatal(err)
	}
	var d dirac.Decision
	for _, c := range cs {
		c.Pos.S.StepInto(&d)
		if c.Own[0].Find(&c.Pos.S, &d) < 0 {
			t.Errorf("answer %d: what the person played is not on offer where the choice is", c.At)
		}
		if begun[c.At] {
			if c.Kind != string(decision.KPriority) || c.Own[0].Kind != dirac.AkCast {
				t.Errorf("answer %d: a %s that begins with %v, want a cast", c.At, c.Kind, c.Own[0])
			}
			delete(begun, c.At)
		} else if c.Own[0].Kind == dirac.AkCast && c.Pos.S.ActivePlayer() == 0 {
			t.Errorf("answer %d: a cast that began earlier", c.At)
		}
	}
	if len(begun) > 0 {
		t.Errorf("no choice at the casts of answers %v", begun)
	}
}

// TestMakeTeachGame plays a game for the teacher (TEACH_REC, whose .json is written first and whose .intents may be empty; TEACH_MAKE): the network
// on both sides, but one move in TEACH_MAKE of the person's is any legal one.
func TestMakeTeachGame(t *testing.T) {
	every := envInt("TEACH_MAKE", 0)
	if every == 0 {
		t.Skip("TEACH_MAKE not set")
	}
	rig := newTeachRig(t, 8)
	g := rig.start(t)
	tc, err := organic.NewTeacher(rig.a, g.Table(), organic.TeachConfig{Workers: 1, Rows: 8, CPUCT: 0.6})
	if err != nil {
		t.Fatal(err)
	}
	rng := rand.New(rand.NewPCG(rig.cfg.Seed, 1))
	f, err := os.Create(os.Getenv("TEACH_REC") + ".intents")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	n := 0
	for g.Pending() != nil {
		d := g.Pending().Clone()
		in, err := walk(g, d, func(s *dirac.State, kd *dirac.Decision) (dirac.Action, error) {
			if uint8(d.Player) == rig.seat && kd.N > 1 && d.Kind != decision.KMulligan && rng.IntN(every) == 0 {
				return kd.Options[rng.IntN(int(kd.N))], nil
			}
			return tc.Pick(s, kd), nil
		})
		if err != nil {
			t.Fatal(err)
		}
		did := []decision.Intent{in}
		if rig.cfg.HandTap>>d.Player&1 != 0 {
			did = tapByHand(t, g, in)
		} else if err := g.Submit(in); err != nil {
			t.Fatal(err)
		}
		for _, in := range did {
			b, _ := json.Marshal(in)
			fmt.Fprintf(f, "%s\n", b)
			n++
		}
	}
	fmt.Printf("%d answers, turn %d, winner %d (the person is %d)\n", n, g.Board().Turn, g.Board().Winner, rig.seat)
}

// TestTeachTurns grows a tree on the turns of TEACH_TURNS and compares its line with the person's, or with TEACH_FIND looks for the game's lessons.
func TestTeachTurns(t *testing.T) {
	W, R := envInt("TEACH_W", 4), envInt("TEACH_R", 16)
	rig := newTeachRig(t, W*R)
	g := rig.start(t)
	t0 := time.Now()
	turns, err := TeachChoices(g, rig.ins, rig.seat)
	if err != nil {
		t.Fatal(err)
	}
	fmt.Printf("replayed %d answers in %v: %d choices, over %v winner %v\n", len(rig.ins), time.Since(t0), len(turns), g.Board().Over, g.Board().Winner)
	if os.Getenv("TEACH_LIST") != "" {
		for _, c := range turns {
			m := c.Own
			if len(m) > 1 {
				m = m[:1]
			}
			fmt.Println(c.Pos.Turn, c.At, c.Kind, c.Step, words(g, m))
		}
		return
	}
	var even, cpuct float64 = 0.25, 0.6
	fmt.Sscan(os.Getenv("TEACH_EVEN"), &even)
	fmt.Sscan(os.Getenv("TEACH_C"), &cpuct)
	tc, err := organic.NewTeacher(rig.a, g.Table(), organic.TeachConfig{Workers: W, Rows: R, CPUCT: cpuct, Even: even})
	if err != nil {
		t.Fatal(err)
	}
	tc.Horizon = envInt("TEACH_H", 0)
	if os.Getenv("TEACH_FIND") != "" {
		t0 := time.Now()
		w := DefaultTeachWork
		if only := envInt("TEACH_ONLY", 0); only > 0 {
			turns = slices.DeleteFunc(turns, func(c *TeachChoice) bool { return c.Pos.Turn != only })
		}
		if os.Getenv("TEACH_WORDS") != "" {
			w.Each = func(l *Lesson) {
				fmt.Printf("  i%d %.2f v %.2f drop %.2f\n    own  %s\n    best %s\n", l.At, l.BestWin, l.OwnWin, l.Drop, words(g, l.Own), words(g, l.Best))
			}
		}
		if at := envInt("TEACH_AT", 0); at > 0 {
			turns = slices.DeleteFunc(turns, func(c *TeachChoice) bool { return c.At != at })
		}
		w.Games, w.Deals, w.Keep = envInt("TEACH_N", w.Games), envInt("TEACH_K", w.Deals), envInt("TEACH_KEEP", w.Keep)
		last := time.Now()
		for _, l := range FindLessons(tc, turns, w, func(togo int64) {
			if time.Since(last) > 20*time.Second {
				last = time.Now()
				fmt.Printf("  %d answers, at most %d more, %.0f s\n", tc.Asks.Load(), togo, time.Since(t0).Seconds())
			}
		}) {
			if out := os.Getenv("TEACH_OUT"); out != "" {
				at := rig.start(t)
				var kinds []decision.Kind
				var players []state.PlayerID
				var games []*adapter.Game
				for _, in := range rig.ins[:l.At+1] {
					p := at.Pending()
					kinds, players = append(kinds, p.Kind), append(players, p.Player)
					games = append(games, at.Fork().(*adapter.Game))
					if err := at.Submit(in); err != nil {
						t.Fatal(err)
					}
				}
				from := playStart(kinds, players, l.At)
				at = games[from]
				real, err := GameShuffles(at.Fork().(*adapter.Game), rig.ins[from:])
				if err != nil {
					t.Fatal(err)
				}
				fmt.Printf("shuffles to come: %d and %d\n", len(real.seat[0]), len(real.seat[1]))
				show := Show{Games: 400, Real: real, Bots: rig.bots(t)}
				t1 := time.Now()
				best, err := ShowLine(tc, at.Fork().(*adapter.Game), rig.seat, rig.ins[from:l.At], l.Best, false, show)
				if err != nil {
					t.Fatal(err)
				}
				own, err := ShowLine(tc, at, rig.seat, rig.ins[from:], nil, true, show)
				if err != nil {
					t.Fatal(err)
				}
				for _, x := range [][]protocol.LessonStep{own, best} {
					fmt.Println("---")
					for _, s := range x {
						fmt.Printf("%.2f p%d %q\n", *s.Win, s.Seat, s.Say)
					}
				}
				b, _ := json.Marshal(map[string]any{"turn": l.Pos.Turn, "own_win": l.OwnWin, "best_win": l.BestWin, "low": l.Low, "high": l.High, "own": own, "best": best})
				os.WriteFile(out, b, 0o644)
				fmt.Printf("shown in %.1f s, %d bytes\n", time.Since(t1).Seconds(), len(b))
			}
			fmt.Printf("LESSON turn %d i%d %s: %.3f v own %.3f, gain %.3f to %.3f\n  own:  %s\n  best: %s\n", l.Pos.Turn, l.At, l.Kind, l.BestWin, l.OwnWin, l.Low, l.High,
				words(g, l.Own), words(g, l.Best))
		}
		fmt.Printf("%.0f s, %d games, %d asks\n", time.Since(t0).Seconds(), tc.Games.Load(), tc.Asks.Load())
		return
	}
	N, K := envInt("TEACH_N", 1000), envInt("TEACH_K", 400)
	want := "," + os.Getenv("TEACH_TURNS") + ","
	for _, tt := range turns {
		if !strings.Contains(want, fmt.Sprintf(",%d,", tt.Pos.Turn)) && !strings.Contains(want, fmt.Sprintf(",i%d,", tt.At)) {
			continue
		}
		t0, a0, g0 := time.Now(), tc.Asks.Load(), tc.Games.Load()
		tr := tc.NewTree(&tt.Pos, tt.Own)
		tc.Grow(tr, N)
		line, v := tr.Best(max(8, N/100))
		dt := time.Since(t0)
		a1, g1 := tc.Asks.Load()-a0, tc.Games.Load()-g0
		sc := tc.Compare(&tt.Pos, [][]organic.TeachMove{nil, tt.Own, line}, K, 99)
		plan := tc.Try(tr, K, 99)
		mp, _ := plan.Mean()
		dp, sp := plan.Gain(sc[1])
		m0, _ := sc[0].Mean()
		m1, _ := sc[1].Mean()
		m2, _ := sc[2].Mean()
		d, se := sc[2].Gain(sc[1])
		fol := 0
		for _, f := range sc[1].Followed {
			if f == len(tt.Own) {
				fol++
			}
		}
		fmt.Printf("TURN %d i%d: PLAN %.3f gain %.3f +-%.3f; network %.3f own %.3f (followed to its end %d%%) line %.3f gain %.3f +-%.3f | tree mean %.3f says %.3f | %.1fs %d games %d asks %.0f asks/s\n", tt.Pos.Turn, tt.At, mp, dp, 1.96*sp,
			m0, m1, fol*100/K, m2, d, 1.96*se, tr.Mean(), v, dt.Seconds(), g1, a1, float64(a1)/dt.Seconds())
		if os.Getenv("TEACH_WORDS") != "" {
			fmt.Printf("  own:  %s\n  line: %s\n", words(g, tt.Own), words(g, line))
		}
	}
}
