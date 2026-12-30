package organic

import (
	"fmt"
	"testing"
)

// TestQuietStage2 (exp 269): both switches off are bit-identical to the plain search; quiet play-outs go past their
// stop point and the games end; the second stage runs on close or unsure decisions (and the games end).
func TestQuietStage2(t *testing.T) {
	look202Skip(t)
	deals := lookDeals(2, 26900)
	stop := func(c *Config) { c.PlayoutStopZ, c.PlayoutStopEq, c.PlayoutStopStep, c.Playout = 2, 0.005, 4, 8 }
	plain, st0 := runLook(t, deals, 2, 4, stop)
	off, st1 := runLook(t, deals, 2, 4, func(c *Config) {
		stop(c)
		c.PoQuiet, c.PoStage2 = []bool{false, false}, []bool{false, false}
	})
	if fmt.Sprint(plain) != fmt.Sprint(off) || st0.PoPlayouts != st1.PoPlayouts || st0.PoEvals != st1.PoEvals {
		t.Fatal("po_quiet / po_stage2 off changed the games")
	}
	quiet, stQ := runLook(t, deals, 2, 4, func(c *Config) { stop(c); c.PoQuiet = []bool{true, false} })
	if len(quiet) != len(deals) || stQ.PoQuietExt == 0 {
		t.Fatalf("quiet: %d deals ended, %d play-outs extended", len(quiet), stQ.PoQuietExt)
	}
	s2, st2 := runLook(t, deals, 2, 4, func(c *Config) {
		stop(c)
		c.PoStage2, c.PoStage2K = []bool{true, false}, 8
	})
	if len(s2) != len(deals) || st2.Po2Dec[0]+st2.Po2Dec[1] == 0 {
		t.Fatalf("stage 2: %d deals ended, triggers %v", len(s2), st2.Po2Dec)
	}
	t.Logf("quiet: %d of %d play-outs extended; stage 2: %v triggers of %d searched moves, %d changed the move, "+
		"%.1f ms each", stQ.PoQuietExt, stQ.PoPlayouts, st2.Po2Dec, st2.PoDecisions, st2.Po2Changed,
		float64(st2.Po2Nanos)/1e6/float64(max(st2.Po2Dec[0]+st2.Po2Dec[1], 1)))
}
