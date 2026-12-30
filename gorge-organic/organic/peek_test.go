package organic

import (
	"hash/fnv"
	"math"
	"testing"
)

// peekRun plays random self-play with Workers 1 and returns a hash of every view row the caller saw; with peek on it
// also checks every row's training-only targets against the real game.
func peekRun(t *testing.T, peek bool) uint64 {
	decks := sampleDecks(t, 12)
	e, err := New(Config{Decks: decks, Batch: 16, Seed: 5, Mulligans: 2, Workers: 1})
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
	pk := &PeekBuffers{OppDeck: make([]int32, B), OppHand: make([]int32, B*PeekHand), OppSeen: make([]int32, B*PeekSeen)}
	if peek {
		if err := e.BindPeek(pk); err != nil {
			t.Fatal(err)
		}
	}
	if err := e.Reset(); err != nil {
		t.Fatal(err)
	}
	// pool card + 1 -> copies in each deck
	inDeck := make([]map[int32]int, len(e.decks))
	for k, d := range e.decks {
		inDeck[k] = map[int32]int{}
		for _, en := range d.Cards {
			inDeck[k][e.poolName[en.Name]+1] += en.Count
		}
	}
	h := fnv.New64a()
	put := func(x uint32) { h.Write([]byte{byte(x), byte(x >> 8), byte(x >> 16), byte(x >> 24)}) }
	actions := make([]int32, B)
	var rng uint64 = 3
	rows, handRows, seenRows := 0, 0, 0
	for step := 0; step < 1500; step++ {
		for i := range actions {
			actions[i] = 0
			if b.Active[i] != 1 {
				continue
			}
			for _, v := range b.TokI[i*T*TokNI : (i*T+int(b.NTok[i]))*TokNI] {
				put(uint32(v))
			}
			for _, v := range b.TokF[i*T*TokNF : (i*T+int(b.NTok[i]))*TokNF] {
				put(math.Float32bits(v))
			}
			for _, v := range b.OptI[i*O*OptNI : (i*O+int(b.NOpt[i]))*OptNI] {
				put(uint32(v))
			}
			if peek {
				rows++
				sl := e.slots[i]
				opp := 1 - sl.d.Player
				dk := pk.OppDeck[i]
				if dk < 0 || int(dk) >= len(decks) || int(dk) != sl.key[opp] {
					t.Fatalf("row %d: opponent deck %d, want %d", i, dk, sl.key[opp])
				}
				left := map[int32]int{}
				for k, v := range inDeck[dk] {
					left[k] = v
				}
				nh := 0
				for _, v := range pk.OppHand[i*PeekHand : (i+1)*PeekHand] {
					if v == 0 {
						continue
					}
					nh++
					if left[v]--; left[v] < 0 {
						t.Fatalf("row %d: hand card %d not in the opponent's deck (or too many)", i, v)
					}
				}
				if want := int(sl.p.HandN[opp]); nh != min(want, PeekHand) {
					t.Fatalf("row %d: %d hand cards exported, opponent holds %d", i, nh, want)
				}
				if nh > 0 {
					handRows++
				}
				ns := 0
				for _, v := range pk.OppSeen[i*PeekSeen : (i+1)*PeekSeen] {
					if v == 0 {
						continue
					}
					ns++
					if left[v]--; left[v] < 0 {
						t.Fatalf("row %d: seen card %d not in the opponent's deck beside the hand", i, v)
					}
				}
				if ns > 0 {
					seenRows++
				}
			}
			rng = splitmix(rng)
			actions[i] = int32(rng % uint64(b.NOpt[i]))
		}
		if err := e.Step(actions); err != nil {
			t.Fatal(err)
		}
	}
	if peek {
		t.Logf("%d rows: %d with an opponent hand, %d with seen opponent cards; %+v", rows, handRows, seenRows, e.Stats())
		if rows < 1000 || handRows < rows/2 || seenRows < rows/4 {
			t.Fatal("too few rows with targets")
		}
		col := make([]int32, len(e.pool.Cards)+1)
		if err := e.PoolColours(col); err != nil {
			t.Fatal(err)
		}
		nz := 0
		for _, v := range col[1:] {
			if v != 0 {
				nz++
			}
		}
		t.Logf("pool colours: %d of %d cards coloured", nz, len(col)-1)
	}
	return h.Sum64()
}

// TestPeek: the training-only targets match the real game, and binding them changes no view row.
func TestPeek(t *testing.T) {
	a, b := peekRun(t, false), peekRun(t, true)
	if a != b {
		t.Fatal("binding the peek buffers changed the view")
	}
}
