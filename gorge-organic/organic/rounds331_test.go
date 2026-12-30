//go:build cgo

package organic

import (
	"math"
	"os"
	"slices"
	"testing"
)

// packed331 is one env's rows and game ends in TakeRounds' form.
type packed331 struct {
	rows RoundRows
	n    [4]int // rows, tokens, options, ends
}

func take331(t *testing.T, e *Env, k int) packed331 {
	t.Helper()
	r, tk, o, x, err := e.StepRounds(k)
	if err != nil {
		t.Fatal(err)
	}
	p := packed331{n: [4]int{r, tk, o, x}, rows: RoundRows{
		TokF: make([]uint16, tk*TokNF), TokI: make([]int16, tk*TokNI), OptI: make([]int16, o*OptNI), OptF: make([]uint16, o*OptNF),
		Tgt: make([]uint16, o), GloF: make([]float32, r*GloNF), GloI: make([]int16, r*GloNI), DeckI: make([]int16, r*DeckK),
		DeckN: make([]int8, r*DeckK), NTok: make([]int16, r), NOpt: make([]int16, r), Act: make([]int16, r), Seat: make([]int8, r),
		Rec: make([]int8, r), LogP: make([]float32, r), Val: make([]float32, r), RootQ: make([]float32, r), Game: make([]int64, r),
		EndGame: make([]int64, x), EndWinner: make([]int32, x), EndCode: make([]int32, x), EndTurns: make([]int32, x)}}
	e.TakeRounds(&p.rows)
	return p
}

// harvest331 appends what one SearchStep left in the shared buffers, as the trainer's harvest does.
func harvest331(e *Env, p *packed331) {
	b, sb, o, T, O := e.b, e.sb, &p.rows, e.cfg.Tokens, e.cfg.Options
	for i, rec := range sb.Record {
		if rec > 0 {
			nt, no := int(b.NTok[i]), int(b.NOpt[i])
			o.TokF = addHalf(o.TokF, b.TokF[i*T*TokNF:(i*T+nt)*TokNF])
			o.TokI = addShort(o.TokI, b.TokI[i*T*TokNI:(i*T+nt)*TokNI])
			o.OptI = addShort(o.OptI, b.OptI[i*O*OptNI:(i*O+no)*OptNI])
			o.OptF = addHalf(o.OptF, b.OptF[i*O*OptNF:(i*O+no)*OptNF])
			o.Tgt = addHalf(o.Tgt, sb.Target[i*O:i*O+no])
			o.GloF = append(o.GloF, b.GloF[i*GloNF:(i+1)*GloNF]...)
			o.GloI = addShort(o.GloI, b.GloI[i*GloNI:(i+1)*GloNI])
			o.DeckI = addShort(o.DeckI, b.DeckI[i*DeckK:(i+1)*DeckK])
			for _, v := range b.DeckN[i*DeckK : (i+1)*DeckK] {
				o.DeckN = append(o.DeckN, int8(v))
			}
			o.NTok, o.NOpt, o.Act = append(o.NTok, int16(nt)), append(o.NOpt, int16(no)), append(o.Act, int16(sb.Act[i]))
			o.Seat, o.Rec = append(o.Seat, int8(b.Seat[i])), append(o.Rec, int8(rec))
			o.LogP, o.Val, o.RootQ = append(o.LogP, sb.LogP[i]), append(o.Val, sb.Val[i]), append(o.RootQ, sb.RootQ[i])
			p.n[0], p.n[1], p.n[2] = p.n[0]+1, p.n[1]+nt, p.n[2]+no
		}
		if b.EndGame[i] >= 0 {
			o.EndWinner, o.EndCode, o.EndTurns = append(o.EndWinner, b.EndWinner[i]), append(o.EndCode, b.EndCode[i]), append(o.EndTurns, b.EndTurns[i])
			p.n[3]++
		}
	}
}

func same331(a, b *packed331) bool {
	x, y := &a.rows, &b.rows
	return a.n == b.n && slices.Equal(x.TokF, y.TokF) && slices.Equal(x.TokI, y.TokI) && slices.Equal(x.OptI, y.OptI) &&
		slices.Equal(x.OptF, y.OptF) && slices.Equal(x.Tgt, y.Tgt) && slices.Equal(x.GloF, y.GloF) && slices.Equal(x.GloI, y.GloI) &&
		slices.Equal(x.DeckI, y.DeckI) && slices.Equal(x.DeckN, y.DeckN) && slices.Equal(x.NTok, y.NTok) && slices.Equal(x.NOpt, y.NOpt) &&
		slices.Equal(x.Act, y.Act) && slices.Equal(x.Seat, y.Seat) && slices.Equal(x.Rec, y.Rec) && slices.Equal(x.LogP, y.LogP) &&
		slices.Equal(x.Val, y.Val) && slices.Equal(x.RootQ, y.RootQ) && slices.Equal(x.EndWinner, y.EndWinner) &&
		slices.Equal(x.EndCode, y.EndCode) && slices.Equal(x.EndTurns, y.EndTurns)
}

