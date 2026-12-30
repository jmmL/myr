package dirac

import (
	"reflect"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// kop.StatPayLifeBlack (K'rrik, Son of Yawgmoth): "For each {B} in a cost, you
// may pay 2 life rather than pay that mana." Each {B} its controller owes is a
// {B/P} pip (gorge pay.PayerCost), so the player's casts and activations are
// priced, announced and paid on a second table: the game's own with every {B}
// pip of a cost printed Phyrexian (mana_phyrexian.go does the rest). A state
// reads that table only while such a player's priority is posed or answered
// and while their spell or ability is being built; s.tbl is the game's own
// table again before Step or Apply returns. A mana value, a colour and a
// devotion count read a Phyrexian pip as the {B} it was.

// DebugNoPayLifeBlack reads the static as absent (mutation tests).
var DebugNoPayLifeBlack bool

// payLifeBlackTable is t with its {B} pips Phyrexian, nil when no card of t
// has the static.
func payLifeBlackTable(t *kop.Table) *kop.Table {
	if !tableHasStatic(t, kop.StatPayLifeBlack) {
		return nil
	}
	c := new(kop.Table)
	*c = *t
	c.Cards = append([]kop.CardDef(nil), t.Cards...)
	for i := range c.Cards {
		cd := &c.Cards[i]
		cd.Abilities = append([]kop.Ability(nil), cd.Abilities...)
		for j := range cd.Abilities {
			if a := &cd.Abilities[j]; a.Kind != kop.AbMana {
				blackPipsPhyrexian(reflect.ValueOf(&a.Cost).Elem())
			}
		}
		ab := cd.Abilities
		cd.Abilities = nil
		blackPipsPhyrexian(reflect.ValueOf(cd).Elem())
		cd.Abilities = ab
	}
	return c
}

// blackPipsPhyrexian converts every kop.ManaCost held in v by value.
func blackPipsPhyrexian(v reflect.Value) {
	if m, ok := v.Addr().Interface().(*kop.ManaCost); ok {
		*m = m.BlackPhyrexian()
		return
	}
	switch v.Kind() {
	case reflect.Struct:
		for i := 0; i < v.NumField(); i++ {
			if v.Type().Field(i).IsExported() {
				blackPipsPhyrexian(v.Field(i))
			}
		}
	case reflect.Array:
		for i := 0; i < v.Len(); i++ {
			blackPipsPhyrexian(v.Index(i))
		}
	}
}

// payTable switches s to the {B/P} table when on and returns the prep to read;
// payTableDone switches it back. k is the game's own prep.
func (s *State) payTable(k *prep, on bool) *prep {
	if !on {
		return k
	}
	s.tbl = uint16(k.blackTbl - 1)
	return s.k()
}

func (s *State) payTableDone(k *prep) {
	if k.blackTbl != 0 {
		s.tbl = k.self
	}
}

// paysLifeForBlack reports whether p controls the static.
func (s *State) paysLifeForBlack(k *prep, p uint8) bool {
	if k.blackTbl == 0 || DebugNoPayLifeBlack {
		return false
	}
	on := false
	s.eachStatic(k, func(st statSrc) bool {
		on = on || st.ctrl == p && st.a.Kind == kop.AbStatic && st.a.Static.Kind == kop.StatPayLifeBlack
		return !on
	})
	return on
}

// DebugBlackLifeKept prices a play with life for its {B} pips after a prefix of
// its search sacrificed the static's source (mutation tests).
var DebugBlackLifeKept bool

// plainOnceGone is the prep p's play is priced from at a node of a prefix
// search: once the prefix has sacrificed the static's own source (Phyrexian
// Tower eating K'rrik), the {B} pips are owed in mana again, since no pip was
// announced before it (CR 601.2b, 601.2g). s is the search's fork.
func (s *State) plainOnceGone(k *prep, p uint8) *prep {
	if k.plainTbl == 0 || DebugBlackLifeKept {
		return k
	}
	b := s.tbl
	s.tbl = uint16(k.plainTbl - 1)
	own := s.k()
	if s.paysLifeForBlack(own, p) {
		s.tbl = b
		return k
	}
	return own
}

// buildPaysLifeForBlack is paysLifeForBlack for the spell or ability being
// built. Once a pip is announced the answer stands to the end of the payment
// (CR 601.2b): the cost may sacrifice the static's own source.
func (s *State) buildPaysLifeForBlack(k *prep) bool {
	if k.blackTbl == 0 {
		return false
	}
	b := s.bld()
	if b.pipN == 0 {
		b.lifeB = b.e.kind != seTrigger && s.paysLifeForBlack(k, b.e.ctrl)
	}
	return b.lifeB
}

// buildStepPaying is buildStep on the table the player being asked pays from.
func (s *State) buildStepPaying(k *prep, d *Decision) bool {
	if k.blackTbl == 0 {
		return s.buildStep(k, d)
	}
	done := s.buildStep(s.payTable(k, s.buildPaysLifeForBlack(k)), d)
	s.payTableDone(k)
	return done
}
