package offerfuzz

import (
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// The checks of what is offered, and what is missing, at one decision. They work
// from the position and the printed card alone.

// illegal names a choice the game's decision offers that the rules forbid.
func (g *game) illegal() (sig, detail string) {
	s, d := g.s, g.d
	for _, a := range d.Options[:d.N] {
		src := dirac.Obj(a.Source())
		switch {
		case a.Kind() == dirac.AkAttack:
			if s.Tapped(src) {
				return "a tapped creature may attack", g.name(s, a.Source())
			}
			if s.HasKeyword(src, kop.KwDefender) {
				return "a defender may attack", g.name(s, a.Source())
			}
		case a.Kind() == dirac.AkBlock:
			att := dirac.Obj(a.Target())
			who := g.name(s, a.Source()) + " blocking " + g.name(s, a.Target())
			if s.Tapped(src) {
				return "a tapped creature may block", who
			}
			if s.HasKeyword(att, kop.KwFlying) && !s.HasKeyword(src, kop.KwFlying|kop.KwReach) {
				return "a flyer may be blocked from the ground", who
			}
		case a.Kind() == dirac.AkTarget && dirac.IsObjTarget(a.Target()) && int(a.Target()) < s.NumObjs():
			t := dirac.Obj(a.Target())
			if s.ObjZone(t) != kop.ZoneBattlefield || s.Controller(t) == d.Player {
				continue
			}
			if s.HasKeyword(t, kop.KwShroud) {
				return "a permanent with shroud may be targeted", g.name(s, a.Target())
			}
			if s.HasKeyword(t, kop.KwHexproof) {
				return "an opponent's hexproof permanent may be targeted", g.name(s, a.Target())
			}
		}
	}
	return "", ""
}

// basicColour is the mana a basic land makes, by name.
var basicColour = map[string]int{"Plains": 0, "Island": 1, "Swamp": 2, "Mountain": 3, "Forest": 4, "Wastes": 5}

// stoppers change what a printed cost or a main-phase permanent spell may do.
var stoppers = []string{"Disruptor Flute", "Imprisoned in the Moon", "Drannith Magistrate", "High Noon", "Damping Sphere", "Sphere of Resistance", "Thalia", "Authority", "Vexing Bauble", "Yasharn", "Archmage's Charm", "Aven Interrupter", "Ghostly Flicker"}

// missing names a permanent spell in hand that the player's untapped basic
// lands pay for and that is not offered. Only plain costs are judged.
func (g *game) missing() (card string) {
	s, d := g.s, g.d
	p := d.Player
	if d.Kind != dirac.DkPriority || s.ActivePlayer() != p || s.StackLen() != 0 || (s.StepNow() != kop.StepMain1 && s.StepNow() != kop.StepMain2) {
		return ""
	}
	var have [6]int
	total := 0
	for i := 0; i < s.NumObjs(); i++ {
		o := dirac.Obj(i)
		n := g.tb.CardName(s.ObjCard(o))
		if z := s.ObjZone(o); n == "Orim's Chant" && (z == kop.ZoneGraveyard || z == kop.ZoneExile) {
			return "" // it may have been cast this turn
		}
		if s.ObjZone(o) != kop.ZoneBattlefield {
			continue
		}
		if s.FeatFaceDown(o) {
			continue
		}
		if slices.ContainsFunc(stoppers, func(x string) bool { return strings.HasPrefix(n, x) }) {
			return ""
		}
		if c, ok := basicColour[n]; ok && s.Controller(o) == p && !s.Tapped(o) {
			have[c]++
			total++
		}
	}
next:
	for i := 0; i < s.NumObjs(); i++ {
		o := dirac.Obj(i)
		if s.ObjZone(o) != kop.ZoneHand || s.OwnerOf(o) != p {
			continue
		}
		c := &g.tb.Cards[s.ObjCard(o)]
		if c.Types&kop.TCreature == 0 || c.Types&kop.TLand != 0 || len(c.Faces) > 0 {
			continue
		}
		cost := c.Cost
		if g.t.extra[g.tb.CardName(s.ObjCard(o))] || cost.X != 0 || cost.Snow != 0 || cost.Hyb != [5]kop.ColorMask{} {
			continue
		}
		need := int(cost.Generic)
		for k := range 6 {
			if int(cost.Pips[k]) > have[k] {
				continue next
			}
			need += int(cost.Pips[k])
		}
		if need > total || need == 0 {
			continue
		}
		if !slices.ContainsFunc(d.Options[:d.N], func(a dirac.Action) bool { return a.Source() == dirac.TCode(o) && isPlay(a.Kind()) }) {
			return g.tb.CardName(s.ObjCard(o))
		}
	}
	return ""
}

// note records a choice made in the game's own line, before it is applied.
func (g *game) note(a dirac.Action) {
	switch a.Kind() {
	case dirac.AkBlock:
		if g.blocks == nil {
			g.blocks = map[dirac.Obj]int{}
		}
		g.blocks[dirac.Obj(a.Target())]++
	case dirac.AkDone:
	default:
		clear(g.blocks)
	}
}

// broken names a position a player with priority must never see: state-based
// actions have been made and triggers stacked by then (CR 117.5). The object, if
// any, comes first, then ": ".
func (g *game) broken(s *dirac.State) string {
	// a permanent that stops its controller losing is judged by name
	g.cantLose = false
	for i := 0; i < s.NumObjs(); i++ {
		if o := dirac.Obj(i); s.ObjZone(o) == kop.ZoneBattlefield {
			switch g.tb.CardName(s.ObjCard(o)) {
			case "Herald of Eternal Dawn", "Angel's Grace", "Platinum Angel":
				g.cantLose = true
			}
		}
	}
	if s.StepNow() == kop.StepBlockers {
		for att, n := range g.blocks {
			if n == 1 && s.FeatBlocked(att) && s.HasKeyword(att, kop.KwMenace) {
				return g.name(s, dirac.TCode(att)) + ": one creature blocks an attacker with menace (CR 702.111b)"
			}
		}
	}
	if s.NumPending() > 0 {
		return "triggers wait at priority (CR 117.5)"
	}
	for p := range uint8(2) {
		if s.LifeOf(p) <= 0 && !g.cantLose {
			return "a player plays on at no life (CR 704.5a)"
		}
	}
	type legend struct {
		name string
		ctrl uint8
	}
	// two of a name dealt straight onto the battlefield were never checked
	dealt := map[legend]int{}
	for p, st := range g.b.Seats {
		for _, i := range st.Battlefield {
			dealt[legend{g.b.Decks[p][i], uint8(p)}]++
		}
	}
	seen := map[legend]bool{}
	// Witness Protection renames what it enchants
	renames := false
	for i := 0; i < s.NumObjs(); i++ {
		if o := dirac.Obj(i); s.ObjZone(o) == kop.ZoneBattlefield && g.tb.CardName(s.ObjCard(o)) == "Witness Protection" {
			renames = true
		}
	}
	cards := len(g.b.Decks[0]) + len(g.b.Decks[1])
	for i := 0; i < s.NumObjs(); i++ {
		o := dirac.Obj(i)
		z := s.ObjZone(o)
		name := g.tb.CardName(s.ObjCard(o))
		at := g.name(s, dirac.TCode(i)) + ": "
		if i < cards && z == kop.ZoneNone {
			return at + "a card is in no zone"
		}
		if s.ObjToken(o) && z != kop.ZoneNone && z != kop.ZoneBattlefield && z != kop.ZoneStack {
			return at + "a token is outside the battlefield (CR 704.5d)"
		}
		if z != kop.ZoneBattlefield {
			continue
		}
		c := &g.tb.Cards[s.ObjCard(o)]
		if s.IsCreature(o) {
			_, t := s.PowerToughness(o)
			switch {
			case t <= 0:
				return at + "a creature with no toughness stays (CR 704.5f)"
			case s.Damage(o) >= t && !s.HasKeyword(o, kop.KwIndestructible):
				return at + "a creature with lethal damage stays (CR 704.5g)"
			}
		}
		if s.Counters(o, kop.CtrP1P1) > 0 && s.Counters(o, kop.CtrM1M1) > 0 {
			return at + "both +1/+1 and -1/-1 counters (CR 704.5q)"
		}
		// printed legends only: a copy may or may not be one
		if c.Types&kop.TLegendary != 0 && !s.ObjToken(o) && len(c.Faces) == 0 && !s.FeatFaceDown(o) {
			k := legend{name, s.Controller(o)}
			if seen[k] && dealt[k] < 2 && !renames {
				return at + "two legends of one player (CR 704.5j)"
			}
			seen[k] = true
		}
	}
	return ""
}
