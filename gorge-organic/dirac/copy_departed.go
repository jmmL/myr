package dirac

import "github.com/adams-shaun/gorge/dirac/kop"

// A trigger that copies the spell whose cast put it on the stack ("when you
// cast this spell, copy it ...", storm, Thousand-Year Storm) still copies that
// spell once it left the stack, countered for one: the effect uses its last
// known information (CR 608.2h, 702.40a). gorge keeps the departed spell on the
// waiting ability (state.Object.CopySource); here the spell's stack entry is
// kept in a cold region that only a table with such a trigger has. The waiting
// entry names its record in etbSrc, which only a spell uses otherwise: the
// spell's object can't name it, because the same card may be cast again
// meanwhile (CR 400.7).

// departedSpell is one kept spell: its entry, and the kick records mint reads
// by object.
type departedSpell struct {
	e  stackEntry
	ka uint8
	mk uint8
}

// maxDeparted bounds the spells kept at once; one more stalls the game.
const maxDeparted = 4

var coldDeparted = newCold[departedSpell]("departedSpells", func(g *genPrep) int {
	if g.anyCopyTrig {
		return maxDeparted
	}
	return 0
})

// DebugDepartedCopySkip keeps no departed spell: its copies are not made
// (mutation test only).
var DebugDepartedCopySkip bool

// prepCopyTrig sets genPrep.anyCopyTrig: some trigger copies the spell that
// fired it.
func prepCopyTrig(t *kop.Table, g *genPrep) {
	for i := range t.Cards {
		cd := &t.Cards[i]
		if cd.Casualty != 0 || cd.Conspire || cd.Storm {
			g.anyCopyTrig = true
		}
		for j := range cd.Abilities {
			for _, in := range cd.Abilities[j].Prog {
				if copiesTrigSpell(&in) {
					g.anyCopyTrig = true
				}
			}
		}
	}
}

func copiesTrigSpell(in *kop.Instr) bool {
	return (in.Op == kop.OpCopySpell || in.Op == kop.OpDemonstrate) && in.Obj == kop.RefTriggerObj
}

// copyTrigEntry reports whether the stack entry e is a trigger that copies the
// spell o.
func (k *prep) copyTrigEntry(e *stackEntry, o Obj) bool {
	if e.kind == seSpell || e.trigObj != o {
		return false
	}
	switch {
	case e.ab == abStorm:
		return true
	case e.ab == abDelayed:
		return kop.Op(e.trigAmt) == kop.OpCopySpell
	case int(e.ab) < len(k.t.Cards[e.card].Abilities):
		for i := range k.t.Cards[e.card].Abilities[e.ab].Prog {
			if copiesTrigSpell(&k.t.Cards[e.card].Abilities[e.ab].Prog[i]) {
				return true
			}
		}
	}
	return false
}

// keepDeparted keeps the spell e, which is leaving the stack unresolved, for
// the triggers on the stack that will copy it. Call it before the object
// changes zone, while its kick records stand.
func (s *State) keepDeparted(k *prep, e *stackEntry) {
	recs := coldDeparted.of(s)
	if len(recs) == 0 || DebugDepartedCopySkip {
		return
	}
	at := 0
	for j := 0; j < int(s.sp); j++ {
		w := &s.stack[j]
		if w.etbSrc != 0 || !k.copyTrigEntry(w, e.obj) {
			continue
		}
		if at == 0 {
			if at = s.freeDeparted(len(recs)); at == 0 {
				s.stall(StallStack)
				return
			}
			recs[at-1] = s.copyRecordOf(k, e)
		}
		w.etbSrc = Obj(at)
	}
}

// freeDeparted is the number (from 1) of a record no waiting trigger names, 0
// when every one is named.
func (s *State) freeDeparted(n int) int {
	for at := 1; at <= n; at++ {
		if !s.departedNamed(at) {
			return at
		}
	}
	return 0
}

func (s *State) departedNamed(at int) bool {
	for j := 0; j < int(s.sp); j++ {
		if s.stack[j].kind != seSpell && int(s.stack[j].etbSrc) == at {
			return true
		}
	}
	return s.res.active && s.res.e.kind != seSpell && int(s.res.e.etbSrc) == at
}

// departedXt reports whether a kept spell still needs extra-target entry i.
func (s *State) departedXt(i uint8) bool {
	for at, r := range coldDeparted.of(s) {
		if r.e.xi == i && s.departedNamed(at+1) {
			return true
		}
	}
	return false
}

// copySource finds the spell src for the resolving copy effect: the one it
// kept, else the one on the stack below it.
func (s *State) copySource(k *prep, src Obj) (departedSpell, bool) {
	if e := &s.res.e; e.kind != seSpell && e.etbSrc != 0 && src == e.trigObj {
		if recs := coldDeparted.of(s); int(e.etbSrc) <= len(recs) {
			return recs[e.etbSrc-1], true
		}
	}
	si := s.spellStackIndex(src)
	if si < 0 {
		return departedSpell{}, false
	}
	return s.copyRecordOf(k, &s.stack[si]), true
}

// copyRecordOf is the spell entry e as a copy of it reads it.
func (s *State) copyRecordOf(k *prep, e *stackEntry) departedSpell {
	r := departedSpell{e: *e}
	if hasKicker2(&k.t.Cards[r.e.card]) {
		// the two-alternative Kicker's alternatives (kw_kickalt.go): one
		// kicked family per card (kgen refuses the Multikicker pair), so the
		// shared byte is the copy's whole kicked record
		r.ka = s.kickAltBits(r.e.obj)
	}
	r.mk = uint8(s.multikickCount(&r.e)) // CR 707.10: the copy keeps the spell's kicked status, the count included
	return r
}
