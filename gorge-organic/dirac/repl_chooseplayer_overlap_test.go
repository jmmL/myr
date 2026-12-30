package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// An as-enters opponent choice is refused only beside an enters replacement
// that can apply to the choosing card (CR 614.12, 616.1).
func TestEntersReplMayApply(t *testing.T) {
	spy := kop.CardDef{Name: "Spy", Types: kop.TArtifact}
	tbl := &kop.Table{Filters: []kop.Filter{{}, {Types: kop.TCreature}, {}, {Types: kop.TCreature, Or: 2}}}
	host := func(f kop.FilterID) *kop.CardDef {
		return &kop.CardDef{Abilities: []kop.Ability{{Kind: kop.AbReplacement,
			Repl: kop.Repl{Kind: kop.ReplOthersEnterProgram, Filter: f}}}}
	}
	for name, c := range map[string]struct {
		f    kop.FilterID
		want bool
	}{"everything": {0, true}, "creatures only": {1, false}, "creatures or anything": {3, true}} {
		if got := entersReplMayApply(tbl, host(c.f), &spy); got != c.want {
			t.Errorf("%s: may apply = %v, want %v", name, got, c.want)
		}
	}
}
