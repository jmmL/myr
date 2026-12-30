package organic

import (
	"slices"
	"testing"
)

// lean302Env is a raw self-play training env (Record with BindRecordAct, both seats model 0) of G slots.
func lean302Env(t *testing.T, split bool, more ...func(*Config)) (*Env, *Buffers, *SearchBuffers) {
	const G = 24
	cfg := Config{Decks: sampleDecks(t, 4), Batch: G, Seed: 30200, Opp: OppSelf, SplitSeats: split,
		Mulligans: 2, Search: true, Record: true, ExploreMull: 0.1, MaxDecisions: 4000,
		GoNet: []string{look202Net, look202Net}}
	for _, f := range more {
		f(&cfg)
	}
	e, b := newTestEnv(t, cfg)
	O := e.Config().Options
	sb := &SearchBuffers{Model: make([]int32, G), Logits: make([]float32, G*O), Value: make([]float32, G)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	if err := e.BindRecord(make([]int32, G), make([]float32, G*O), make([]float32, G)); err != nil {
		t.Fatal(err)
	}
	if err := e.BindRecordAct(make([]int32, G), make([]float32, G), make([]float32, G)); err != nil {
		t.Fatal(err)
	}
	return e, b, sb
}

// TestLeanRow302: two envs of the same seed, one on each path, hand the caller the same rows at every step (inputs,
// move, log-probability, value) and the same game ends, in self-play and with split seats. Game ids are left out: slots
// take them in whatever order they start their games.
func TestLeanRow302(t *testing.T) { leanRowSame(t) }

// TestLeanRowSwitches: the same with the next engine's play switches on for both models: one declaration order (267),
// every payable play (249) and payments that keep the hand castable (328).
func TestLeanRowSwitches(t *testing.T) {
	leanRowSame(t, func(c *Config) { c.CanonCombat = []bool{true, true} })
	leanRowSame(t, func(c *Config) { c.AllOptions, c.OppAllOptions, c.KeepHand = true, true, []bool{true, true} })
}

func leanRowSame(t *testing.T, more ...func(*Config)) {
	look202Skip(t)
	defer func(v bool) { leanRow = v }(leanRow)
	for _, split := range []bool{false, true} {
		type run struct {
			e  *Env
			b  *Buffers
			sb *SearchBuffers
		}
		var r [2]run
		for k := range r {
			r[k].e, r[k].b, r[k].sb = lean302Env(t, split, more...)
		}
		steps := 1200
		if testing.Short() {
			steps = 200
		}
		rows, ends := 0, 0
		for step := 0; step < steps; step++ {
			for k := range r {
				leanRow = k == 1
				f := r[k].e.SearchStep
				if step == 0 {
					f = r[k].e.SearchReset
				}
				if err := f(); err != nil {
					t.Fatal(err)
				}
			}
			a, b := r[0], r[1]
			if !slices.Equal(a.sb.Record, b.sb.Record) || !slices.Equal(a.b.EndCode, b.b.EndCode) ||
				!slices.Equal(a.b.EndWinner, b.b.EndWinner) || !slices.Equal(a.b.EndTurns, b.b.EndTurns) {
				t.Fatalf("split %v step %d: records or game ends differ", split, step)
			}
			T, O := a.e.cfg.Tokens, a.e.cfg.Options
			for i, rec := range a.sb.Record {
				if a.b.EndGame[i] >= 0 {
					ends++
				}
				if rec == 0 {
					continue
				}
				rows++
				x, y := a.b, b.b
				if x.NTok[i] != y.NTok[i] || x.NOpt[i] != y.NOpt[i] || x.Seat[i] != y.Seat[i] ||
					!slices.Equal(x.TokF[i*T*TokNF:(i+1)*T*TokNF], y.TokF[i*T*TokNF:(i+1)*T*TokNF]) ||
					!slices.Equal(x.TokI[i*T*TokNI:(i+1)*T*TokNI], y.TokI[i*T*TokNI:(i+1)*T*TokNI]) ||
					!slices.Equal(x.GloF[i*GloNF:(i+1)*GloNF], y.GloF[i*GloNF:(i+1)*GloNF]) ||
					!slices.Equal(x.GloI[i*GloNI:(i+1)*GloNI], y.GloI[i*GloNI:(i+1)*GloNI]) ||
					!slices.Equal(x.OptF[i*O*OptNF:(i+1)*O*OptNF], y.OptF[i*O*OptNF:(i+1)*O*OptNF]) ||
					!slices.Equal(x.OptI[i*O*OptNI:(i+1)*O*OptNI], y.OptI[i*O*OptNI:(i+1)*O*OptNI]) ||
					!slices.Equal(x.DeckI[i*DeckK:(i+1)*DeckK], y.DeckI[i*DeckK:(i+1)*DeckK]) ||
					!slices.Equal(x.DeckN[i*DeckK:(i+1)*DeckK], y.DeckN[i*DeckK:(i+1)*DeckK]) {
					t.Fatalf("split %v step %d row %d: inputs differ", split, step, i)
				}
				p, q := a.sb, b.sb
				if p.Act[i] != q.Act[i] || p.LogP[i] != q.LogP[i] || p.Val[i] != q.Val[i] || p.RootQ[i] != q.RootQ[i] ||
					!slices.Equal(p.Target[i*O:(i+1)*O], q.Target[i*O:(i+1)*O]) {
					t.Fatalf("split %v step %d row %d: move, log-probability, value or target differs", split, step, i)
				}
			}
		}
		old, lean := r[0].e.searchStats(), r[1].e.searchStats()
		if rows < 1000 && !testing.Short() || lean.CacheHits != 0 || old.CacheHits == 0 || lean.Decisions != old.Decisions ||
			lean.Games != old.Games || lean.Panics != old.Panics {
			t.Fatalf("split %v: %d rows; old %+v lean %+v", split, rows, old, lean)
		}
		t.Logf("split %v: %d rows and %d game ends the same; positions asked %d -> %d", split, rows, ends, old.Evals, lean.Evals)
	}
}
