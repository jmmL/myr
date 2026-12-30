//go:build cgo

package organic

import (
	"runtime"
	"sync/atomic"
	"testing"
)

// TestNetOutlivesItsForward: a network's C arrays are freed by its finalizer, so a forward must keep the network
// alive until the C code returns, even when the call is the network's last use. A collection is forced while the last
// forward of a network is running; the network must not have been finalized when the forward returns.
func TestNetOutlivesItsForward(t *testing.T) {
	look202Skip(t)
	defer withImpl(t, GoNetCLoop)()
	const B = 64
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 4), Batch: B, Seed: 5, Mulligans: 2})
	c := e.Config()
	T, O := c.Tokens, c.Options
	rows, want := make([]int32, B), make([]int32, B)
	for i := range rows {
		rows[i], want[i] = int32(i), WantBoth
	}
	src := &rowsSrc{tf: b.TokF, ti: b.TokI, ntok: b.NTok, gf: b.GloF, gi: b.GloI, oi: b.OptI, of: b.OptF, nopt: b.NOpt,
		deckI: b.DeckI, deckN: b.DeckN, deckK: DeckK, T: T, O: O, logits: make([]float32, B*O), value: make([]float32, B)}
	for name, forward := range map[string]func(n *GoNet){
		"one": func(n *GoNet) {
			// every token and option slot, empty ones too, so that a collection can finish inside the call
			n.ForwardWant(&GoScratch{}, WantBoth, b.TokF[:T*TokNF], b.TokI[:T*TokNI], T, b.GloF[:GloNF], b.GloI[:GloNI],
				b.OptI[:O*OptNI], b.OptF[:O*OptNF], O, b.DeckI[:DeckK], b.DeckN[:DeckK], src.logits[:O])
		},
		"rows": func(n *GoNet) { n.ForwardRows(&GoBatchScratch{}, src, rows, want) },
	} {
		t.Run(name, func(t *testing.T) {
			early := 0
			for try := 0; try < 10; try++ {
				var freed atomic.Bool
				n := aliveNet(t, &freed)
				stop, stopped := make(chan struct{}), make(chan struct{})
				go func() {
					defer close(stopped)
					for {
						select {
						case <-stop:
							return
						default:
							runtime.GC()
						}
					}
				}()
				forward(n)
				if freed.Load() {
					early++
				}
				close(stop)
				<-stopped
			}
			if early > 0 {
				t.Fatalf("%d of 10 networks were finalized while their forward ran", early)
			}
		})
	}
}

// aliveNet loads a network whose finalizer only notes that it ran (the C arrays are left to the process's end, so a
// failing test does not read freed memory).
func aliveNet(t *testing.T, freed *atomic.Bool) *GoNet {
	n, err := LoadGoNet(look202Net)
	if err != nil {
		t.Fatal(err)
	}
	runtime.SetFinalizer(n, nil)
	runtime.SetFinalizer(n, func(*GoNet) { freed.Store(true) })
	return n
}