// TestStepRounds331: StepRounds(k) hands out the rows and game ends of k SearchStep calls, in the same order, and the two
// can be mixed. Game ids are left out: slots take them in whatever order they start games.
func TestStepRounds331(t *testing.T) {
	look202Skip(t)
	defer func(v bool) { leanRow = v }(leanRow)
	for _, lean := range []bool{true, false} {
		leanRow = lean
		on := func(c *Config) { // the next engine's play switches, in one of the two runs
			if lean {
				c.AllOptions, c.OppAllOptions, c.KeepHand = true, true, []bool{true, true}
			}
		}
		a, _, _ := lean302Env(t, false, on)
		b, _, _ := lean302Env(t, false, on)
		for _, e := range []*Env{a, b} {
			if err := e.SearchReset(); err != nil {
				t.Fatal(err)
			}
		}
		rows, ends := 0, 0
		ks := []int{1, 8, 3, 0, 16, 5, 32, 64, 0, 0, 7, 64}
		for n, k := range ks {
			var want packed331
			for range max(k, 1) {
				if err := a.SearchStep(); err != nil {
					t.Fatal(err)
				}
				harvest331(a, &want)
			}
			var got packed331
			if k == 0 { // an ordinary step in between
				if err := b.SearchStep(); err != nil {
					t.Fatal(err)
				}
				harvest331(b, &got)
			} else {
				got = take331(t, b, k)
			}
			if !same331(&want, &got) {
				t.Fatalf("lean %v call %d (k %d): %v rows, tokens, options and ends, want %v, or their contents differ", lean, n, k, got.n, want.n)
			}
			rows, ends = rows+got.n[0], ends+got.n[3]
		}
		if rows < 1000 || ends == 0 {
			t.Fatalf("lean %v: only %d rows and %d game ends compared", lean, rows, ends)
		}
		t.Logf("lean %v: %d rows and %d game ends the same", lean, rows, ends)
	}
}

// panicEnv331: 16 slots, slot i's every 97+i-th applied move panics.
func panicEnv331(t *testing.T) *Env {
	e := env331(t, 16, nil)
	n := make([]int, 16)
	e.applyHook = func(i int) {
		if n[i]++; n[i]%(97+i) == 0 {
			panic("test 331")
		}
	}
	return e
}

// env331 is self-play without the panic stop, on fixed deals if any are given.
func env331(t *testing.T, G int, deals []Deal) *Env {
	t.Helper()
	e, _ := newTestEnv(t, Config{Decks: sampleDecks(t, 4), Batch: G, Seed: 77100, Opp: OppSelf, Deals: deals, DealRng: deals != nil,
		Mulligans: 2, Search: true, Record: true, MaxDecisions: 4000, PanicStopFrac: -1, GoNet: []string{look202Net, look202Net}})
	O := e.Config().Options
	for _, err := range []error{
		e.BindSearch(&SearchBuffers{Model: make([]int32, G), Logits: make([]float32, G*O), Value: make([]float32, G)}),
		e.BindRecord(make([]int32, G), make([]float32, G*O), make([]float32, G)),
		e.BindRecordAct(make([]int32, G), make([]float32, G), make([]float32, G)), e.SearchReset()} {
		if err != nil {
			t.Fatal(err)
		}
	}
	return e
}

// TestStepRoundsPanic331: a game that crashes in the middle of a call is reported as cut off, and its slot plays on, as
// under SearchStep.
func TestStepRoundsPanic331(t *testing.T) {
	look202Skip(t)
	resetPanicCounts(t)
	os.Setenv("PANIC_REPLAY", "0")
	defer os.Unsetenv("PANIC_REPLAY")
	a, b, crashed := panicEnv331(t), panicEnv331(t), 0
	for n := range 25 {
		var want packed331
		for range 16 {
			if err := a.SearchStep(); err != nil {
				t.Fatal(err)
			}
			harvest331(a, &want)
		}
		got := take331(t, b, 16)
		if !same331(&want, &got) {
			t.Fatalf("call %d: %v rows, tokens, options and ends, want %v, or their contents differ", n, got.n, want.n)
		}
		for _, c := range got.rows.EndCode {
			if c == EndTruncated {
				crashed++
			}
		}
	}
	if crashed < 20 {
		t.Fatalf("only %d crashed games", crashed)
	}
}

