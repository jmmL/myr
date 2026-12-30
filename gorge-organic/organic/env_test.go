package organic

import (
	"os"
	"path/filepath"
	"slices"
	"sync/atomic"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

func sampleDecks(t testing.TB, n int) []string {
	files, _ := filepath.Glob("../../draft-zero/assets/sample/decks/*.json")
	if len(files) < n {
		t.Skip("sample decks not found")
	}
	return files[:n]
}

func newTestEnv(t testing.TB, cfg Config) (*Env, *Buffers) {
	e, err := New(cfg)
	if err != nil {
		t.Fatal(err)
	}
	c := e.Config()
	B, T, O := c.Batch, c.Tokens, c.Options
	b := &Buffers{
		TokF: make([]float32, B*T*TokNF), TokI: make([]int32, B*T*TokNI), NTok: make([]int32, B),
		GloF: make([]float32, B*GloNF), GloI: make([]int32, B*GloNI),
		OptI: make([]int32, B*O*OptNI), OptF: make([]float32, B*O*OptNF), NOpt: make([]int32, B),
		Seat: make([]int32, B), Game: make([]int64, B), Active: make([]int32, B),
		EndGame: make([]int64, B), EndCode: make([]int32, B), EndWinner: make([]int32, B), EndSeat: make([]int32, B),
		EndDeal: make([]int32, B), EndTurns: make([]int32, B), Deal: make([]int32, B),
	}
	if err := e.Bind(b); err != nil {
		t.Fatal(err)
	}
	if err := e.Reset(); err != nil {
		t.Fatal(err)
	}
	return e, b
}

// checkHidden: every token's object is one the deciding player may see, or one an option shows them.
func checkHidden(t *testing.T, e *Env, b *Buffers, i int) {
	s, d := e.SlotState(i)
	checkHiddenAt(t, e, b, i, s, d)
}

// checkHiddenAt: row i, encoded from s at d, shows only what d.Player may see in s.
func checkHiddenAt(t testing.TB, e *Env, b *Buffers, i int, s *dirac.State, d *dirac.Decision) {
	me := d.Player
	var p dirac.Projection
	s.Project(&p)
	named := map[int]bool{}
	for k := 0; k < int(d.N); k++ {
		a := d.Options[k]
		src, tgt := optionReferences(d, a)
		for _, c := range [...]dirac.TCode{src, tgt} {
			if int(c) < int(p.NObj) && choiceShowsHiddenObject(d, a, &p.Objs[c]) {
				named[int(c)] = true
			}
		}
	}
	T := e.Config().Tokens
	for k, o := range e.TokenObjs(i) {
		if o < 0 {
			continue
		}
		po := &p.Objs[o]
		zcode := b.TokI[(i*T+k)*TokNI+1]
		if zcode == ZStack || named[int(o)] {
			continue
		}
		ok := false
		switch po.Zone {
		case kop.ZoneBattlefield, kop.ZoneGraveyard:
			ok = true
		case kop.ZoneExile:
			ok = po.Flags&dirac.ProjFaceDown == 0 || po.Owner == me
		case kop.ZoneHand:
			ok = po.Owner == me
		}
		if !ok {
			t.Fatalf("slot %d token %d shows hidden object %d (zone %d, owner %d, me %d)", i, k, o, po.Zone, po.Owner, me)
		}
		if po.Zone == kop.ZoneBattlefield && po.Flags&dirac.ProjFaceDown != 0 && po.Owner != me && b.TokI[(i*T+k)*TokNI] != 0 {
			t.Fatalf("slot %d token %d names an opponent's face-down permanent", i, k)
		}
	}
}

func TestVisibleTargetReferencesUseObjectIdentity(t *testing.T) {
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 2), Batch: 1})
	sl := e.slots[0]
	card := sl.m.ids[0][0]
	encode := func(first, second, target dirac.Obj, hidden dirac.CardID) {
		p := dirac.Projection{NObj: second + 1, NStack: 1}
		p.Objs[0] = dirac.ProjObj{Card: hidden, Zone: kop.ZoneHand, Owner: 1}
		p.HandN[1] = 1
		for _, o := range []dirac.Obj{first, second} {
			p.Objs[o] = dirac.ProjObj{Card: card, Zone: kop.ZoneBattlefield, Token: true, Power: 1, Tough: 1}
		}
		p.Stack[0] = dirac.ProjStack{Card: card, Kind: 1, Ctrl: 1, Targets: [kop.MaxTargets]dirac.TCode{dirac.TCode(target)}}
		d := dirac.Decision{Kind: dirac.DkTarget, N: 2}
		d.Options[0] = dirac.MakeAction(dirac.AkTarget, dirac.NoTarget, dirac.TCode(first), 0)
		d.Options[1] = dirac.MakeAction(dirac.AkTarget, dirac.NoTarget, dirac.TCode(second), 0)
		e.encodeProjection(sl, &p, &d, 0, &Stats{}, nil, func(dirac.Obj) kop.KwMask { return 0 })
	}
	encode(7, 301, 301, card)
	const stackTarget = 4*TokNI + 7 // after the two players and two visible tokens
	if b.NTok[0] != 5 || b.TokI[stackTarget] != 4 || b.OptI[2] != 3 || b.OptI[OptNI+2] != 4 {
		t.Fatalf("stack and choices must refer to the two token rows")
	}
	tokI, tokF, optI := slices.Clone(b.TokI), slices.Clone(b.TokF), slices.Clone(b.OptI)
	encode(257, 486, 486, card+1)
	if !slices.Equal(tokI, b.TokI) || !slices.Equal(tokF, b.TokF) || !slices.Equal(optI, b.OptI) {
		t.Fatal("renumbering the objects or changing the other seat's hidden card changed the visible rows")
	}
	encode(257, 486, 257, card+1)
	if b.TokI[stackTarget] != 3 {
		t.Fatal("changing the target to the other copy did not change the stack reference")
	}
}

