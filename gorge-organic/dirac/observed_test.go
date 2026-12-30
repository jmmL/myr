package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

func TestObservedPriorityRestoresLegalMoves(t *testing.T) {
	original := newScen(t, LockstepConfig(SurfaceAutopay))
	original.perm(v.Plains, 0)
	original.hand(v.Plains, 0)
	original.hand(v.GrizzlyBears, 0)
	original.perm(v.GrizzlyBears, 1)
	original.s.SetNoElide(true)
	want := original.s.Step()
	var p Projection
	original.s.Project(&p)
	var rebuilt State
	if err := rebuilt.InitObservedPriority(v.Table, &p, original.s.StartingPlayer(), 0, 1); err != nil {
		t.Fatal(err)
	}
	rebuilt.SetNoElide(true)
	got := rebuilt.Step()
	if got.Kind != want.Kind || got.Player != want.Player || !slices.Equal(got.Options[:got.N], want.Options[:want.N]) {
		t.Fatalf("rebuilt priority: got %v, wanted %v", got.Options[:got.N], want.Options[:want.N])
	}
	if got.N < 2 {
		t.Fatalf("expected a real choice")
	}
	for _, move := range got.Options[:got.N] {
		if move.Kind() == AkPlayLand {
			rebuilt.Apply(move)
			_ = rebuilt.Step()
			if rebuilt.pl[0].landsPlayed != 1 {
				t.Fatal("rebuilt game could not play and advance a land move")
			}
			p.Step = kop.StepBlockers
			if err := rebuilt.InitObservedPriority(v.Table, &p, 0, 0, 1); err == nil {
				t.Fatal("unsupported combat root accepted")
			}
			return
		}
	}
	t.Fatal("rebuilt game did not offer the land")
}
