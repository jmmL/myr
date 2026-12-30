package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestMayMillAskIsItsOwn pins the may-mill election's ask value, and the two
// neighbouring raGenManifestDread offsets (modal activation), off the families
// that share the range: resolveOptionsGen dispatches on res.ask alone.
func TestMayMillAskIsItsOwn(t *testing.T) {
	if raGenDigAllOpt == raGenModalMode {
		t.Fatalf("raGenDigAllOpt (%d) aliases raGenModalMode", raGenDigAllOpt)
	}
	if raGenCmdZone == raGenModalTarget {
		t.Fatalf("raGenCmdZone (%d) aliases raGenModalTarget", raGenCmdZone)
	}

	// The behavioural half: a real may-mill ask (OpMill with MvMayMill, the
	// one lower_effect.go's MvMayMill would emit) must reach the confirm
	// election.
	prog := []kop.Instr{{Op: kop.OpMill, Obj: kop.RefController, A: kop.Const(2), C: kop.MvMayMill}}
	sc := czScen(t, prog)
	if sc.s.exec(sc.k, &prog[0]) || sc.s.res.ask != raGenMayMill {
		t.Fatalf("precondition: no may-mill ask, res.ask %d", sc.s.res.ask)
	}
	var d Decision
	sc.s.resolveOptionsGen(sc.k, &d)
	if d.Sub == ChGenPayMode {
		t.Fatal("the may-mill ask resolved as a pay/decline election")
	}
	if d.Sub != ChGenConfirm || d.N != 2 {
		t.Fatalf("may-mill options: sub %d n %d, want confirm yes/no", d.Sub, d.N)
	}
}
