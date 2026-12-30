package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// CR 614.12 and 707.5: Visage Bandit entering as a copy of Dust Animus enters
// with the copied "If you control five or more untapped lands, Dust Animus
// enters with two +1/+1 counters and a lifelink counter on it", read on the
// Bandit's own entry.
func TestCloneEntersWithCopiedConditionalCounters(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		name            string
		lands           int
		plus, lifelinks int32
	}{
		{"five untapped lands", 5, 2, 1},
		{"four untapped lands", 4, 0, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			reg := testutil.CorpusRegistry(t)
			e, cfg := searchEngine(t, reg, "Dust Animus", "Visage Bandit",
				"Plains", "Plains", "Plains", "Plains", "Plains")
			animus := searchMoveByName(t, e, "Dust Animus", state.ZBattlefield)
			if got := e.G.Obj(animus).Counter("P1P1"); got != 0 {
				t.Fatalf("the original entered with %d +1/+1 counters and no lands", got)
			}
			for i := 0; i < tc.lands; i++ {
				searchMoveByName(t, e, "Plains", state.ZBattlefield)
			}
			bandit := searchMoveByName(t, e, "Visage Bandit", state.ZHand)
			addMana(t, e, 0, "CCCU")
			// The plain cast: castCardByName would take the plot option.
			cast := -1
			for _, o := range e.Pending().Options {
				if o.Kind == "cast" && o.Obj == bandit && o.Mode == "" {
					cast = o.Index
				}
			}
			if cast < 0 {
				t.Fatalf("no plain cast of the Bandit: %+v", e.Pending().Options)
			}
			submitChoices(t, e, cast)
			d := passUntilAsk(t, e)
			if d == nil || d.Kind != decision.KChoose || d.ResumeKind != "etb" {
				t.Fatalf("no copy election: %+v", d)
			}
			idx := -1
			for _, o := range d.Options {
				if o.Kind == "clone" && o.Obj == animus {
					idx = o.Index
				}
			}
			if idx < 0 {
				t.Fatal("Dust Animus is not offered as a template")
			}
			submitChoices(t, e, idx)
			passUntilStackEmpty(t, e, 40)
			o := e.G.Obj(bandit)
			if o == nil || o.Zone != state.ZBattlefield || o.Face().Name != "Dust Animus" {
				t.Fatalf("the Bandit is not a copy of Dust Animus on the battlefield: %+v", o)
			}
			if got := o.Counter("P1P1"); got != tc.plus {
				t.Errorf("+1/+1 counters = %d, want %d (counters %v)", got, tc.plus, o.Counters)
			}
			if got := o.Counter("Lifelink"); got != tc.lifelinks {
				t.Errorf("lifelink counters = %d, want %d (counters %v)", got, tc.lifelinks, o.Counters)
			}
			replayCheck(t, e, cfg)
		})
	}
}