// TestStepRoundsDealsOut331: fixed deals run out in the middle of a call; every game is reported and later calls return
// nothing instead of waiting for the finished slots. Which slot gets which deal is a race, so only totals are compared.
func TestStepRoundsDealsOut331(t *testing.T) {
	look202Skip(t)
	var deals []Deal
	for i := range 24 {
		deals = append(deals, Deal{A: i % 4, B: (i + 1) % 4, Seed: uint64(1000 + i), Learner: i % 2})
	}
	totals := func(k int) (n [4]int) {
		e := env331(t, 6, deals)
		var p packed331
		harvest331(e, &p)
		n = p.n
		for range 1600 / k {
			var got packed331
			if k == 1 {
				if err := e.SearchStep(); err != nil {
					t.Fatal(err)
				}
				harvest331(e, &got)
			} else {
				got = take331(t, e, k)
			}
			for j, v := range got.n {
				n[j] += v
			}
		}
		for _, sl := range e.slots {
			if !sl.done {
				t.Fatalf("k %d: a slot still plays", k)
			}
		}
		if k > 1 {
			if last := take331(t, e, k); last.n != [4]int{} {
				t.Fatalf("rows or ends after the last game: %v", last.n)
			}
		}
		return n
	}
	one, many := totals(1), totals(16)
	if one != many || one[3] != len(deals) {
		t.Fatalf("rows, tokens, options and ends: %v one step at a time, %v by 16, %d deals", one, many, len(deals))
	}
}

// TestStepRoundsRefuses331: settings under which a slot could need the caller mid-call are refused, not played wrongly.
func TestStepRoundsRefuses331(t *testing.T) {
	look202Skip(t)
	e, _, sb := lean302Env(t, false)
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	refused := func(what string) {
		t.Helper()
		if _, _, _, _, err := e.StepRounds(4); err == nil {
			t.Errorf("%s: not refused", what)
		}
	}
	if _, _, _, _, err := e.StepRounds(0); err == nil {
		t.Error("k 0: not refused")
	}
	net := e.gonets[0]
	e.gonets[0] = nil
	refused("no Go network")
	e.gonets[0] = net
	e.cfg.Playout = 1
	refused("play-outs")
	e.cfg.Playout = 0
	sb.LogPi = make([]float32, 1)
	refused("per-option records")
	sb.LogPi = nil
	e.cfg.LookTau = []float64{0.03}
	refused("look")
	e.cfg.LookTau = nil
	if s, _, _ := lean302Env(t, true); len(s.gonets) != 2 {
		t.Fatal("split seats without two networks")
	} else if err := s.SearchReset(); err != nil {
		t.Fatal(err)
	} else {
		s.gonets[1] = nil
		if _, _, _, _, err := s.StepRounds(4); err == nil {
			t.Error("split seats without model 1's network: not refused")
		}
	}
	if _, _, _, _, err := e.StepRounds(4); err != nil {
		t.Error(err)
	}
}

// TestHalf331: the packed half floats read back as the nearest half to the source, ties to even.
func TestHalf331(t *testing.T) {
	in := []float32{0, 1, -1, 0.05, 0.1, 65504, 1e-8, 6e-8, 1.0 / 3, 1 + 1.0/2048, 1 + 3.0/2048, -0.7, 2, float32(math.Inf(1)), 1e6}
	want := []uint16{0, 0x3c00, 0xbc00, 0x2a66, 0x2e66, 0x7bff, 0, 1, 0x3555, 0x3c00, 0x3c02, 0xb99a, 0x4000, 0x7c00, 0x7c00}
	for from := range in { // every offset, so both the 8-wide path and the tail see each value
		if got := addHalf(nil, in[from:]); !slices.Equal(got, want[from:]) {
			t.Fatalf("from %d: %#x, want %#x", from, got, want[from:])
		}
	}
	if got := addShort([]int16{7}, []int32{1, -2, 32767, -1, 0, 5, 6, 7, 8}); !slices.Equal(got, []int16{7, 1, -2, 32767, -1, 0, 5, 6, 7, 8}) {
		t.Fatal(got)
	}
}