// The encoder clears only what a row's last encoding filled. So past its tokens and options a row is
// zero, whatever the caller's arrays held when they were bound.
func TestRowsAreZeroPastTheirEnd(t *testing.T) {
	const B = 32
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 40), Batch: B, Seed: 3})
	for i := range b.TokF {
		b.TokF[i] = 9
	}
	for i := range b.TokI {
		b.TokI[i] = 9
	}
	for i := range b.OptF {
		b.OptF[i] = 9
	}
	for i := range b.OptI {
		b.OptI[i] = 9
	}
	if err := e.Bind(b); err != nil {
		t.Fatal(err)
	}
	if err := e.Reset(); err != nil {
		t.Fatal(err)
	}
	T, O := e.Config().Tokens, e.Config().Options
	actions, was, shrank := make([]int32, B), make([]int32, B), 0
	rng := uint64(11)
	for step := range 1500 {
		for i := range actions {
			nt, no := int(b.NTok[i]), int(b.NOpt[i])
			if slices.ContainsFunc(b.TokF[(i*T+nt)*TokNF:(i+1)*T*TokNF], func(v float32) bool { return v != 0 }) ||
				slices.ContainsFunc(b.TokI[(i*T+nt)*TokNI:(i+1)*T*TokNI], func(v int32) bool { return v != 0 }) ||
				slices.ContainsFunc(b.OptF[(i*O+no)*OptNF:(i+1)*O*OptNF], func(v float32) bool { return v != 0 }) ||
				slices.ContainsFunc(b.OptI[(i*O+no)*OptNI:(i+1)*O*OptNI], func(v int32) bool { return v != 0 }) {
				t.Fatalf("step %d row %d: something is left past %d tokens and %d options", step, i, nt, no)
			}
			if b.NTok[i] < was[i] {
				shrank++
			}
			was[i], actions[i] = b.NTok[i], 0
			if b.Active[i] == 1 {
				rng = splitmix(rng)
				actions[i] = int32(rng % uint64(no))
			}
		}
		if err := e.Step(actions); err != nil {
			t.Fatal(err)
		}
	}
	if shrank < 100 {
		t.Fatalf("only %d rows got shorter", shrank)
	}
}

