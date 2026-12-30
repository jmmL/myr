package oracle

import (
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestTowerBeforeASorcery: entwined Gravedig is paid with Phyrexian Tower's {B}{B} for Drownyard Lurker, an Island and an Eldrazi
// Spawn, beside Marionette Apprentice. The kernel uses the Tower before the cast, so that the Lurker can be a target, and the
// Apprentice's first trigger resolves then (CR 117.4, 605.3a); the Spawn's waits on the stack above Gravedig (CR 603.3b). gorge
// can play the same line, and a line with another life total is still reported.
func TestTowerBeforeASorcery(t *testing.T) {
	t.Parallel()
	reg := synthReg(t)
	const lurker, gravedig = "Drownyard Lurker", "Gravedig"
	names := []string{lurker, gravedig, "Phyrexian Tower", "Marionette Apprentice", "Glaring Fleshraker"}
	set := cardset.Raw(movedReproSet(t, [2][]string{names, slices.Clone(basicLands)}))
	life := int32(20)
	b := &FuzzBoard{Maker: lurker, Float: "CCCCCCC", Seed: 7, Scenario: &Scenario{
		Format: scenarioFormat, Focus: gravedig, Players: 2, Game: "constructed", Turn: 1, Phase: "main1", MaxTurns: 6, Filler: "basics", Opponent: "passive",
		Seats: map[string]ScenarioSeat{
			"p0": {Hand: []string{gravedig, lurker}, Life: &life, Battlefield: []string{"Phyrexian Tower", "Island", "Marionette Apprentice"},
				Graveyard: []string{"Glaring Fleshraker"}},
			"p1": {Life: &life}}}}
	compared := 0
	br := &BoardRun{Corpus: &Corpus{Reg: reg}, Table: func([]string) (cardset.Set, error) { return set, nil }}
	br.look = func(g *GorgeSide, r *realSide) {
		if g.fr == nil || g.fr.dk != DPriority || compared > 0 {
			return
		}
		for _, a := range r.fork(true).Step().Options {
			if a.Kind() != ActCast || a.Mode() == 0 || !strings.HasPrefix(g.playName(a), gravedig) {
				continue
			}
			for seed := range uint64(40) { // what the Tower takes is random
				ln := newBotMenu(seed, &BotMenuStats{}).kernelLine(r, a, nil, true)
				if ln == nil || ln.end.Life[1] != life-1 || ln.end.NStack != 2 || !slices.Contains(g.named(ln.answers), "choose:sacrifice(#1,-,0)="+lurker) {
					continue
				}
				compared++
				if why, dv := g.replayByHand(r, a, ln); why != "" || dv != nil {
					t.Errorf("the payment as it is: %q, %+v", why, dv)
				}
				ln.end.Life[1]--
				if why, dv := g.replayByHand(r, a, ln); dv == nil {
					t.Errorf("a wrong life total is reported as %q", why)
				}
				break
			}
		}
	}
	if o := br.Play(b); o.Verdict != "agree" {
		t.Errorf("the board: %s, %s", o.Verdict, o.Sig)
	}
	if compared == 0 {
		t.Fatal("the entwined Gravedig with the Tower's trigger resolved first never came up")
	}
}
