package organic

// Move trace (exp 245 parity gates): with Config.MoveTrace set, every finished game appends one JSON line with its
// deal, game id, reported seat, end code, winner, turns and the moves applied in order. Two builds that play a deal
// move for move write the same line; organic/parity_245.py compares the files by deal and reports the first move
// where they part. The same file (with a slot field of its own for the moves) is patched into the crowned library
// for the reference side (organic/patches/245-trace-ref.patch on claude/214-a8-sel; there the moves are sl.mtrace).

import (
	"os"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
)

// traceGame appends sl's finished game to Config.MoveTrace.
func (e *Env) traceGame(sl *slot, code, winner int32, moves []dirac.Action) {
	var b strings.Builder
	b.WriteString(`{"deal":`)
	b.WriteString(strconv.Itoa(sl.deal))
	b.WriteString(`,"game":`)
	b.WriteString(strconv.FormatInt(sl.game, 10))
	b.WriteString(`,"seat":`)
	b.WriteString(strconv.Itoa(sl.seatRep))
	b.WriteString(`,"code":`)
	b.WriteString(strconv.Itoa(int(code)))
	b.WriteString(`,"winner":`)
	b.WriteString(strconv.Itoa(int(winner)))
	b.WriteString(`,"turns":`)
	b.WriteString(strconv.Itoa(int(sl.s.Turn())))
	if code == EndDraw && gameStopped(&sl.s) { // exp 298: why the engine stopped the game
		b.WriteString(`,"stop":"`)
		b.WriteString(dirac.StallName(sl.s.StallReason()))
		b.WriteByte('"')
	}
	b.WriteString(`,"moves":[`)
	for k, a := range moves {
		if k > 0 {
			b.WriteByte(',')
		}
		b.WriteString(strconv.FormatUint(uint64(a), 10))
	}
	b.WriteString(`],"cards":[`) // exp 295: each object's card, so a comparison can see through identical copies
	for o := 0; o < sl.s.NumObjs(); o++ {
		if o > 0 {
			b.WriteByte(',')
		}
		b.WriteString(strconv.Itoa(int(sl.s.ObjCard(dirac.Obj(o)))))
	}
	b.WriteString("]}\n")
	e.dumpMu.Lock()
	defer e.dumpMu.Unlock()
	f, err := os.OpenFile(e.cfg.MoveTrace, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	if err != nil {
		return
	}
	f.WriteString(b.String())
	f.Close()
}
