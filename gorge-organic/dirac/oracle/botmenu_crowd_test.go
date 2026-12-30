package oracle

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestCrowdedPaymentFaults: a payment from more than botMenuCrowd sources is still held against gorge's when each source has one
// way to pay, so that the hand search covers them all: a wrong life total after a big Blaze is reported.
func TestCrowdedPaymentFaults(t *testing.T) {
	t.Parallel()
	reg := synthReg(t)
	set := cardset.Raw(movedReproSet(t, [2][]string{{"Blaze"}, slices.Clone(basicLands)}))
	life := int32(20)
	b := &FuzzBoard{Seed: 5, Scenario: &Scenario{
		Format: scenarioFormat, Focus: "Blaze", Players: 2, Game: "constructed", Turn: 1, Phase: "main1", MaxTurns: 6, Filler: "basics", Opponent: "passive",
		Seats: map[string]ScenarioSeat{"p0": {Hand: []string{"Blaze"}, Life: &life, Battlefield: slices.Repeat([]string{"Mountain"}, botMenuCrowd+2)}, "p1": {Life: &life}}}}
	crowded := 0
	br := &BoardRun{Corpus: &Corpus{Reg: reg}, Table: func([]string) (cardset.Set, error) { return set, nil }}
	br.look = func(g *GorgeSide, r *realSide) {
		if g.fr == nil || g.fr.dk != DPriority {
			return
		}
		m := newBotMenu(1, &BotMenuStats{})
		for _, a := range r.fork(true).Step().Options {
			if a.Kind() != ActCast {
				continue
			}
			for range 40 { // X is random
				ln := m.kernelLine(r, a, nil, true)
				if ln == nil || len(ln.used) <= botMenuCrowd {
					continue
				}
				crowded++
				if why, dv := g.replayByHand(r, a, ln); why != "" || dv != nil {
					t.Errorf("the payment as it is: %q, %+v", why, dv)
				}
				ln.end.Life[0]++
				if why, dv := g.replayByHand(r, a, ln); dv == nil || dv.Field != "result Life[0]" {
					t.Errorf("a wrong life total is reported as %q, %+v", why, dv)
				}
				break
			}
		}
	}
	if o := br.Play(b); o.Verdict != "agree" {
		t.Errorf("the board: %s, %s", o.Verdict, o.Sig)
	}
	if crowded == 0 {
		t.Fatal("no Blaze was paid from that many Mountains")
	}
}
