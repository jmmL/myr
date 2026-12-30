package oracle

import (
	"fmt"
	"io"
	"sort"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/testkit/cardcov"
)

// Offer counters (exp 281). At every decision both engines agree on (the
// lockstep's Check point, so the options are both sides' options), each
// canonical option is mapped to the card and offer key it exercises
// (cardcov's offer keys: a cast and its mode, a land play, an activated
// ability by zone, a Charm mode, an optional trigger's yes/no, an {X} of 0 or
// more) and counted as offered; the option the game then applies is counted as
// chosen. The card's Forge script gives the owed keys (cardcov.OfferInventory),
// so a key owed and never offered over a whole evidence batch is a suspect for
// both engines at once, which the lockstep's option comparison cannot see.
// Reporting only: nothing here can fail a game, and a game's offers are kept
// only when the game is clean (MergeClean).

// offerCounter is one game's offer counts.
type offerCounter struct {
	idx     map[*cards.SA][]cardcov.OfferRef
	optTrig map[string][]string // card -> its optional-trigger keys
	owesX   map[string]bool     // card -> its front face's mana cost has X
	offered map[string]map[string]int
	chosen  map[string]map[string]int
}

func newOfferCounter(m *Matchup) *offerCounter {
	oc := &offerCounter{idx: cardcov.OfferIndex(m.Decks[:]), optTrig: map[string][]string{}, owesX: map[string]bool{},
		offered: map[string]map[string]int{}, chosen: map[string]map[string]int{}}
	for s := range m.Decks {
		for _, c := range m.Decks[s] {
			if n := coverageName(c); n != "" {
				if _, ok := oc.optTrig[n]; !ok {
					oc.optTrig[n] = cardcov.OptionalTriggerKeys(c)
					for _, k := range cardcov.OfferKeys(c) {
						if k == "f0/s/x0" {
							oc.owesX[n] = true
						}
					}
				}
			}
		}
	}
	return oc
}

func bump(m map[string]map[string]int, card, key string) {
	if card == "" || key == "" {
		return
	}
	if m[card] == nil {
		m[card] = map[string]int{}
	}
	m[card][key]++
}

// offerKey maps option i of fr.cur to (card, key), "" when the option
// exercises no owed slot (a pass, a target, an attack, Done ...).
func (oc *offerCounter) offerKey(g *GorgeSide, fr *frame, i int) (string, string) {
	if fr == nil || i < 0 || i >= len(fr.curAt) {
		return "", ""
	}
	at := fr.curAt[i]
	if at < 0 {
		return "", ""
	}
	e := g.E
	d := fr.d
	if d.Kind == decision.KPriority {
		if at >= len(fr.prio) {
			return "", ""
		}
		kind, obj, mode, ab, own := prioPlay(d, fr.prio[at])
		n := ownCardName(e, obj)
		if n == "" {
			return "", ""
		}
		switch kind {
		case "play_land":
			return n, cardcov.LandOfferKey(mode)
		case "cast":
			return n, cardcov.CastOfferKey(mode)
		case "ability":
			if !own {
				return "", ""
			}
			o := e.G.Obj(obj)
			if o == nil || o.Face() == nil || ab < 0 || ab >= len(o.Face().Abilities) {
				return "", ""
			}
			return oc.slotKey(n, o.Face().Abilities[ab])
		}
		return "", ""
	}
	o := optByIndex(d, at)
	switch d.Kind {
	case decision.KModes:
		if d.ResumeSA == nil || at >= len(d.ResumeModes) {
			return "", ""
		}
		name := d.ResumeModes[at]
		for _, r := range oc.idx[d.ResumeSA] {
			for j, m := range r.Modes {
				if m == name && oc.owns(e, d.Source, r.Card) {
					return r.Card, fmt.Sprintf("%s/m%d", r.Key, j)
				}
			}
		}
	case decision.KTriggerOptional:
		if d.ResumeSA != nil {
			for _, r := range oc.idx[d.ResumeSA] {
				if r.Opt && oc.owns(e, d.Source, r.Card) {
					return r.Card, r.Key + "/opt"
				}
			}
			return "", ""
		}
		// asked at placement: no ability pointer rides the ask, so a card with
		// exactly one optional trigger is credited
		n := realCardName(e, d.Source)
		if ks := oc.optTrig[n]; len(ks) == 1 {
			return n, ks[0]
		}
	case decision.KChoose:
		if strings.HasPrefix(o.Kind, "trigger_cost_") {
			// an optional trigger whose "you may pay" folds the yes/no into
			// the pay/decline ask (rules optionalFoldsIntoCost): Decree of
			// Justice's cycling trigger. No pointer rides the ask either.
			n := realCardName(e, o.Obj)
			if ks := oc.optTrig[n]; len(ks) == 1 {
				return n, ks[0]
			}
			return "", ""
		}
		if o.Kind != "x" {
			return "", ""
		}
		src := o.Obj
		if src == 0 {
			src = d.Source
		}
		n := ownCardName(e, src)
		if n == "" {
			return "", ""
		}
		// an {X} in an ability's cost asks the same way: only a card whose
		// mana cost has X owes these keys
		if !oc.owesX[n] {
			return "", ""
		}
		if o.Amount == 0 {
			return n, "f0/s/x0"
		}
		return n, "f0/s/x+"
	}
	return "", ""
}