func TestRandomSelfPlay(t *testing.T) {
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 80), Batch: 64, Seed: 1, Mulligans: 2})
	actions := make([]int32, 64)
	var rng uint64 = 7
	t0 := time.Now()
	for step := 0; step < 3000; step++ {
		for i := range actions {
			actions[i] = 0
			if b.Active[i] == 1 {
				if step%50 == 0 {
					checkHidden(t, e, b, i)
				}
				rng = splitmix(rng)
				actions[i] = int32(rng % uint64(b.NOpt[i]))
			}
		}
		if err := e.Step(actions); err != nil {
			t.Fatal(err)
		}
	}
	st := e.Stats()
	el := time.Since(t0)
	t.Logf("%+v", st)
	t.Logf("%.1f µs per decision (wall, %d workers), %.0f decisions per game", float64(el.Microseconds())/float64(st.Decisions),
		e.Config().Workers, float64(st.Decisions)/float64(max(st.Games, 1)))
	if st.Games < 100 || st.Natural < st.Games*9/10 {
		t.Fatalf("too few natural game ends: %+v", st)
	}
}

func TestHBotOpponent(t *testing.T) {
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 10), Batch: 32, Seed: 3, Opp: OppHBot, Mulligans: 2})
	actions := make([]int32, 32)
	wins, games := 0, 0
	var rng uint64 = 11
	for step := 0; step < 3000; step++ {
		for i := range actions {
			actions[i] = 0
			if b.Active[i] == 1 {
				if int(b.Seat[i]) != int(e.slots[i].learner) {
					t.Fatalf("slot %d: the model was asked for the opponent's seat", i)
				}
				rng = splitmix(rng)
				actions[i] = int32(rng % uint64(b.NOpt[i]))
			}
		}
		if err := e.Step(actions); err != nil {
			t.Fatal(err)
		}
		for i := range b.EndGame {
			if b.EndGame[i] >= 0 && b.EndCode[i] == EndNatural {
				games++
				if b.EndWinner[i] == b.EndSeat[i] {
					wins++
				}
			}
		}
	}
	t.Logf("random vs hbot: %d/%d won by random", wins, games)
	if games < 20 || wins*4 > games {
		t.Fatalf("random should rarely beat hbot: %d/%d", wins, games)
	}
}

func TestFixedDeals(t *testing.T) {
	deals := []Deal{{A: 0, B: 1, Seed: 5, Learner: 0}, {A: 1, B: 0, Seed: 5, Learner: 1}, {A: 2, B: 3, Seed: 9, Learner: 0}}
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 4), Batch: 2, Opp: OppRandom, Deals: deals, Mulligans: 2})
	seen := map[int32]bool{}
	for step := 0; step < 20000; step++ {
		any := false
		for i := range b.Active {
			if b.Active[i] == 1 {
				any = true
			}
		}
		for i := range b.EndDeal {
			if b.EndGame[i] >= 0 {
				seen[b.EndDeal[i]] = true
			}
		}
		if !any {
			break
		}
		if err := e.Step(make([]int32, 2)); err != nil {
			t.Fatal(err)
		}
	}
	if len(seen) != 3 {
		t.Fatalf("deals finished: %v", seen)
	}
}

func TestCardTables(t *testing.T) {
	e, _ := newTestEnv(t, Config{Decks: sampleDecks(t, 2), Batch: 1})
	ct := e.Cards
	nonzero := 0
	for _, v := range ct.InsI {
		if v != 0 {
			nonzero++
		}
	}
	t.Logf("%d pool cards, %d nonzero program ints", ct.N, nonzero)
	if ct.N < 300 || nonzero < 1000 {
		t.Fatal("card programs look empty")
	}
}

