package adapter

import (
	"slices"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/decision"
)

// Lands tapped by hand, for the seats of Config.HandTap (people). Two things are added to their decisions, in the rules engine's own
// shapes, so that a client needs nothing new:
//
//   - at priority, after every other option, an "activate" option for each way to tap or sacrifice a source for mana. The mana floats, and
//     the next play spends it first;
//   - an announced cast (Intent.Announce) opens a payment window (Decision.ManaPayment) before the cast begins: tap sources one by one,
//     undo, let the engine pay the rest, or cancel. The cast begins once the floating mana covers its cost. A cast with {X} waits for the
//     answer that says so, since more mana is a larger X. Targets and modes are asked after the window.
//
// A cost that a resolution asks for (ward, "you may pay {R}. If you do") gets "activate" options too, for the taps that pay towards it.
//
// The kernel sees only mana that floats and an ordinary cast or answer.

// handPay is a cast being paid for by hand.
type handPay struct {
	act   dirac.Action
	label string
	cost  kop.ManaCost
	// before is the position before each tap that can be undone, the oldest first. A sacrifice or a payment of life can't be undone,
	// and empties it.
	before []*dirac.State
}

func (h *handPay) clone() *handPay {
	if h == nil {
		return nil
	}
	c := *h
	c.before = slices.Clone(h.before) // the positions themselves never change
	return &c
}

func (g *Game) handTaps(p uint8) bool { return g.cfg.HandTap>>p&1 != 0 }

// addTaps adds a priority decision's taps.
func (g *Game) addTaps() {
	if p := uint8(g.pend.Player); g.handTaps(p) {
		g.scratch()
		g.offerTaps(g.s.ManaTaps(p, g.ws, nil))
	}
}

// addCostTaps adds the taps that pay towards the cost a resolution asks for: those that leave the automatic payment fewer sources to
// tap, and the cost still payable. A cost without mana gets none.
func (g *Game) addCostTaps() {
	p := uint8(g.pend.Player)
	if !g.handTaps(p) {
		return
	}
	g.scratch()
	var pay dirac.Action
	owed := 0
	for _, a := range g.acts {
		if owed = g.s.SourcesFor(p, a, g.ws); owed > 0 {
			pay = a
			break
		}
	}
	if owed == 0 {
		return
	}
	next := new(dirac.State)
	g.offerTaps(slices.DeleteFunc(g.s.ManaTaps(p, g.ws, nil), func(t dirac.ManaTap) bool {
		next.CopyFrom(&g.s)
		next.Tap(p, t)
		next.StepInto(&g.wd)
		return !slices.Contains(g.wd.Options[:g.wd.N], pay) || next.SourcesFor(p, pay, g.ws) >= owed
	}))
}

// offerTaps adds the sacrifices and exerts first and the bare taps after them. A sacrifice or an exert is a play of its own, with a button on the card; a client
// takes a "Tap X for mana" for a click on the card. Neither makes an automatic pass stop.
func (g *Game) offerTaps(all []dirac.ManaTap) {
	g.tapAt = len(g.pend.Options)
	for _, t := range all {
		if t.Sac {
			g.addTap(t, decision.Option{Kind: "activate", Label: "Sacrifice " + strings.TrimSuffix(g.cardName(canon.Ref(t.Obj)), " Token") + ": add " +
				strings.Repeat("{"+"WUBRGC"[t.Colour:t.Colour+1]+"}", t.N)})
		} else if t.Exert {
			g.addTap(t, decision.Option{Kind: "activate", Label: "Exert " + g.cardName(canon.Ref(t.Obj)) + ": add " +
				strings.Repeat("{"+"WUBRGC"[t.Colour:t.Colour+1]+"}", t.N) + hasteText})
		}
	}
	for _, t := range all {
		if t.Sac || t.Exert {
			continue
		}
		label := g.cardName(canon.Ref(t.Obj))
		if slices.ContainsFunc(all, func(u dirac.ManaTap) bool { return u.Obj == t.Obj && u.Colour != t.Colour && !u.Exert }) {
			label += " (" + manaText(t) + ")"
		}
		if t.Life > 0 {
			label += ", losing " + strconv.Itoa(t.Life) + " life,"
		}
		g.addTap(t, decision.Option{Kind: "activate", Label: "Tap " + label + " for mana"})
	}
}

func (g *Game) addTap(t dirac.ManaTap, o decision.Option) {
	d := g.pend
	o.Index, o.Obj, o.ManaSymbol = len(d.Options), g.ids.obj(canon.Ref(t.Obj)), "WUBRGC"[t.Colour:t.Colour+1]
	d.Options = append(d.Options, o)
	g.taps = append(g.taps, t)
	g.acts = append(g.acts, 0)
	g.canons = append(g.canons, canon.Pack(canon.ActNone, canon.RefNone, canon.RefNone, 0))
}

// hasteText is what the mana of an exert does.
const hasteText = " (haste for a creature)"

func manaText(t dirac.ManaTap) string { return strings.Repeat("WUBRGC"[t.Colour:t.Colour+1], t.N) }

