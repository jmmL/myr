package adapter

import (
	"slices"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

// Ways to play a card that its owner can't pay for now, for the seats of Config.HandTap (people): a client shows them beside the ways
// that can be paid for, so that a kicker one land short is seen before the card is cast without it. They stand in the view alone, as
// potential actions with Payable false, and never in a decision, so answers and recordings don't change.

// unpaid lists them for the cards of the hand that the pending priority decision offers a play of.
func (b *board) unpaid(p state.PlayerID) []decision.PotentialAction {
	g := b.game
	if !g.handTaps(uint8(p)) || g.pay != nil {
		return nil
	}
	live := func(o dirac.Obj) bool {
		return g.kp.Objs[o].Zone == kop.ZoneHand && slices.ContainsFunc(g.d.Options[:g.d.N], func(a dirac.Action) bool {
			return a.Kind() != dirac.AkPass && dirac.Obj(a.Source()) == o
		})
	}
	no := false
	var out []decision.PotentialAction
	rich := new(dirac.Decision)
	for _, u := range g.s.UnpaidPlays(g.d.Options[:g.d.N], live, rich, nil) {
		o := g.priorityEntry(uint8(p), u.Act).opt
		label := o.Label
		if o.Kind == "cast" {
			label = b.castLabel(o.Obj, g.cardName(canon.Ref(dirac.Obj(u.Act.Source()))), o.Mode, o.AltCostIndex, castPerm(u.Act))
		}
		a := decision.PotentialAction{Kind: o.Kind, Obj: o.Obj, Ability: o.Ability, Mode: o.Mode, AltCostIndex: o.AltCostIndex, Label: label,
			Payable: &no, Cost: manaNotation(&u.Cost), Missing: manaNotation(&u.Missing)}
		if g.paysOtherwise(u.Act) {
			a.Missing = "" // creatures or cards can pay part of it
		}
		out = append(out, a)
	}
	// A cost without mana that the engine finds nothing to pay with. The plain cast on offer shows that the time is right and
	// the targets are there.
	for _, a := range g.d.Options[:g.d.N] {
		src := dirac.Obj(a.Source())
		if a.Kind() != dirac.AkCast || a.Mode() != 0 || !live(src) || !g.ownAlternative(g.kp.Objs[src].Card) {
			continue
		}
		if !slices.ContainsFunc(rich.Options[:rich.N], func(x dirac.Action) bool {
			if x.Kind() == dirac.AkPass || dirac.Obj(x.Source()) != src {
				return false
			}
			o := g.priorityEntry(uint8(p), x).opt
			return o.Kind == "cast" && o.AltCostIndex > 0
		}) && rich.N > 0 {
			id := g.ids.obj(canon.Ref(src))
			out = append(out, decision.PotentialAction{Kind: "cast", Obj: id, AltCostIndex: 1, Label: b.castLabel(id, g.cardName(canon.Ref(src)), "", 1, -1), Payable: &no})
		}
	}
	return out
}

// ownAlternative reports whether card c prints one alternative cost that is open at any time ("You may sacrifice a nontoken black
// creature rather than pay this spell's mana cost"). One with a condition may be closed for another reason than its cost.
func (g *Game) ownAlternative(c dirac.CardID) bool {
	f := g.face(c)
	if f == nil {
		return false
	}
	n := 0
	for i := range f.Statics {
		st := &f.Statics[i]
		if st.Mode != "AlternativeCost" {
			continue
		}
		n++
		if st.ParamStr(cards.PKValidSA) != "Spell.Self" {
			return false
		}
		for k := range st.Params {
			if !slices.Contains([]string{"Mode", "ValidSA", "EffectZone", "Cost", "Description"}, k) {
				return false
			}
		}
	}
	return n == 1
}

// paysOtherwise reports a play whose card lets more than mana pay for it.
func (g *Game) paysOtherwise(a dirac.Action) bool {
	f := g.face(g.kp.Objs[a.Source()].Card)
	return f == nil || slices.ContainsFunc(f.Keywords, func(k string) bool {
		return slices.ContainsFunc([]string{"Convoke", "Delve", "Improvise", "Waterbend", "Harmonize", "Emerge"}, func(w string) bool { return strings.HasPrefix(k, w) })
	})
}

// manaNotation is a cost as Option.Cost has it: "3 W W".
func manaNotation(c *kop.ManaCost) string {
	var out []string
	for range c.X {
		out = append(out, "X")
	}
	if c.Generic > 0 {
		out = append(out, strconv.Itoa(int(c.Generic)))
	}
	for i, n := range c.Pips {
		for range n {
			out = append(out, "WUBRGC"[i:i+1])
		}
	}
	for _, h := range c.Hyb {
		var half []string
		for i := range "WUBRGC" {
			if h>>i&1 != 0 {
				half = append(half, "WUBRGC"[i:i+1])
			}
		}
		if len(half) > 0 {
			out = append(out, strings.Join(half, "/"))
		}
	}
	return strings.Join(out, " ")
}