func TestNetOpponent(t *testing.T) {
	const net = "../../runs/gym/baseline-3h/gens/g011/model.dzgw"
	if _, err := os.Stat(net); err != nil {
		t.Skip("g011 not found")
	}
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	for _, run := range []struct{ sims, belief int }{{0, 0}, {100, 0}, {100, 28366}} {
		sims := run.sims
		var deals []Deal
		for k := 0; k < 8; k++ {
			deals = append(deals, Deal{A: k % 4, B: (k + 1) % 4, Seed: uint64(100 + k/2), Learner: k % 2})
		}
		e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 4), Batch: 8, Opp: OppNetwork, OppNet: net, OppSims: sims, OppBelief: run.belief, OppBeliefPool: pool,
			Deals: deals, Mulligans: 2})
		if run.belief > 0 {
			if !e.ns.opts.ClosedList || len(e.belief) < 1000 {
				t.Fatalf("closed list not set up: %v, %d decks", e.ns.opts.ClosedList, len(e.belief))
			}
			t.Logf("closed list over %d decks", len(e.belief))
		}
		actions := make([]int32, 8)
		var rng uint64 = 5
		wins, games := 0, 0
		t0 := time.Now()
		for step := 0; step < 100000; step++ {
			any := false
			for i := range actions {
				actions[i] = 0
				if b.Active[i] == 1 {
					any = true
					if int(b.Seat[i]) != e.slots[i].learner {
						t.Fatalf("slot %d: the model was asked for the network's seat", i)
					}
					rng = splitmix(rng)
					actions[i] = int32(rng % uint64(b.NOpt[i]))
				}
			}
			for i := range b.EndGame {
				if b.EndGame[i] >= 0 {
					games++
					if b.EndCode[i] == EndNatural && b.EndWinner[i] == b.EndSeat[i] {
						wins++
					}
				}
			}
			if !any {
				break
			}
			if err := e.Step(actions); err != nil {
				t.Fatal(err)
			}
		}
		st := e.Stats()
		t.Logf("belief %d sims %d: random won %d/%d; %d net decisions, %d fallbacks, %.2fs wall", run.belief, sims, wins, games,
			st.OppDecisions, st.OppFallbacks, time.Since(t0).Seconds())
		_ = run.belief
		if games != len(deals) || wins > 2 || st.OppFallbacks*20 > st.OppDecisions {
			t.Fatalf("net seat looks wrong: %+v", st)
		}
	}
}

func TestSearchMode(t *testing.T) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	var deals []Deal
	for k := 0; k < 8; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 3) % 4, Seed: uint64(200 + k/2), Learner: k % 2})
	}
	for _, opp := range []int{OppHBot, OppSelf} {
		e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 4), Batch: 4, Opp: opp, Deals: deals, Mulligans: 2,
			Search: true, Sims: 16, OppModelSims: 0, OppBelief: 400, OppBeliefPool: pool})
		O := e.Config().Options
		sb := &SearchBuffers{Model: make([]int32, 4), Logits: make([]float32, 4*O), Value: make([]float32, 4)}
		if err := e.BindSearch(sb); err != nil {
			t.Fatal(err)
		}
		var leaves atomic.Int64
		e.leafHook = func(i int, s *dirac.State, d *dirac.Decision) {
			leaves.Add(1)
			checkHiddenAt(t, e, b, i, s, d)
		}
		if err := e.SearchReset(); err != nil {
			t.Fatal(err)
		}
		ends, models := 0, [2]int{}
		var rng uint64 = 99
		for step := 0; step < 2000000; step++ {
			live := false
			for i := range b.Active {
				if b.EndGame[i] >= 0 {
					ends++
				}
				if b.Active[i] == 1 {
					live = true
					models[sb.Model[i]]++
					for k := 0; k < O; k++ {
						rng = splitmix(rng)
						sb.Logits[i*O+k] = float32(rng%1000)/250 - 2
					}
					rng = splitmix(rng)
					sb.Value[i] = float32(rng%1000)/1000 - 0.5
				}
			}
			done := true
			for _, sl := range e.slots {
				if !sl.done {
					done = false
				}
			}
			if done {
				break
			}
			_ = live
			if err := e.SearchStep(); err != nil {
				t.Fatal(err)
			}
		}
		st := e.Stats()
		t.Logf("opp %d: %d ends, %d positions checked for hidden information, %+v, model rows %v", opp, ends, leaves.Load(), st, models)
		if ends != len(deals) || st.Searched*5 < st.Searches || st.Sims < st.Searched*8 || st.Fallbacks*20 > st.Searches {
			t.Fatalf("search mode looks wrong: ends %d, %+v", ends, st)
		}
		if opp == OppSelf && models[1] == 0 {
			t.Fatal("model 1 never asked")
		}
	}
}