// posePayment poses the payment window.
func (g *Game) posePayment() {
	d, h := g.pend, g.pay
	p := uint8(d.Player)
	src := dirac.Obj(h.act.Source())
	d.Kind, d.Prompt = decision.KChoose, "Pay for "+h.label
	owed := owedOf(&h.cost, g.s.Pool(p))
	w := &decision.ManaPaymentWindow{Card: g.ids.obj(canon.Ref(src)), Cost: owedOf(&h.cost, [kop.NumManaKinds]uint8{}), Owed: owed}
	for c, n := range g.s.Pool(p) {
		w.Pool[c] = uint32(n)
	}
	d.ManaPayment = w
	g.scratch()
	next := new(dirac.State)
	for _, t := range g.s.ManaTaps(p, g.ws, nil) {
		next.CopyFrom(&g.s)
		if _, ok := next.Tap(p, t); !ok || h.cost.X == 0 && total(owedOf(&h.cost, next.Pool(p))) >= total(owed) {
			continue // it pays for nothing
		}
		if !offered(next, &g.wd, h.act) {
			continue // the rest could no longer be paid
		}
		label := "Add " + manaText(t)
		if t.Sac {
			label = "Sacrifice: " + label
		} else if t.Exert {
			label = "Exert: " + label + hasteText
		} else if t.Life > 0 {
			label += ", lose " + strconv.Itoa(t.Life) + " life"
		}
		g.addTap(t, decision.Option{Kind: "mana", Label: label})
	}
	g.tapAt = 0
	add := func(kind, label string) {
		d.Options = append(d.Options, decision.Option{Index: len(d.Options), Kind: kind, Label: label})
	}
	if offered(&g.s, &g.wd, h.act) {
		label := "Pay the Rest"
		if total(owed) == 0 {
			label = "Cast"
		}
		add(decision.OptAutoFill, label)
		for _, o := range g.s.PlanTaps(p, h.cost, src, g.ws, nil) {
			w.AutoFill = append(w.AutoFill, g.ids.obj(canon.Ref(o)))
		}
	}
	if len(h.before) > 0 {
		add(decision.OptUndoTap, "Undo")
	}
	add(decision.OptCancelCast, "Cancel")
}

// offered reports whether s, at priority, offers a. It fills d.
func offered(s *dirac.State, d *dirac.Decision, a dirac.Action) bool {
	s.StepInto(d)
	return d.Kind == dirac.DkPriority && slices.Contains(d.Options[:d.N], a)
}

// owedOf is what pool leaves owing of cost. A hybrid pip that no floating mana of its colours pays counts as generic, a
// Phyrexian pip as its colour.
func owedOf(cost *kop.ManaCost, pool [kop.NumManaKinds]uint8) (out decision.PaymentCost) {
	rest := 0
	for c := range pool {
		used := min(pool[c], cost.Pips[c])
		pool[c] -= used
		rest += int(pool[c])
		out.Mana[c] = uint32(cost.Pips[c] - used)
	}
	owed := int(cost.Generic)
	for i := range cost.TbN() { // {2/W} and {B/P}: a colour, or two generic or two life, which the automatic payment decides
		if c := cost.TbCol(i); pool[c] > 0 {
			pool[c]--
			rest--
		} else if cost.Phyrexian() {
			out.Mana[c]++
		} else {
			owed += 2
		}
	}
	for _, h := range cost.Hyb {
		if h == 0 || cost.Tb != 0 {
			continue
		}
		paid := false
		for c := range pool {
			if h>>c&1 != 0 && pool[c] > 0 {
				pool[c]--
				rest--
				paid = true
				break
			}
		}
		if !paid {
			out.Generic++
		}
	}
	out.Generic += uint32(max(0, owed-rest))
	return out
}

func total(c decision.PaymentCost) (n uint32) {
	n = c.Generic
	for _, m := range c.Mana {
		n += m
	}
	return n
}

// answerByHand plays an answer that taps a source, or opens or answers a payment window. It reports false for every other answer.
func (g *Game) answerByHand(in decision.Intent) bool {
	p := uint8(g.pend.Player)
	if g.pay == nil {
		if in.Announce != nil && g.handTaps(p) {
			for i := range g.pend.PaymentActions {
				if a := &g.pend.PaymentActions[i]; a.ID == in.Announce.ActionID {
					g.scratch()
					g.pay = &handPay{act: g.paid[i], label: a.Label, cost: g.s.CastCost(g.paid[i], g.ws)}
					return true
				}
			}
			return false
		}
		if in.Payment != nil || in.Announce != nil || len(g.taps) == 0 || len(in.Choices) != 1 || in.Choices[0] < g.tapAt {
			return false
		}
		t := g.taps[in.Choices[0]-g.tapAt]
		g.s.Tap(p, t)
		return true
	}
	h := g.pay
	switch c := in.Choices[0]; g.pend.Options[c].Kind {
	case decision.OptAutoFill:
		g.cast()
	case decision.OptUndoTap:
		n := len(h.before) - 1
		g.s.CopyFrom(h.before[n])
		h.before = h.before[:n]
	case decision.OptCancelCast:
		if len(h.before) > 0 {
			g.s.CopyFrom(h.before[0])
		}
		g.pay = nil
	default:
		was := new(dirac.State)
		was.CopyFrom(&g.s)
		if t, _ := g.s.Tap(p, g.taps[c]); t.Plain {
			h.before = append(h.before, was)
		} else {
			h.before = nil
		}
		if h.cost.X == 0 && total(owedOf(&h.cost, g.s.Pool(p))) == 0 && offered(&g.s, &g.wd, h.act) {
			g.cast()
		}
	}
	return true
}

// cast ends the payment window with its cast: the floating mana pays first, and the automatic payment the rest.
func (g *Game) cast() {
	g.applyTo(&g.s, g.pay.act)
	g.pay = nil
}
