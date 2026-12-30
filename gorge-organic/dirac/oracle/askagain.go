package oracle

import (
	"fmt"
	"slices"
)

// askAgain steps a copy of the side's position, whose question is posed and not
// yet answered, and reports how the copy's question differs ("" when it is the
// same one). A search copies a state at a question and steps the copy
// (organic's look-ahead deals a world and steps it), so asking twice must pose
// the same question.
func (r *realSide) askAgain() (diff string) {
	f := &realSide{}
	f.s.CopyFrom(&r.s)
	defer func() {
		if x := recover(); x != nil {
			diff = fmt.Sprintf("the engine panics: %v", x)
		}
	}()
	f.s.StepInto(&f.d)
	a, b := &r.d, &f.d
	if a.Kind != b.Kind || a.Player != b.Player || a.Sub != b.Sub || !slices.Equal(a.Options[:a.N], b.Options[:b.N]) {
		return fmt.Sprintf("kind %d.%d for p%d with %d options, then kind %d.%d for p%d with %d", a.Kind, a.Sub, a.Player, a.N, b.Kind, b.Sub, b.Player, b.N)
	}
	return ""
}