// TestRecordMode: self-play with search on both seats hands back every real decision as a record row whose policy
// target is the root's visit share over the encoded options, in the deciding player's redacted view.
func TestRecordMode(t *testing.T) {
	const pool = "../../draft-zero/data/gorge/pool.tsv"
	if _, err := os.Stat(pool); err != nil {
		t.Skip("pool not found")
	}
	var deals []Deal
	for k := 0; k < 6; k++ {
		deals = append(deals, Deal{A: k % 4, B: (k + 1) % 4, Seed: uint64(300 + k), Learner: -1})
	}
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 4), Batch: 3, Opp: OppSelf, Deals: deals, Mulligans: 2,
		Search: true, Sims: 8, OppModelSims: 8, OppBelief: 400, OppBeliefPool: pool,
		Record: true, Noise: true, SampleMoves: 10})
	O := e.Config().Options
	sb := &SearchBuffers{Model: make([]int32, 3), Logits: make([]float32, 3*O), Value: make([]float32, 3)}
	if err := e.BindSearch(sb); err != nil {
		t.Fatal(err)
	}
	rec, tgt, rq := make([]int32, 3), make([]float32, 3*O), make([]float32, 3)
	if err := e.BindRecord(rec, tgt, rq); err != nil {
		t.Fatal(err)
	}
	if err := e.SearchReset(); err != nil {
		t.Fatal(err)
	}
	ends, withTarget, valueOnly, multi, uncovered := 0, 0, 0, 0, 0
	var rng uint64 = 7
	for step := 0; step < 2000000; step++ {
		for i := range b.Active {
			if b.EndGame[i] >= 0 {
				ends++
			}
			if rec[i] > 0 {
				if b.Active[i] != 0 {
					t.Fatal("a record row is also an evaluation request")
				}
				sl := e.slots[i]
				checkHiddenAt(t, e, b, i, &sl.s, &sl.d)
				if rec[i] == 2 {
					valueOnly++
					continue
				}
				withTarget++
				var sum float32
				nz := 0
				for j := 0; j < O; j++ {
					v := tgt[i*O+j]
					if v < 0 && (v != -1 || j >= int(b.NOpt[i])) || j >= int(b.NOpt[i]) && v != 0 {
						t.Fatalf("bad target at option %d of %d: %v", j, b.NOpt[i], v)
					}
					if v == -1 {
						uncovered++
						continue
					}
					sum += v
					if v > 0 {
						nz++
					}
				}
				if sum < 0.999 || sum > 1.001 {
					t.Fatalf("target sums to %v", sum)
				}
				if nz > 1 {
					multi++
				}
				if rq[i] < 0 || rq[i] > 1 {
					t.Fatalf("root value %v", rq[i])
				}
			}
			if b.Active[i] == 1 {
				for k := 0; k < O; k++ {
					rng = splitmix(rng)
					sb.Logits[i*O+k] = float32(rng%1000)/250 - 2
				}
				rng = splitmix(rng)
				sb.Value[i] = float32(rng%1000)/1000 - 0.5
			}
		}
		done := true
		for _, sl := range e.slots {
			if !sl.done {
				done = false
			}
		}
		if done {
			break
		}
		if step%50 == 0 {
			e.SearchFlush()
		}
		if err := e.SearchStep(); err != nil {
			t.Fatal(err)
		}
	}
	st := e.Stats()
	t.Logf("%d ends, %d records with a target (%d over several options, %d options outside the candidates), %d value-only, %+v", ends, withTarget, multi, uncovered, valueOnly, st)
	if ends != len(deals) || withTarget == 0 || int64(withTarget) != st.Records || multi*4 < withTarget {
		t.Fatalf("record mode looks wrong")
	}
}
