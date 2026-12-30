package dirac

import (
	"reflect"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// StallPayLifeBlackPair as a pair refusal (kop.PairGuard): K'rrik, Son of
// Yawgmoth (kop.StatPayLifeBlack) beside a card that asks for {B} where the
// kernel offers no life for it. "For each {B} in a cost, you may pay 2 life
// rather than pay that mana" covers every cost (CR 107.4f, 118.1), and gorge
// offers it for these; the {B/P} table (static_paylifeblack.go) prices
// only casts and activated abilities. The rest, refused here at the game's
// start:
//
//   - the special actions: suspend, plot, turning a permanent face up for its
//     morph cost and unlocking a Room's door (CR 116.2), but not turning a
//     manifested card face up for its mana cost (face_turnuppip.go);
//   - a cost a resolving ability asks for (an "unless you pay {B}", echo), but
//     not a trigger's own "you may pay {2}{B}" or extort's {W/B}
//     (cost_trighybrid.go payHybLife);
//   - a madness or miracle cost, printed or granted: the offer is posed as the
//     trigger resolves, when the table read is the game's own;
//   - a cost a static grants (Static.GrantCost), which the {B/P} table leaves;
//   - a mana ability's own {B};
//   - a cost the {B/P} table leaves as it was: a {2/B} pip, or more Phyrexian
//     pips than a cost holds.
const StallPayLifeBlackPair = 132

func init() { stallNames[StallPayLifeBlackPair] = "paylifeblack" }

// DebugPayLifeBlackNoPairGuard is the mutation: the refusal is off and the pair
// plays, the kernel offering no life for those costs.
var DebugPayLifeBlackNoPairGuard bool

// payLifeBlackPairOn: t holds both halves (prep.payLifeBlackPair).
func payLifeBlackPairOn(t *kop.Table) bool {
	return tableHasStatic(t, kop.StatPayLifeBlack) &&
		cardsWith(t, func(c *kop.CardDef) bool { return payLifeBlackGap(t, c) })
}

// payLifeBlackCard: c has the static.
func payLifeBlackCard(c *kop.CardDef) bool {
	for j := range c.Abilities {
		if a := &c.Abilities[j]; a.Kind == kop.AbStatic && a.Static.Kind == kop.StatPayLifeBlack {
			return true
		}
	}
	return false
}

// payLifeBlackGap: c asks for {B} in a cost the {B/P} table does not price.
func payLifeBlackGap(t *kop.Table, c *kop.CardDef) bool {
	switch {
	case c.HasPlot && c.PlotCost.HasColour(kop.B),
		c.Suspend != 0 && c.SuspendCost.HasColour(kop.B),
		c.HasMadness && c.MadnessCost.HasColour(kop.B),
		c.MiracleCost.HasColour(kop.B),
		c.MorphFamily != 0 && c.MorphCost.HasColour(kop.B),
		blackPipsKept(reflect.ValueOf(c).Elem()):
		return true
	case c.FaceMode == kop.FaceRoom && len(c.Faces) == 8:
		for _, f := range c.Faces[:2] {
			if t.Cards[f].Cost.HasColour(kop.B) {
				return true
			}
		}
	}
	for j := range c.Abilities {
		a := &c.Abilities[j]
		if a.Kind == kop.AbStatic && (a.Static.Kind == kop.StatMadnessGrant || a.Static.Kind == kop.StatMiracleGrant ||
			a.Static.GrantCost.HasColour(kop.B)) {
			return true
		}
		if a.Kind == kop.AbMana && a.Cost.Mana.HasColour(kop.B) || progAsksBlack(a) {
			return true
		}
	}
	return false
}

// progAsksBlack: a's program asks for a {B} other than as a trigger's own cost
// of mana (and life), whose {B} pips are announced as {B/P}
// (cost_trighybrid.go payHybLife).
func progAsksBlack(a *kop.Ability) bool {
	for i := range a.Prog {
		in := &a.Prog[i]
		own := i == 0 && a.Kind == kop.AbTriggered && in.Op == kop.OpIfPaid && in.C&0xF == kop.PayMana &&
			in.B.N>>(3*kop.B)&7+int16(kop.PayManaHybN(in.F)) <= int16(len(kop.ManaCost{}.Hyb)) &&
			!(len(a.Prog) > 1 && a.Prog[1].Op == kop.OpIfPaid && a.Prog[1].C&0xF == kop.PayExileGrave)
		if !own && paysBlack(in) {
			return true
		}
	}
	return false
}

// paysBlack: in asks for a {B}, or a hybrid pip with a black half, as it
// resolves.
func paysBlack(in *kop.Instr) bool {
	if in.Op != kop.OpUnlessPaid && in.Op != kop.OpIfPaid && in.Op != kop.OpUnlessSwitched {
		return false
	}
	switch in.C & 0xF {
	case kop.PayMana:
		c := manaOf(0, in.B.N)
		kop.PayManaHyb(in.F, &c)
		return c.HasColour(kop.B)
	case kop.PayManaX:
		x, ok := trigXColorOf(in)
		c := manaOf(0, int16(in.F))
		return ok && x == uint8(kop.B) || c.HasColour(kop.B)
	}
	return false
}

// blackPipsKept reports whether v holds, by value or in a slice, a mana cost
// with a {B} that ManaCost.BlackPhyrexian leaves.
func blackPipsKept(v reflect.Value) bool {
	if m, ok := v.Addr().Interface().(*kop.ManaCost); ok {
		c := m.BlackPhyrexian()
		return !c.BlackLife() && (c.Pips[kop.B] != 0 || c.Hyb[0] == kop.HybTwobrid && !c.Phyrexian() && c.HasColour(kop.B))
	}
	switch v.Kind() {
	case reflect.Struct:
		for i := 0; i < v.NumField(); i++ {
			if v.Type().Field(i).IsExported() && blackPipsKept(v.Field(i)) {
				return true
			}
		}
	case reflect.Array, reflect.Slice:
		for i := 0; i < v.Len(); i++ {
			if k := v.Type().Elem().Kind(); k != reflect.Struct && k != reflect.Array && k != reflect.Slice {
				return false
			}
			if blackPipsKept(v.Index(i)) {
				return true
			}
		}
	}
	return false
}