// owns reports whether the ask's source is (or comes from) card n; a source
// the engine did not name (0), or one that is no real card, is accepted.
func (oc *offerCounter) owns(e *rules.Engine, src state.ObjID, n string) bool {
	if src == 0 {
		return true
	}
	c := realCardName(e, src)
	return c == "" || c == n
}

// slotKey is the inventory key of ability sa on card n.
func (oc *offerCounter) slotKey(n string, sa *cards.SA) (string, string) {
	for _, r := range oc.idx[sa] {
		if r.Card == n {
			return n, r.Key
		}
	}
	return "", ""
}

// prioPlay reads a priority entry's play: its gorge option kind, object,
// Mode, ability index and whether the ability may be the object's own
// printed one (not granted or gained; a keyword-expanded ability such as
// cycling is the card's own). The ability pointer is then checked against the
// card's inventory, so an index that names no own ability credits nothing.
func prioPlay(d *decision.Decision, pe prioEntry) (kind string, obj state.ObjID, mode string, ab int, own bool) {
	switch pe.kind {
	case prOption:
		o := optByIndex(d, pe.opt)
		own = o.SVar == "" && o.GrantSource == 0 && o.GainedSource == 0
		return priorityOptionKind(o), o.Obj, o.Mode, o.Ability, own
	case prPlan:
		if pe.offered {
			o := optByIndex(d, pe.opt)
			own = o.SVar == "" && o.GrantSource == 0 && o.GainedSource == 0
			return priorityOptionKind(o), o.Obj, o.Mode, o.Ability, own
		}
		// a planned cast: its mode, or its origin when that names a
		// cast route (a flashback from the graveyard)
		m := pe.pay.Cast.Mode
		if m == "" && pe.pay.Cast.Origin == decision.OriginFlashback {
			m = "flashback"
		}
		return "cast", pe.pay.Cast.Object, m, 0, true
	default: // prLower, prScript
		return pe.play.Kind, pe.play.Obj, pe.play.Mode, pe.play.Ability, true
	}
}

// observeOffers counts every option of g's current decision as offered.
func (oc *offerCounter) observeOffers(g *GorgeSide) {
	fr := g.fr
	if fr == nil {
		return
	}
	seen := map[string]bool{}
	for i := range fr.cur.Options {
		n, k := oc.offerKey(g, fr, i)
		// one offer per (card, key) per decision: two copies of a card in
		// hand are one chance to cast it
		if n != "" && !seen[n+"\x00"+k] {
			seen[n+"\x00"+k] = true
			bump(oc.offered, n, k)
		}
	}
}

// observeChoice counts the applied option a of g's current decision as chosen.
func (oc *offerCounter) observeChoice(g *GorgeSide, a Canon) {
	fr := g.fr
	if fr == nil {
		return
	}
	for i := range fr.cur.Options {
		if fr.cur.Options[i] == a {
			n, k := oc.offerKey(g, fr, i)
			bump(oc.chosen, n, k)
			return
		}
	}
}

// fold adds the game's counts to c's cards (only deck cards have rows).
func (oc *offerCounter) fold(c *Coverage, m *Matchup) {
	for s := range m.Decks {
		for _, cd := range m.Decks[s] {
			n := coverageName(cd)
			cc := c.Cards[n]
			if cc == nil || cc.OfferKeys != nil {
				continue
			}
			cc.OfferKeys = cardcov.OfferKeys(cd)
			if cc.OfferKeys == nil {
				cc.OfferKeys = []string{}
			}
		}
	}
	for n, ks := range oc.offered {
		if cc := c.Cards[n]; cc != nil {
			if cc.Offered == nil {
				cc.Offered = map[string]int{}
			}
			for k, v := range ks {
				cc.Offered[k] += v
			}
		}
	}
	for n, ks := range oc.chosen {
		if cc := c.Cards[n]; cc != nil {
			if cc.Chosen == nil {
				cc.Chosen = map[string]int{}
			}
			for k, v := range ks {
				cc.Chosen[k] += v
			}
		}
	}
}

// WriteOfferTSV writes one row per (card, offer key), sorted by card then key:
// card, key, offered, chosen, owed (1 for a key the card's script owes). A key
// is a row when the card owes it or a game offered it.
func (c *Coverage) WriteOfferTSV(w io.Writer) error {
	if _, err := fmt.Fprintln(w, "card\tkey\toffered\tchosen\towed"); err != nil {
		return err
	}
	for _, n := range c.names() {
		cc := c.Cards[n]
		owed := map[string]bool{}
		keys := append([]string(nil), cc.OfferKeys...)
		for _, k := range cc.OfferKeys {
			owed[k] = true
		}
		for k := range cc.Offered {
			if !owed[k] {
				keys = append(keys, k)
			}
		}
		sort.Strings(keys)
		for _, k := range keys {
			o := 0
			if owed[k] {
				o = 1
			}
			if _, err := fmt.Fprintf(w, "%s\t%s\t%d\t%d\t%d\n", n, k, cc.Offered[k], cc.Chosen[k], o); err != nil {
				return err
			}
		}
	}
	return nil
}

// NeverOffered lists "card\tkey" for every owed key of a played card (cast or
// played as a land at least once) that no game offered, sorted.
func (c *Coverage) NeverOffered() []string {
	var out []string
	for _, n := range c.names() {
		cc := c.Cards[n]
		if cc.Cast+cc.Land == 0 {
			continue
		}
		for _, k := range cc.OfferKeys {
			if cc.Offered[k] == 0 {
				out = append(out, n+"\t"+k)
			}
		}
	}
	return out
}
