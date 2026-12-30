package adapter

import (
	"fmt"
	"regexp"
	"slices"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/rules/cost"
	"github.com/adams-shaun/gorge/engine/state"
)

// pose builds the native decision for the kernel's current step: its options, in
// the order gorge enumerates them, folded to one whole answer.
func (g *Game) pose() {
	g.pend = &decision.Decision{Seq: uint64(len(g.log.Events)), Player: state.PlayerID(g.d.Player), Min: 1, Max: 1}
	g.acts, g.canons, g.paid = g.acts[:0], g.canons[:0], g.paid[:0]
	g.multi, g.taps = false, g.taps[:0]
	if g.pay != nil {
		g.posePayment()
		return
	}
	if g.d.Kind == dirac.DkPriority {
		g.posePriority()
		return
	}
	g.poseAsk()
}

// entry is one priority play before it is sorted into gorge's order.
type entry struct {
	act dirac.Action
	c   canon.Canon
	key uint64
	opt decision.Option
	// plan: gorge would pay this cast through its planner rather than the pool.
	plan bool
}

func (g *Game) posePriority() {
	g.targets = targetSlot{} // a later ability from one source asks from its first target again
	p := g.d.Player
	d := g.pend
	d.Kind = decision.KPriority
	var es []entry
	var pass dirac.Action
	hasPass := false
	for i := 0; i < int(g.d.N); i++ {
		x := g.d.Options[i]
		if x.Kind() == dirac.AkPass {
			pass, hasPass = x, true
			continue
		}
		es = append(es, g.priorityEntry(p, x))
	}
	for i := 1; i < len(es); i++ {
		for j := i; j > 0 && es[j].key < es[j-1].key; j-- {
			es[j], es[j-1] = es[j-1], es[j]
		}
	}
	for i := range es {
		e := &es[i]
		if e.plan && g.addPaid(e) {
			continue
		}
		e.opt.Index = len(d.Options)
		d.Options = append(d.Options, e.opt)
		g.acts = append(g.acts, e.act)
		g.canons = append(g.canons, e.c)
	}
	if hasPass {
		d.Options = append(d.Options, decision.Option{Index: len(d.Options), Kind: "pass", Label: "Pass"})
		g.acts = append(g.acts, pass)
		g.canons = append(g.canons, g.tr.Action(pass))
	}
	d.Options = append(d.Options, decision.Option{Index: len(d.Options), Kind: "concede", Label: "Concede"})
	g.acts = append(g.acts, 0)
	g.canons = append(g.canons, canon.Pack(canon.ActNone, canon.RefNone, canon.RefNone, 0))
	g.addTaps()
	d.PaymentActionsBuilt = true
	d.PotentialCastsKnown = true
}

// priorityEntry reads one kernel play as a native option.
func (g *Game) priorityEntry(p uint8, x dirac.Action) entry {
	c := g.tr.Action(x)
	src, mode := x.Source(), x.Mode()
	po := &g.kp.Objs[src]
	zidx := uint64(po.ZoneIdx)
	e := entry{act: x, c: c, opt: decision.Option{Obj: g.ids.obj(canon.Ref(src))}}
	e.opt.Label = g.cardName(canon.Ref(src))
	switch c.Kind() {
	case canon.ActPlayLand:
		e.opt.Kind = "play_land"
		if c.Mode() == 1 {
			// a modal DFC's land back face is named as gorge names it ("Play
			// Boggart Bog"): under the front's name it read as the creature
			// (arena, 21 Dec 2026)
			e.opt.Mode = "modal_land"
			if fs := g.tbl.Cards[po.Card].Faces; len(fs) > 1 {
				e.opt.Label = "Play " + g.face(fs[1]).Name
			}
		}
		e.opt.LandWontStay = g.landWontStay(p, g.face(po.Card))
		e.key = zidx << 8
	case canon.ActActivate:
		e.opt.Kind, e.opt.Ability = "ability", int(c.Mode())
		if x.Mode()&0xC0 == 0xC0 { // a gained ability (GainsAbilitiesOf$): the foreign permanent's face index (rules' Option.GainedSource/GainedIdx)
			e.opt.Ability = 0
			e.opt.GainedSource, e.opt.GainedIdx = g.ids.obj(canon.Ref(x.Target())), int(c.Mode())
			if sa := g.faceSA(g.kp.Objs[x.Target()].Card, c.Mode()); sa != nil {
				e.opt.Cost = offerCost(sa)
				e.opt.Label = abilityLabel(e.opt.Label, sa)
			}
		} else if x.Mode()&0x80 != 0 { // a granted ability has no index of its own (rules' Option.SVar)
			e.opt.Ability = 0
			if name, sa := g.grantedSA(g.kp.Objs[x.Target()].Card, x.Mode()&^0x80); sa != nil {
				e.opt.SVar, e.opt.GrantSource = name, g.ids.obj(canon.Ref(x.Target()))
				e.opt.Cost = offerCost(sa)
				e.opt.Label = abilityLabel(e.opt.Label, sa)
			}
		} else if sa := g.faceSA(po.Card, c.Mode()); sa != nil {
			e.opt.Cost = offerCost(sa)
			e.opt.Label = abilityLabel(e.opt.Label, sa)
			e.opt.Loyalty = loyaltyOf(sa, e.opt.Cost)
		}
		e.key = 3<<40 | abilityZoneKey(po)<<36 | abilitySeat(po)<<32 | zidx<<8 | uint64(mode)
	case canon.ActSpecial:
		e.opt.Kind = canon.SpecialKinds[c.Mode()&15]
		e.opt.Mode = specialMode(e.opt.Kind, c.Mode()>>4)
		e.key = 4<<40 | zidx<<8 | uint64(mode)
	default:
		e.opt.Kind, e.opt.Mode = "cast", g.castModeOf(x, c)
		if e.opt.Mode == emergeGrantMode {
			e.opt.Label += " (emerged, granted)"
		} else if e.opt.Mode != "" {
			e.opt.Label += " (" + e.opt.Mode + ")" // a kicked / flashback / ... cast is told apart from the plain one by its label (gorge: "Cast X (kicked)")
		}
		e.opt.AltCostIndex = canon.CastAlt(c)
		if i := castPerm(x); i >= 0 {
			e.opt.AltCostIndex = 0 // the nibble names the permission, not an alternative (canon.MayTypedAlt)
			if text := g.board.chosenPermText(e.opt.Obj, i); text != "" {
				e.opt.Label = g.cardName(canon.Ref(src)) + " (" + text + ")"
			}
		}
		if base, _, ok := g.s.FeatKickRoute(x); ok {
			// a kicked cast over a permission, flashback and the like: the
			// option names the base cast as gorge's does (rules kicked_route.go)
			bc := g.tr.Action(base)
			mode, index := g.castModeOf(base, bc), canon.CastAlt(bc)
			if base.Kind() == dirac.AkMayFlash {
				mode, index = "emerged", 0 // kw_emerge.go
			}
			e.opt.AltCostIndex, e.opt.KickRoute = 0, decision.KickRouteOf(&decision.Option{Mode: mode, AltCostIndex: index})
			switch mode {
			case "mayplay":
			case "":
				e.opt.Label += altCostSuffix(index)
			default:
				e.opt.Label += " (" + mode + ")"
			}
		}
		if dirac.FeatEmergeFace(x) {
			e.opt.KickRoute = "emerged"
			e.opt.Label += " (emerged)"
		}
		if e.opt.Mode == "" && e.opt.AltCostIndex > 0 {
			// a cast through an alternative cost (Flare of Malice's sacrifice)
			// is told apart from the plain cast as gorge's altCostLabel does;
			// it carried the bare card name (arena, 21 Dec 2026)
			e.opt.Label += altCostSuffix(e.opt.AltCostIndex)
		}
		e.key, e.plan = g.castKey(p, x, po, zidx)
	}
	return e
}

// emergeGrantMode is gorge's mode of a granted emerge beside a printed one: with a
// Herigast, Erupting Nullkite in play, one in hand has both (CR 601.2b, 702.119a),
// each an offer of its own (rules/emerge.go).
const emergeGrantMode = "emerged_grant_2"

// castModeOf recovers the true cast-mode label when canon's 4-bit cast-mode
// nibble collapses an overflow mode into CastModeOther (15, whose table slot
// is "offspring"). Keeping the disambiguation in the adapter leaves canon's
// compact wire code and card tables untouched.
func (g *Game) castModeOf(x dirac.Action, c canon.Canon) string {
	if c.Kind() != canon.ActCast || c.Mode()&0xf != canon.CastModeOther {
		return canon.CastModeOf(c)
	}
	src := dirac.Obj(x.Source())
	tgt := canon.Ref(x.Target())
	mode := x.Mode()
	switch x.Kind() {
	case dirac.AkPlot:
		if mode == dirac.FeatPlotSuspend {
			return "suspend"
		}
	case dirac.AkCastCasualty:
		if g.s.FeatTeamworkCard(src) {
			return "teamworked"
		}
		if g.s.FeatBargainCard(src) {
			return "bargained"
		}
	case dirac.AkWebSling:
		return "web-slinging"
	case dirac.AkMayFlash:
		// the action also carries the emerge and the offering casts (kw_emerge.go, kw_offering.go)
		cd := &g.tbl.Cards[g.kp.Objs[src].Card]
		switch {
		case dirac.FeatEmergeGranted(x) && cd.HasEmerge:
			return emergeGrantMode
		case dirac.FeatEmergeGranted(x) || cd.HasEmerge:
			return "emerged"
		case cd.HasOffering:
			return "offering"
		}
		return "mayflash"
	case dirac.AkCastConspire:
		return "conspired"
	case dirac.AkMutate:
		return "mutated"
	case dirac.AkCast:
		zone := g.s.ObjZone(src)
		switch {
		case mode == 0 && tgt == dirac.FeatCastForetellTgt && zone == kop.ZoneExile:
			return "foretell_cast"
		case mode == 0 && tgt == dirac.FeatCastCleaveTgt && zone == kop.ZoneHand:
			return "cleaved"
		case mode == 0 && tgt == 5 && zone == kop.ZoneHand:
			return "overloaded"
		case mode&1 != 0 && g.s.FeatOptCostCard(src):
			return "optionalcost"
		case mode&1 != 0 && g.s.FeatOffspringCast(src):
			return "offspring"
		case mode&1 != 0 && g.s.FeatBuybackCast(src):
			return "buyback"
		case mode == dirac.FeatCastMayPlay && tgt == 5:
			return "overloaded"
		case mode&1 != 0 && g.s.FeatEntwineCast(src):
			return "entwined"
		case mode&1 != 0 && g.s.FeatReplicateCast(src):
			return "replicated"
		case mode&2 != 0 && tgt == canon.Ref(dirac.FeatEscapeTgt):
			return "escape"
		case mode&2 != 0 && g.s.FeatMayhemCard(src):
			return "mayhem"
		case mode&2 != 0 && g.s.FeatHarmonizeCast(src):
			return "harmonize"
		case mode&2 != 0 && tgt == canon.Ref(dirac.FeatCastEscapeTgt):
			return "escape"
		case mode&2 != 0 && tgt == canon.Ref(dirac.FeatRetraceTgt) && g.s.FeatRetraceCard(src):
			if g.s.FeatJumpStartCard(src) {
				return "jumpstart"
			}
			return "retrace"
		case mode&2 != 0 && tgt != 0:
			return "beam_me_up"
		}
	}
	return canon.CastModeOf(c)
}

// castKey is a cast's place in gorge's enumeration, and whether it goes through the
// payment extension: every cast the floating pool cannot pay and that has a cost.
func (g *Game) castKey(p uint8, x dirac.Action, po *dirac.ProjObj, zidx uint64) (uint64, bool) {
	src, mode := x.Source(), x.Mode()
	o := dirac.Obj(src)
	fromHand := po.Zone == kop.ZoneHand
	pool := g.s.FeatPoolPays(p, o, mode)
	if _, _, ok := g.s.FeatKickRoute(x); ok {
		pool = g.s.FeatKickRoutePoolPays(p, x, nil)
	}
	if x.Kind() == dirac.AkMayFlash {
		mode &= 1 // its other bits are the emerge cast's kicker, not cast-mode bits (kw_emerge.go)
	}
	if pool || g.free(po, mode) {
		if mode&2 != 0 {
			return 1<<40 | zidx<<8, false
		}
		sub := uint64(0)
		if !fromHand {
			sub = 2
		}
		return sub<<32 | zidx<<8 | 1 + uint64(mode&1), false
	}
	sub := uint64(0)
	if mode&2 != 0 {
		sub = 3
	} else if !fromHand {
		sub = 2
	}
	return 7<<40 | sub<<32 | zidx<<8 | uint64(mode), true
}

// free reports a cast whose mana cost is nothing: there is nothing to plan.
func (g *Game) free(po *dirac.ProjObj, mode uint8) bool {
	if int(po.Card) >= len(g.tbl.Cards) || mode&1 != 0 {
		return false
	}
	cd := &g.tbl.Cards[po.Card]
	return cd.Cost.MV() == 0 && cd.Cost.X == 0 && cd.Types&kop.TLand == 0 && mode&2 == 0
}

// addPaid offers a cast as a payment action with one plan. A second cast of the
// same object and origin, such as its kicked cast, has no identity of its own there,
// and stays an ordinary option; it reports false.
func (g *Game) addPaid(e *entry) bool {
	d := g.pend
	cast := decision.PlannedCast{Object: e.opt.Obj, Origin: castOrigin(g.kp.Objs[e.act.Source()].Zone, e.opt.Mode)}
	for i := range d.PaymentActions {
		if d.PaymentActions[i].Cast == cast {
			return false
		}
	}
	plan := decision.PaymentPlan{Version: decision.PaymentPlanV1, Activations: g.tapsOf(e.act)}
	id, err := decision.PaymentPlanID(d.Seq, d.Player, cast, plan)
	if err != nil {
		return false
	}
	plan.ID = id
	aid, err := decision.PaymentActionID(decision.PaymentPlanV1, d.Seq, d.Player, cast)
	if err != nil {
		return false
	}
	d.PaymentActions = append(d.PaymentActions, decision.PaymentAction{ID: aid, Cast: cast, Label: e.opt.Label, Plans: []decision.PaymentPlan{plan}})
	g.paid = append(g.paid, e.act)
	return true
}

func castOrigin(z kop.Zone, mode string) string {
	switch {
	case mode == "flashback":
		return decision.OriginFlashback
	case z == kop.ZoneExile:
		return "exile"
	case z == kop.ZoneGraveyard:
		return "graveyard"
	}
	return "hand"
}

// EnsureTaps names what each offered payment would tap if it were paid now. The kernel pays a step after it takes the cast, once the
// targets and modes are chosen; what they change of the cost isn't known here.
func (g *Game) EnsureTaps() {
	if g.pend == nil {
		return
	}
	for i := range g.pend.PaymentActions {
		a := &g.pend.PaymentActions[i]
		if a.Taps != nil {
			continue
		}
		g.scratch()
		cost := g.s.CastCost(g.paid[i], g.ws)
		for _, o := range g.s.PlanTaps(uint8(g.pend.Player), cost, dirac.Obj(g.paid[i].Source()), g.ws, nil) {
			a.Taps = append(a.Taps, g.ids.obj(canon.Ref(o)))
		}
	}
}

// tapsOf is what the kernel taps as it applies a cast, as a plan's activations. A
// cast with targets or modes still to choose has tapped nothing yet. The
// planned other-sacrifice steps (mana_othersac.go) join the list from the
// (source, victim) pairing the plan execution recorded: their activation names
// its victim in Sacrifices and discloses the consequence, so the victims
// trailer of the canonical plan identity (decision.appendPaymentPlanCanonical)
// matches gorge's.
func (g *Game) tapsOf(a dirac.Action) []decision.PaymentActivation {
	g.scratch()
	g.ws.Apply(a) // Apply resets the planned-sacrifice witness first
	g.ws.Project(&g.wkp)
	srcs, vics := g.ws.PlanSacWitness()
	out := []decision.PaymentActivation{}
	for o := 0; o < int(g.kp.NObj) && len(out) < decision.MaxPaymentActivations; o++ {
		tapped := g.wkp.Objs[o].Flags&^g.kp.Objs[o].Flags&dirac.ProjTapped != 0
		pair := -1
		for i := range srcs {
			if int(srcs[i]) == o {
				pair = i
				break
			}
		}
		if !tapped && pair < 0 {
			continue // nothing this object paid with
		}
		pa := decision.PaymentActivation{Source: g.ids.obj(canon.Ref(o))}
		if pair >= 0 {
			pa.Sacrifices = []state.ObjID{g.ids.obj(canon.Ref(int(vics[pair])))}
			pa.Consequence = &decision.PaymentConsequence{SacrificeOthers: true}
		}
		out = append(out, pa)
	}
	return out
}

func abilityZoneKey(po *dirac.ProjObj) uint64 {
	switch po.Zone {
	case kop.ZoneBattlefield:
		return 0
	case kop.ZoneGraveyard:
		return 2
	case kop.ZoneExile:
		return 3
	case kop.ZoneHand:
		return 4
	}
	return 5
}

func abilitySeat(po *dirac.ProjObj) uint64 {
	if po.Zone == kop.ZoneBattlefield {
		return uint64(po.Ctrl)
	}
	return uint64(po.Owner)
}

// abilityLabel words an activated ability's option as gorge does ("<name>: <its
// SpellDescription>", engine/rules legal_walk_battlefield.go, observed_abilities.go).
// The bare card name told nothing apart: Perilous Landscape's cycling from hand read
// "Perilous Landscape" beside its land play, and a lone ability showed only an icon
// (arena, 21 Dec 2026).
func abilityLabel(name string, sa *cards.SA) string {
	if desc := strings.TrimSpace(sa.ParamStr(cards.PKSpellDescription)); desc != "" {
		return name + ": " + named(desc, name)
	}
	return name
}

// specialMode spells a special action's sub-mode as gorge's Option.Mode.
func specialMode(kind string, sub uint8) string {
	switch kind {
	case "unlock":
		if sub > 0 {
			return strconv.Itoa(int(sub) - 1)
		}
	case "turn_face_up":
		return [...]string{"", "manifest", "cloak", "morph", "megamorph", "disguise", "", ""}[sub&7]
	}
	return ""
}

// poseAsk builds every decision but priority from the canonical form of each kernel
// option, read back as the gorge option it stands for.
func (g *Game) poseAsk() {
	d := g.pend
	dk := g.tr.DKind()
	type opt struct {
		o   decision.Option
		act dirac.Action
		c   canon.Canon
		key uint32
	}
	var os []opt
	hasDone, unlessPay := false, false
	for i := 0; i < int(g.d.N); i++ {
		x := g.d.Options[i]
		c := g.tr.Action(x)
		if c.Kind() == canon.ActDone {
			hasDone = true
			continue
		}
		o, key, unless := g.askOption(x, c, uint32(i))
		unlessPay = unlessPay || unless
		os = append(os, opt{o: o, act: x, c: c, key: key})
	}
	for i := 1; i < len(os); i++ {
		for j := i; j > 0 && os[j].key < os[j-1].key; j-- {
			os[j], os[j-1] = os[j-1], os[j]
		}
	}
	for i := range os {
		os[i].o.Index = i
		d.Options = append(d.Options, os[i].o)
		g.acts = append(g.acts, os[i].act)
		g.canons = append(g.canons, os[i].c)
	}
	n := len(d.Options)
	switch dk {
	case canon.DAttackers:
		d.Kind, d.Min, d.Max, d.Prompt = decision.KAttackers, 0, n, "declare attackers"
	case canon.DBlockers:
		d.Kind, d.Min, d.Max, d.Prompt = decision.KBlockers, 0, n, "declare blockers"
	case canon.DTarget:
		d.Kind, d.Prompt = decision.KTarget, "Choose a target"
		g.fillTargetEffect(d)
	case canon.DModes:
		d.Kind, d.Prompt = decision.KModes, "Choose"
		g.labelModes(d)
		if unlessPay {
			prompt, _, _ := g.unlessWords()
			d.ResumeKind, d.ResumeSA, d.Prompt = "unless_pay", unlessSA, prompt
		}
		if n > 0 && d.Options[0].Kind == "discard" {
			d.Prompt = "Choose a card to discard"
		}
	case canon.DTriggerOrder:
		d.Kind, d.Min, d.Max, d.Prompt = decision.KTriggerOrder, n, n, "Order your triggers"
	case canon.DTriggerOptional:
		d.Kind, d.Prompt = decision.KTriggerOptional, "Use this trigger?"
		if desc := g.resolvingTriggerText(); desc != "" {
			d.Prompt = desc
		}
	case canon.DArrange:
		d.Kind, d.Prompt = decision.KArrange, "Arrange"
		d.Min, d.Max = 0, n
		kind := g.arrangeKind()
		if kind == "dig_bottom" || kind == "library_placement" || kind == "top" {
			d.Min = n
		} else {
			d.Restable = true // a scry or surveil's other pile has an order of its own
		}
		for i := range d.Options {
			d.Options[i].Kind = kind
		}
	case canon.DReplacement:
		d.Kind, d.Prompt = decision.KReplacement, "Choose a replacement to apply"
	case canon.DCommanderZone:
		d.Kind, d.Prompt = decision.KCommanderZone, "Put this commander into the command zone?"
	case canon.DMulligan:
		d.Kind, d.Prompt = decision.KMulligan, "Mulligan?"
	default:
		d.Kind, d.Prompt = decision.KChoose, g.barePrompt(d)
		if n > 0 {
			switch d.Options[0].Kind {
			case "discard":
				d.Prompt = "Discard a card"
			case "sacrifice":
				d.Prompt = "Choose 1 permanent(s) to sacrifice"
				if g.d.Sub == dirac.ChCostSacrifice {
					d.Prompt = "Sacrifice a permanent to pay the cost"
				}
			}
		}
	}
	if g.d.Sub == dirac.ChDivide && n > 0 {
		if q, ok := g.s.FeatDivisionShare(); ok { // no whole splits to describe
			d.Prompt = "Divide combat damage: " + strconv.Itoa(q.Left) + " left, how much to " + g.shareName(q) + "?"
		} else {
			d.DamageDivision = g.damageDivision()
		}
	}
	switch {
	case d.Kind == decision.KChoose && g.d.Sub == dirac.ChCastDivide:
		d.Min = g.s.FeatCastDivideLeft()
		d.Max, d.Repeatable = d.Min, true
	case d.Kind == decision.KChoose && g.d.Sub == dirac.ChGenDivide:
		d.Min = g.s.PicksLeft()
		d.Max, d.Repeatable = d.Min, true
	case d.Kind == decision.KChoose && g.d.Sub == dirac.ChGenPip:
		// each symbol is its own ask
	case d.Kind == decision.KChoose, d.Kind == decision.KModes, d.Kind == decision.KTarget:
		d.Min, d.Max = g.span()
	}
	if lo, hi, ok := g.s.FeatTargetBounds(); ok && d.Kind == decision.KTarget {
		d.Min, d.Max = lo, hi
	}
	if hasDone {
		d.Min = 0
	}
	if d.Min > n && !d.Repeatable {
		d.Min = n
	}
	if d.Kind != decision.KTarget && g.d.Sub != dirac.ChWardPay {
		d.Source = g.askSource(d)
	}
	if d.Kind == decision.KChoose && n > 0 && d.Options[0].Kind == "dig" {
		d.ResumeSA = g.resolvingSA("Dig")
	}
	g.multi = d.Min != 1 || d.Max != 1
	if !g.multi && (unlessPay || n > 0 && d.Options[0].Kind == "trigger_cost_pay") {
		g.addCostTaps()
	}
}

// askSource is the object a decision other than a target's belongs to.
func (g *Game) askSource(d *decision.Decision) state.ObjID {
	if d.Kind == decision.KCommanderZone && len(d.Options) > 0 {
		return d.Options[0].Obj // the commander its owner is asked about (CR 903.9a)
	}
	// a division's and the as-unblocked election's options name their
	// subject (the attacker), which the features name nothing of at a
	// combat damage step (the kernel election poses them, combat_asgngrant.go)
	if (g.d.Sub == dirac.ChDivide || g.d.Sub == dirac.ChAsUnblocked) && len(d.Options) > 0 {
		return d.Options[0].Obj
	}
	src := g.s.FeatEnterSource()
	if src == dirac.NoObj {
		src = g.s.FeatSource()
	}
	if src == dirac.NoObj {
		return 0
	}
	return g.ids.obj(canon.Ref(src))
}

// arrangeKind names where a scry or surveil's unchosen cards go, which every option
// of the ask shares.
func (g *Game) arrangeKind() string {
	switch {
	case g.s.FeatArrangeGraveyard():
		return "graveyard"
	case g.s.FeatArrangeDig():
		return "dig_bottom"
	case g.s.FeatArrangeDigTop():
		return "top" // gorge digTopOrderAsk: a dig's rest back on top
	case g.s.FeatArrangePlace():
		return "library_placement"
	}
	return "bottom"
}

// span walks this ask's repeated picks on the scratch position, always taking the
// first offered: how many picks it needs at least and takes at most. The kernel asks
// one pick at a time where gorge asks for a list.
func (g *Game) span() (min, max int) {
	g.scratch()
	min = -1
	for {
		pick, done := dirac.Action(0), false
		found := false
		for i := 0; i < int(g.wd.N); i++ {
			if isDecline(g.wd.Options[i]) {
				done = true
			} else if !found {
				pick, found = g.wd.Options[i], true
			}
		}
		if done && min < 0 {
			min = max
		}
		if !found {
			break
		}
		g.ws.Apply(pick)
		max++
		prev := g.wd
		step(g.ws, &g.wd)
		if !g.sameAsk() || !continues(&prev, &g.wd, pick) {
			break
		}
	}
	if min < 0 {
		min = max
	}
	return min, max
}

// continues reports whether next is the same ask as prev with pick gone from it.
func continues(prev, next *dirac.Decision, pick dirac.Action) bool {
	if next.Kind != prev.Kind || next.Sub != prev.Sub || next.Player != prev.Player || next.N == 0 || next.N >= prev.N {
		return false
	}
	for i := 0; i < int(next.N); i++ {
		a := next.Options[i]
		if a == pick {
			return false
		}
		found := false
		for j := 0; j < int(prev.N); j++ {
			found = found || prev.Options[j] == a
		}
		if !found && !isDecline(a) {
			return false
		}
	}
	return true
}

// askOption reads one kernel option of an ask as the gorge option it stands for, with
// its place in gorge's order.
func (g *Game) askOption(x dirac.Action, c canon.Canon, i uint32) (o decision.Option, key uint32, unless bool) {
	me := g.d.Player
	k := c.Kind()
	o.Obj = g.ids.ref(c.Src(), &g.kp)
	o.Player = state.PlayerID(me)
	key = i
	switch {
	case k == canon.ActAttack:
		o.Kind = "attacker"
		if canon.IsPlayerOrNone(c.Tgt()) {
			o.Player = state.PlayerID(c.Tgt() - canon.RefPlayer)
			key = g.zoneKey(c.Src()) << 8
		} else {
			o.Battle = g.ids.ref(c.Tgt(), &g.kp)
			if int(c.Tgt()) < int(g.kp.NObj) {
				o.Player = state.PlayerID(g.kp.Objs[c.Tgt()].Ctrl)
			}
			key = g.zoneKey(c.Src())<<8 | 1 + g.zoneKey(c.Tgt())&0x7F
		}
		o.Required = g.s.MustAttack(dirac.Obj(c.Src()))
		o.Label = g.seenName(c.Src())
	case k == canon.ActBlock:
		o.Kind, o.Attacker, o.Player = "block", g.ids.ref(c.Tgt(), &g.kp), state.PlayerID(me)
		o.Group = "blocker:" + strconv.FormatUint(uint64(o.Obj), 10)
		if g.s.HasKeyword(dirac.Obj(c.Tgt()), kop.KwMenace) {
			o.MinBlockers = 2
		}
		key = g.zoneKey(c.Src())<<8 | g.zoneKey(c.Tgt())&0xFF
		o.Label = g.seenName(c.Src()) + " blocks " + g.seenName(c.Tgt())
	case k == canon.ActTarget:
		t := c.Tgt()
		switch {
		case canon.IsPlayerOrNone(t):
			o.Kind, o.Player, o.Obj = "player", state.PlayerID(t-canon.RefPlayer), 0
			o.Controller = o.Player
			key = uint32(t - canon.RefPlayer)
			o.Label = "Player " + strconv.Itoa(int(o.Player)+1)
		case t >= canon.RefStack:
			i, _ := canon.StackRefIndex(t)
			o.Kind, o.Obj = "spell", g.ids.ref(t, &g.kp)
			key = 1<<24 | uint32(i)
			o.Label = g.stackName(i)
		default:
			o.Obj = g.ids.ref(t, &g.kp)
			o.Kind = "permanent"
			o.Label = g.seenName(t)
			if int(t) < int(g.kp.NObj) {
				po := &g.kp.Objs[t]
				o.Controller = state.PlayerID(po.Owner)
				switch po.Zone {
				case kop.ZoneBattlefield:
					o.Controller = state.PlayerID(po.Ctrl)
				case kop.ZoneStack:
					o.Kind = "spell"
				}
				o.Player = o.Controller
			}
			key = 1<<24 | 1<<20 | g.zoneKey(t)
			if o.Kind == "spell" {
				key = 1<<24 | uint32(g.stackPos(t))
			}
		}
	case k == canon.ActMode:
		o.Kind = "mode"
		o.Label = "Mode " + strconv.Itoa(int(c.Mode())+1)
		o.Player = state.PlayerID(me)
		if src := g.s.FeatSource(); src != dirac.NoObj && g.d.Sub != dirac.ChWardPay {
			o.Obj = g.ids.obj(canon.Ref(src))
		}
		if g.d.Sub == dirac.ChGenCipher {
			o.Obj = g.ids.obj(canon.Ref(x.Source())) // gorge effCipher's "mode" option names the creature
			o.Label = "Encode on " + g.seenName(canon.Ref(x.Source()))
		}
		if g.d.Sub == dirac.ChGenCastFree {
			o.Obj = g.ids.obj(canon.Ref(x.Source()))
			o.Label = "Play " + g.cardName(canon.Ref(x.Source()))
		}
		key = uint32(c.Mode())
		if g.d.Sub == dirac.ChWardPay || g.d.Sub == dirac.ChGenPayMode {
			unless = true
			_, pay, decline := g.unlessWords()
			if x.Mode() == 1 {
				o.Mode, o.Label = decision.ModeUnlessPay, pay
			} else {
				o.Mode, o.Label = decision.ModeUnlessDecline, decline
			}
		}
	case k == canon.ActOrder:
		o.Kind, o.Label = "trigger", g.pendingTriggerLabel(int(x.Target()), c.Src())
		key = uint32(x.Target())
	case k == canon.ActYes:
		o.Kind, o.Label, key = "yes", "Yes", 0
	case k == canon.ActNo:
		o.Kind, o.Label, key = "no", "No", 1
	case k == canon.ActArrange:
		o.Kind, o.Label = "arrange", g.seenName(c.Src())
		key = g.zoneKey(c.Src())
	case k == canon.ActReplacement:
		o.Kind, o.Label = "replacement", g.seenName(c.Src())
	case k == canon.ActBottom:
		o.Kind, o.Label = "bottom", g.seenName(c.Src())
		key = g.zoneKey(c.Src())
	case k == canon.ActKeep:
		o.Kind, o.Label = "keep", "Keep"
	case k == canon.ActCommanderZone:
		// CR 903.9a: mode 0 puts it into the command zone, mode 1 leaves it
		o.Kind, o.Label = "command_zone", "Put it into the command zone"
		if c.Mode() == 1 {
			o.Kind, o.Label = "leave", "Leave it"
		}
	case k == canon.ActMulligan:
		o.Kind, o.Label = "mulligan", "Mulligan"
	case k >= canon.ActChoose:
		o, key = g.chooseOption(x, c)
	}
	return o, key, unless
}

// chooseOption reads a KChoose pick.
func (g *Game) chooseOption(x dirac.Action, c canon.Canon) (decision.Option, uint32) {
	o := decision.Option{Obj: g.ids.ref(c.Src(), &g.kp), Kind: chooseKind(c, g.d.Sub), Player: state.PlayerID(g.d.Player)}
	if n, ok := canon.OptInSeatName(o.Kind); ok {
		o.Kind = n // gorge's repeat_each_optional options, 1:1 (the subject seat is the decision's Player)
		o.Label = strings.ToUpper(n[:1]) + n[1:]
	}
	if o.Obj == 0 && canon.IsPlayerOrNone(c.Tgt()) && c.Tgt() != canon.RefNone {
		o.Player = state.PlayerID(c.Tgt() - canon.RefPlayer)
	}
	if o.Kind == "multikick" && g.s.FeatPlayKickAsk() {
		o.Kind = "kicker" // gorge's playKickAsk: the kicker of a cast an effect makes
	}
	if front, face, ok := g.s.FeatPlayFaceAsk(); ok && o.Kind == "multikick" {
		o.Kind, o.Amount = "castface", int(c.Mode()) // gorge's playFaceAsk: which spell a cast an effect makes is
		o.Label = g.playFaceAnswer(front, face, o.Amount)
		return o, g.chooseKey(x)
	}
	switch o.Kind {
	case "kicker":
		o.Amount = int(c.Mode())
		o.Label = g.kickerAnswer(uint8(o.Amount))
	case "x":
		o.Amount = int(c.Mode())
		o.Label = "X = " + strconv.Itoa(o.Amount)
	case "multikick":
		o.Amount = int(c.Mode())
		o.Label = "Pay the multikicker cost " + strconv.Itoa(o.Amount) + " time(s)"
	case "number", "move_counter": // gorge's MoveCounter amount ask: the count on Amount and as the label
		o.Amount = int(c.Mode())
		o.Label = strconv.Itoa(o.Amount)
	case "paylife":
		o.Amount = int(c.Mode()) // gorge etbPayLifeOptions: "N life", the amount on Amount
		o.Label = strconv.Itoa(o.Amount) + " life"
	case "readahead":
		o.Amount = int(c.Mode()) // gorge readAheadOptions: "Chapter <numeral>", the chapter on Amount
		o.Label = "Chapter " + romanChapter(o.Amount)
	case "altaddcost":
		o.Amount = int(x.Target()) // the part; the canonical mode is its position, payable parts first
		o.Label = g.altAddLabel(o.Amount)
	case "division":
		g.labelDivision(&o, c.Mode())
	case "primary":
		o.Player = 0
	case "destination":
		o.Mode = "primary" // gorge's changezone_dest_alt (dirac ChGenDestAlt)
		if c.Mode() == 1 {
			o.Mode = "alternate"
		}
	case "bottom":
		o.Player = 0
	case "mana":
		if int(c.Mode()) < len(canon.ManaSyms) {
			o.ManaSymbol = canon.ManaSyms[c.Mode() : c.Mode()+1]
			o.Label = o.ManaSymbol
		}
	case "color":
		if int(c.Mode()) < len(colorNames) {
			o.Label = colorNames[c.Mode()]
		}
	case "pay":
		o.Kind = "pay_" + [8]string{"W", "U", "B", "R", "G", "C", "generic", "life"}[c.Mode()&7]
		o.Amount = 1
	case "gift_promise":
		// gorge giftAsk: the promised opponent, the mode-th of the
		// decider's opponents in AliveFrom(decider) order
		n := 0
		for _, p := range g.board.g.AliveFrom(state.PlayerID(g.d.Player)) {
			if p == state.PlayerID(g.d.Player) {
				continue
			}
			if n == int(c.Mode()) {
				o.Player = p
				o.Label = "Promise " + g.board.g.SeatFacingName(p) + " the gift"
				break
			}
			n++
		}
	case "vote_card":
		// gorge effCardVote names the candidate's controller (CR 400.2)
		if t := c.Src(); int(t) < int(g.kp.NObj) {
			o.Player = state.PlayerID(g.kp.Objs[t].Ctrl)
		}
	}
	if o.Label == "" {
		if l := g.bareLabel(&o, x, c); l != "" {
			o.Label = l
		} else if g.d.Sub == dirac.ChDrawUpto {
			o.Label = "a card" // unseen until drawn: a pick is only counted
		} else if o.Obj != 0 {
			o.Label = g.seenName(c.Src())
		} else {
			o.Label = strings.ReplaceAll(o.Kind, "_", " ")
		}
	}
	return o, g.chooseKey(x)
}

// chooseOtherKinds names gorge's option kind for the kernel asks that share
// canon.ChooseOther, which the canonical option alone cannot tell apart.
var chooseOtherKinds = map[dirac.ChoiceKind]string{
	dirac.ChGenRingBearer:  "ring_bearer",  // gorge effRingTemptsYou
	dirac.ChGenPair:        "pair",         // gorge effPair (soulbond)
	dirac.ChMoveCounterAny: "move_counter", // gorge's MoveCounter amount ask
}

// chooseKind is the gorge option kind of choose pick c under kernel ask sub:
// the ChooseKinds entry, else the kind sub names, else "other".
func chooseKind(c canon.Canon, sub dirac.ChoiceKind) string {
	if i := int(c.Kind() - canon.ActChoose); i < len(canon.ChooseKinds) {
		return canon.ChooseKinds[i]
	}
	if k, ok := chooseOtherKinds[sub]; ok {
		return k
	}
	return "other"
}

// altAddLabel words part i of the either-or additional cost of the spell being built.
func (g *Game) altAddLabel(i int) string {
	card, _, _, _ := g.s.Building()
	if param, ok := g.face(card).KeywordParam("AlternateAdditionalCost"); ok {
		if parts := cost.AltAddParts(param); i < len(parts) {
			return oneOf(cost.CapitaliseFirst(cost.CostPhrase(cost.ParseCost(parts[i]))))
		}
	}
	return strconv.Itoa(i)
}

// unlessWords words the prompt and two options of a cost asked inside a resolution:
// ward's, the resolving ability's UnlessCost$, or an ImmediateTrigger / reflexive
// ability's Cost$ (e.g. Riddle Gate Gargoyle's PayEnergy<2>).
func (g *Game) unlessWords() (prompt, pay, decline string) {
	src := g.s.FeatSource()
	var f *cards.Face
	if src != dirac.NoObj {
		f = g.face(g.kp.Objs[src].Card)
	}
	if g.d.Sub == dirac.ChWardPay && f != nil {
		if cost, ok := f.KeywordParam("Ward"); ok {
			p := effects.UnlessPayPhrase(cost)
			return p + " for ward?", p, "Don't pay"
		}
	}
	if top := int(g.kp.NStack) - 1; top >= 0 {
		e := &g.kp.Stack[top]
		if f == nil {
			f = g.face(e.Card)
		}
		name := "The permanent"
		if f != nil && f.Name != "" {
			name = f.Name
		}
		// An ability can ask two players for two costs (Aether Spike: energy of its
		// caster, then mana of the spell's controller), so the payer decides; aimed at
		// the caster's own spell both asks are theirs, and neither cost is named.
		asks := 0
		for sa := g.stackSA(e); sa != nil; sa = sa.Sub {
			if effects.ActivationOf(sa).UnlessCost != "" {
				asks++
			}
		}
		for sa := g.stackSA(e); sa != nil; sa = sa.Sub {
			if asks > 1 && (sa.Params["UnlessPayer"] == "You") != (g.d.Player == e.Ctrl) {
				continue
			}
			if cost := effects.ActivationOf(sa).UnlessCost; cost != "" {
				prompt, pay, decline = effects.UnlessWording(sa, cost, name)
				said, words := effects.UnlessPayPhrase(cost), costWords(cost)
				if t := e.Targets[0]; asks > 1 && int(t) < len(g.kp.Objs) && g.kp.Objs[t].Ctrl == e.Ctrl {
					words = payTheCost
				}
				return strings.ReplaceAll(prompt, said, words), strings.ReplaceAll(pay, said, words), decline
			}
		}
		for sa := g.stackSA(e); sa != nil; sa = sa.Sub {
			if cost := strings.TrimSpace(sa.Params["Cost"]); cost != "" {
				p := costWords(cost)
				desc := g.resolvingTriggerText()
				if desc == "" {
					desc = strings.TrimSpace(sa.Params["TriggerDescription"])
					if desc == "" {
						desc = strings.TrimSpace(sa.Params["SpellDescription"])
					}
					if f != nil && f.Name != "" {
						desc = named(desc, f.Name)
					}
				}
				if desc != "" {
					return desc, p, "Don't pay"
				}
				return p + ", or decline", p, "Don't pay"
			}
		}
	}
	if text, p, ok := g.entryCost(); ok {
		return text, p, "Don't pay"
	}
	return "Pay the cost, or decline", payTheCost, "Don't pay"
}

// resolvingTriggerText returns the printed TriggerDescription$ of the triggered
// ability currently on top of the stack, with CARDNAME substituted.
func (g *Game) resolvingTriggerText() string {
	top := int(g.kp.NStack) - 1
	if top < 0 {
		return ""
	}
	e := &g.kp.Stack[top]
	srcCard := e.Card
	if int(e.Source) < int(g.kp.NObj) {
		srcCard = g.kp.Objs[e.Source].Card
	}
	gi := g.tr.StackAbility(srcCard, e.Card, e.Ability)
	desc := strings.TrimSpace(g.triggerText(e.Card, gi))
	if desc == "" {
		if sa := g.stackSA(e); sa != nil {
			desc = strings.TrimSpace(sa.Params["TriggerDescription"])
			if desc == "" {
				desc = strings.TrimSpace(sa.Params["SpellDescription"])
			}
		}
	}
	if desc == "" {
		return ""
	}
	if f := g.face(e.Card); f != nil && f.Name != "" {
		desc = named(desc, f.Name)
	}
	return desc
}

// pendingTriggerLabel names a pending trigger for KTriggerOrder as "<card>: <description>"
// so players ordering multiple triggers can always tell them apart.
func (g *Game) pendingTriggerLabel(i int, src canon.Ref) string {
	name := g.seenName(src)
	if i < 0 || i >= g.s.NumPending() {
		return name
	}
	_, card, ab, _, _ := g.s.PendingTrigger(i)
	if gi, ok := g.tr.Origin(card, ab); ok {
		if gi == 255 {
			gi = 0x80
		}
		if d := strings.TrimSpace(g.triggerText(card, gi)); d != "" {
			if f := g.face(card); f != nil && f.Name != "" {
				d = named(d, f.Name)
			}
			return name + ": " + d
		}
	}
	return name
}

// colorNames words a colour choice, in canon.ManaSyms' order.
var colorNames = [...]string{"White", "Blue", "Black", "Red", "Green"}

// landWontStay reports whether land f, played by p, would not stay on the battlefield:
// its enters trigger asks for a land to return and p controls no other that qualifies.
func (g *Game) landWontStay(p uint8, f *cards.Face) bool {
	if f == nil {
		return false
	}
	filter := effects.EntryLandReturn(f)
	if filter == "" {
		return false
	}
	for o := 0; o < int(g.kp.NObj); o++ {
		po := &g.kp.Objs[o]
		if po.Zone == kop.ZoneBattlefield && po.Ctrl == p && returnFits(filter, g.face(po.Card), po.Flags&dirac.ProjTapped != 0) {
			return false
		}
	}
	return true
}

// returnFits reads a return cost's filter against a permanent the seat controls:
// Type.mod+mod, of what these costs say. A modifier it does not know is taken to fit.
func returnFits(filter string, f *cards.Face, tapped bool) bool {
	if f == nil {
		return false
	}
	base, mods, _ := strings.Cut(filter, ".")
	if !slices.Contains(f.Types, base) {
		return false
	}
	for _, m := range strings.Split(mods, "+") {
		if not, ok := strings.CutPrefix(m, "non"); ok && slices.Contains(f.Types, not) || m == "untapped" && tapped {
			return false
		}
	}
	return true
}

// labelDivision says how split number i divides the attacker's damage, in the words a
// v2 mapping rebuilds. Amount is the first blocker's share, as on gorge.
func (g *Game) labelDivision(o *decision.Option, i uint8) {
	var blockers [dirac.MaxPerm]dirac.Obj
	var split [dirac.MaxPerm]uint8
	if q, ok := g.s.FeatDivisionShare(); ok {
		lo, hi := q.Amounts(int(i))
		o.Amount, o.Label = lo, strconv.Itoa(lo)
		if hi != lo {
			o.Label += "-" + strconv.Itoa(hi)
		}
		o.Label += " to " + g.shareName(q)
		return
	}
	n, _ := g.s.FeatDivision(&blockers)
	_, toDef, defTgt := g.s.FeatDivisionSplit(int(i), &split)
	o.Amount = int(split[0])
	for j := range n {
		if j > 0 {
			o.Label += ","
		}
		o.Label += strconv.Itoa(int(split[j])) + " to " + g.recipientName(blockers[j])
	}
	if toDef > 0 && defTgt != dirac.NoTarget {
		var defName string
		if defTgt >= dirac.PlayerTarget0 && defTgt < dirac.PlayerTarget0+dirac.MaxSeats {
			defName = g.board.g.SeatFacingName(state.PlayerID(defTgt - dirac.PlayerTarget0))
		} else {
			defName = g.seenName(canon.Ref(defTgt))
		}
		if o.Label != "" {
			o.Label += ","
		}
		o.Label += strconv.Itoa(int(toDef)) + " to " + defName
	}
}

// recipientName is what a damage division calls creature b.
func (g *Game) recipientName(b dirac.Obj) string {
	po := &g.kp.Objs[b]
	if po.Flags&dirac.ProjFaceDown != 0 {
		return g.seenName(canon.Ref(b))
	}
	return g.face(po.Card).Name
}

// shareName is the recipient a question about one share asks about, with its
// place in the order when there are several.
func (g *Game) shareName(q dirac.DivisionShare) string {
	name := g.recipientName(q.To)
	if q.N > 1 {
		name += " (" + strconv.Itoa(q.I) + " of " + strconv.Itoa(q.N) + ")"
	}
	return name
}

// damageDivision describes the pending damage division: its recipients, what is
// lethal to each, and each option's shares (poseAsk has listed the options in g.acts).
func (g *Game) damageDivision() *decision.DamageDivision {
	var to [dirac.MaxPerm]dirac.Obj
	var lethal, split [dirac.MaxPerm]uint8
	n, total := g.s.FeatDivision(&to)
	_, trample := g.s.FeatDivisionLethal(&lethal)
	out := &decision.DamageDivision{Total: total, Trample: trample, FirstStrike: g.s.FeatDivisionFirst(), Open: g.s.FeatDivisionOpen()}
	for i := range n {
		out.Recipients = append(out.Recipients, decision.DamageRecipient{Obj: g.ids.obj(canon.Ref(to[i])), Lethal: int(lethal[i])})
	}
	for _, act := range g.acts {
		g.s.FeatDivisionSplit(int(act.Mode()), &split)
		row := make([]int, n)
		for i := range row {
			row[i] = int(split[i])
		}
		out.Splits = append(out.Splits, row)
	}
	if !trample {
		return out
	}
	switch def := g.s.FeatDivisionDefender(); {
	case def == dirac.NoTarget:
		out.DefenderGone = true
	case def >= dirac.PlayerTarget0 && def < dirac.PlayerTarget0+dirac.MaxSeats:
		out.DefenderPlayer = state.PlayerID(def - dirac.PlayerTarget0)
	default:
		out.DefenderObj = g.ids.obj(canon.Ref(def))
	}
	return out
}

// stackPos is where spell object o sits on the stack.
func (g *Game) stackPos(o canon.Ref) int {
	for i := 0; i < int(g.kp.NStack); i++ {
		if e := &g.kp.Stack[i]; e.Kind == 0 && canon.Ref(e.Source) == o {
			return i
		}
	}
	return 0
}

// zoneKey orders objects as gorge's zone walks meet them.
func (g *Game) zoneKey(obj canon.Ref) uint32 {
	if obj >= canon.RefStack || int(obj) >= int(g.kp.NObj) {
		return uint32(obj)
	}
	po := &g.kp.Objs[obj]
	return uint32(po.Zone)<<16 | uint32(po.Ctrl)<<8 | uint32(po.ZoneIdx)
}

// chooseKey is a DkChoose option's place in gorge's option order.
func (g *Game) chooseKey(x dirac.Action) uint32 {
	src, mode := x.Source(), x.Mode()
	switch g.d.Sub {
	case dirac.ChOptional, dirac.ChWardPay, dirac.ChOptDiscMay, dirac.ChGenMayShuffle, dirac.ChGenPay, dirac.ChGenPayMode,
		dirac.ChGenTopBottom, dirac.ChGenLeyline, dirac.ChGenDiscUnless, dirac.ChGenOptInSeat:
		return 1 - uint32(mode&1) // yes, pay, top and unless come first
	case dirac.ChGenDivide, dirac.ChCastDivide:
		return uint32(g.s.FeatDivideIndex(dirac.TCode(src)))
	case dirac.ChX, dirac.ChTrigX, dirac.ChMultikick, dirac.ChDivide, dirac.ChAsUnblocked, dirac.ChGenBranch, dirac.ChGenPileChoose, dirac.ChGenColor, dirac.ChGenManaChoice,
		dirac.ChAltAdd, dirac.ChGenPip, dirac.ChGenReplOrder, dirac.ChGenGift, dirac.ChCostForage, dirac.ChGenKeepTapped, dirac.ChGenDestAlt, dirac.ChBand, dirac.ChEnlist, dirac.ChGenCipher, dirac.ChExert:
		return uint32(mode)
	case dirac.ChLearn:
		return dirac.LearnKey(src, mode)
	case dirac.ChGenType:
		return g.s.FeatTypeKey(g.d.Player, int(x.Target())<<8|int(mode))
	case dirac.ChGenChooseCard, dirac.ChGenChooseEach, dirac.ChGenCastFree:
		return uint32(src)
	}
	if src == dirac.TCode(dirac.NoObj) || dirac.IsPlayerOrNone(src) {
		return uint32(mode)
	}
	return g.zoneKey(canon.Ref(src))
}

// unlessSA stands for the resolving ability of an unless-pay ask; a client reads only
// that one is there.
var unlessSA = &cards.SA{}

// targetSlot follows which target of one build the kernel is asking for.
type targetSlot struct {
	key  uint32
	slot int
}

// fillTargetEffect names a target ask's source and what the chosen target will
// suffer: the k-th targeted ability of the chain being cast or activated.
func (g *Game) fillTargetEffect(d *decision.Decision) {
	card, ab, _, building := g.s.Building()
	src := g.s.FeatSource()
	key := uint32(src) | 1<<30
	if building {
		key = uint32(card)<<16 | uint32(ab)<<8 | uint32(src) | 1<<31
	}
	if key == g.targets.key {
		g.targets.slot++
	} else {
		g.targets = targetSlot{key: key}
	}
	if src != dirac.NoObj {
		d.Source = g.ids.obj(canon.Ref(src))
	}
	if !building {
		if top := int(g.kp.NStack) - 1; top >= 0 {
			targetSet(d, g.stackSA(&g.kp.Stack[top]))
		}
		return
	}
	if top := int(g.kp.NStack) - 1; top >= 0 && g.kp.Stack[top].Kind == 2 {
		d.Source = g.ids.stack[top]
	}
	abs := g.tbl.Cards
	valid := int(card) < len(abs) && int(ab) < len(abs[card].Abilities)
	activated := valid && (abs[card].Abilities[ab].Kind == kop.AbActivated || abs[card].Abilities[ab].Kind == kop.AbMana)
	sa := g.buildingSA(card, ab)
	g.chooseTargetEffect(d, card, sa)
	// gorge's TargetEffect.Host: the object casting or activating, which the
	// bot never adds past Min to an up-to removal of its own
	if d.TargetEffect != nil && src != dirac.NoObj {
		d.TargetEffect.Host = g.ids.obj(canon.Ref(src))
	}
	// gorge's cast-time ask names no source for an activated ability, whose object
	// is not yet minted, an Attach excepted
	if activated && (d.TargetEffect == nil || d.TargetEffect.API != "Attach") {
		d.Source = 0
	}
}

// resolvingSA is the part of the resolving ability that runs api, or nil.
func (g *Game) resolvingSA(api string) *cards.SA {
	top := int(g.kp.NStack) - 1
	if top < 0 {
		return nil
	}
	sa := g.stackSA(&g.kp.Stack[top])
	for sa != nil && sa.API != api {
		sa = sa.Sub
	}
	return sa
}

// buildingSA is the spell ability a cast or activation under way runs.
func (g *Game) buildingSA(card dirac.CardID, ab uint8) *cards.SA {
	abs := g.tbl.Cards
	if int(card) < len(abs) && int(ab) < len(abs[card].Abilities) && abs[card].Abilities[ab].Kind == kop.AbSpell || ab == 255 {
		return g.faceSA(card, 255)
	}
	if g.tr.Origin != nil {
		if gi, ok := g.tr.Origin(card, ab); ok {
			return g.faceSA(card, gi)
		}
	}
	return nil
}

// modeSA is the ability a mode ask is about: the one being put on the stack, else
// the top of the stack.
func (g *Game) modeSA() (dirac.CardID, *cards.SA) {
	var sa *cards.SA
	card, ab, _, building := g.s.Building()
	if building {
		sa = g.buildingSA(card, ab)
	} else if top := int(g.kp.NStack) - 1; top >= 0 {
		card, sa = g.kp.Stack[top].Card, g.stackSA(&g.kp.Stack[top])
	}
	return card, sa
}

// labelModes words a modal ability's options from its Choices$, as gorge does.
func (g *Game) labelModes(d *decision.Decision) {
	card, sa := g.modeSA()
	f := g.face(card)
	switch {
	case g.d.Sub == dirac.ChGenBranch:
		for ; sa != nil && sa.API != "GenericChoice"; sa = sa.Sub {
		}
		if src := g.s.FeatEnterSource(); int(src) < int(g.kp.NObj) {
			// "As this enters, it becomes your choice of": no ability of the stack's
			f, sa = g.face(g.kp.Objs[src].Card), nil
		}
		if sa == nil {
			sa = onlyChoice(f, "GenericChoice")
		}
	case sa == nil || sa.API != "Charm":
		if g.d.Sub != 0 {
			return
		}
		sa = onlyChoice(f, "Charm") // a "when you do, choose one"
	}
	if sa == nil || f == nil {
		return
	}
	// A charm's or a GenericChoice's ("sacrifice a permanent, discard a card, or
	// lose 3 life") wire options are only the offerable ones; the GenericChoice's
	// ability may be a sub of the one on the stack.
	// Both read the kernel's own option, whose mode is the choice's place in
	// Choices$. The canonical option's mode is the place among the OFFERED modes
	// (gorge's dense list, canon.Translator's AkMode), which differs as soon as an
	// earlier mode has no legal target: Thraben Charm with no enchantment offered
	// damage and exile-graveyards, and the second was worded "Destroy target
	// enchantment" (arena, 21 Dec 2026).
	choices := strings.Split(sa.Params["Choices"], ",")
	for i := range d.Options {
		o := &d.Options[i]
		m := int(g.acts[i].Mode())
		if o.Kind == "mode" && m < len(choices) {
			name := strings.TrimSpace(choices[m])
			o.Label = named(effects.CharmModeLabel(cards.ResolveSVar(f.SVars, name), name), f.Name)
		}
	}
}

// targetSet writes what a target ask's whole answer must satisfy: Decision.Validate
// holds an answer to one option of a Group.
func targetSet(d *decision.Decision, sa *cards.SA) {
	if sa == nil {
		return
	}
	t := effects.TargetsOf(sa)
	d.TargetsWithSameController = t.Has(effects.TgtSameController)
	if t.Flags&(effects.TgtForEachPlayer|effects.TgtDifferentControllers) == 0 {
		return
	}
	for i := range d.Options {
		d.Options[i].Group = "target-controller-" + strconv.Itoa(int(d.Options[i].Controller))
	}
}

// costDesc matches a cost part with a display name after its count and type, and
// costHybrid a hybrid symbol as a script spells it.
var (
	costDesc   = regexp.MustCompile(`<([^/>]+/[^/>]+)/[^>]*>`)
	costHybrid = regexp.MustCompile(`\b([WUBRG2])([WUBRG])\b`)
)

// offerCost is an ability's cost as the wire writes it.
func offerCost(sa *cards.SA) string {
	return costHybrid.ReplaceAllString(costDesc.ReplaceAllString(sa.ParamStr(cards.PKCost), "<$1>"), "$1/$2")
}

// loyaltyRe reads a loyalty cost's counters from an ability's cost text.
var loyaltyRe = regexp.MustCompile(`(?i)(Add|Sub)Counter<(\w+)/LOYALTY>`)

// loyaltyOf is the facts a bot ranks a loyalty ability by, nil for any other ability.
func loyaltyOf(sa *cards.SA, cost string) *decision.Loyalty {
	m := loyaltyRe.FindStringSubmatch(cost)
	if m == nil {
		return nil
	}
	l := &decision.Loyalty{Ultimate: strings.EqualFold(strings.TrimSpace(sa.ParamStr(cards.PKUltimate)), "True")}
	n, err := strconv.Atoi(m[2])
	switch {
	case err != nil:
		l.X = true
	case strings.EqualFold(m[1], "Add"):
		l.Delta = int32(n)
	default:
		l.Delta = -int32(n)
	}
	return l
}

func (g *Game) chooseTargetEffect(d *decision.Decision, card dirac.CardID, sa *cards.SA) {
	var chain []*cards.SA
	f := g.face(card)
	for x := sa; x != nil; x = x.Sub {
		if (x.API == "Charm" || x.API == "GenericChoice") && f != nil {
			modes := g.s.BuildModes()
			for i, name := range strings.Split(x.Params["Choices"], ",") {
				if i < 8 && modes&(1<<i) != 0 {
					for m := cards.ResolveSVar(f.SVars, strings.TrimSpace(name)); m != nil; m = m.Sub {
						chain = append(chain, m)
					}
				}
			}
			continue
		}
		chain = append(chain, x)
		if x.API == "ImmediateTrigger" && f != nil {
			for m := cards.ResolveSVar(f.SVars, x.Params["Execute"]); m != nil; m = m.Sub {
				chain = append(chain, m)
			}
		}
	}
	k := 0
	for i, x := range chain {
		if _, ok := x.Params["ValidTgts"]; !ok {
			if _, ok := x.Params["TgtPrompt"]; !ok {
				continue
			}
		}
		if k >= g.targets.slot && slotFits(x, d) || i == len(chain)-1 {
			d.TargetEffect = g.targetEffect(x, f, chain[:i])
			targetSet(d, x)
			return
		}
		k++
	}
	if sa != nil {
		d.TargetEffect = g.targetEffect(sa, f, nil)
		targetSet(d, sa)
	}
}

// slotFits reports whether a targeted ability's ValidTgts$ admits the offered targets'
// controllers: the kernel skips a slot with one option, so counting slots is not enough.
func slotFits(x *cards.SA, d *decision.Decision) bool {
	valid := x.Params["ValidTgts"]
	if valid == "" || len(d.Options) == 0 {
		return true
	}
	for i := range d.Options {
		o := &d.Options[i]
		ok := false
		for _, alt := range strings.Split(valid, ",") {
			typ, quals, _ := strings.Cut(strings.TrimSpace(alt), ".")
			if o.Kind == "player" {
				if typ != "Player" && typ != "Opponent" && typ != "Any" {
					continue
				}
			} else if typ == "Player" || typ == "Opponent" {
				continue
			}
			mine := o.Player == d.Player
			fits := typ != "Opponent" || !mine
			for _, q := range strings.Split(quals, "+") {
				switch q {
				case "YouCtrl", "YouOwn", "You":
					fits = fits && mine
				case "OppCtrl", "OppOwn", "Opponent":
					fits = fits && !mine
				}
			}
			if fits {
				ok = true
				break
			}
		}
		if !ok {
			return false
		}
	}
	return true
}

// targetEffect describes sa for a seat choosing its target: the API, the removal shape,
// the damage it deals as things stand, and what an Effect grants. before is the chain
// ahead of sa, which says which of the ability's damage instructions is sa's.
func (g *Game) targetEffect(sa *cards.SA, f *cards.Face, before []*cards.SA) *decision.TargetEffect {
	te := &decision.TargetEffect{API: sa.API}
	switch sa.APIKind() {
	case cards.APIDestroy, cards.APIDestroyAll:
		te.Removal = &decision.RemovalEffect{Kind: "destroy"}
	case cards.APISacrifice, cards.APISacrificeAll:
		te.Removal = &decision.RemovalEffect{Kind: "sacrifice"}
	case cards.APIChangeZone:
		if cz := effects.ChangeZoneOf(sa); cz.DestinationKnown {
			if k := removalKind(strings.ToLower(cz.Destination.String())); k != "" {
				te.Removal = &decision.RemovalEffect{Kind: k, Destination: cz.Destination.String()}
			}
		}
	case cards.APIChangeZoneAll:
		dest := effects.ChangeZoneAllOf(sa).DestinationLower
		if k := removalKind(dest); k != "" {
			te.Removal = &decision.RemovalEffect{Kind: k, Destination: dest}
		}
	case cards.APIDealDamage, cards.APIDamageAll:
		te.Damage = &decision.DamageEffect{}
		if n, ok := g.damageAmount(sa, f, before); ok && n >= 0 {
			te.Damage.Amount = &n
		}
	}
	if sa.API == "Effect" && f != nil {
		te.Statics = effects.GrantedStaticModes(sa, f.SVars)
	}
	return te
}

// damageAmount is what sa deals: a literal, or the kernel's reading of its damage
// instruction. An amount that reads the target being chosen, or what a cost will name,
// has no value yet.
func (g *Game) damageAmount(sa *cards.SA, f *cards.Face, before []*cards.SA) (int, bool) {
	amt := effects.DamageAmount(sa)
	if !amt.Present {
		return 0, false
	}
	raw := strings.TrimSpace(amt.Text)
	if n, err := strconv.Atoi(raw); err == nil {
		return n, true
	}
	if f != nil {
		if body := f.SVars[strings.TrimLeft(raw, "+-")]; strings.Contains(body, "Targeted$") || effects.AmountAwaitsCost(body) {
			return 0, false
		}
	}
	n := 0
	for _, x := range before {
		if k := x.APIKind(); k == cards.APIDealDamage || k == cards.APIDamageAll {
			n++
		}
	}
	return g.s.FeatDamageOp(n)
}

func removalKind(dest string) string {
	switch dest {
	case "exile", "graveyard", "library", "command":
		return dest
	case "hand":
		return "bounce"
	}
	return ""
}

// romanChapter is the numeral gorge's read-ahead option label ends with
// (engine/rules readAheadLabels: Chapter I .. VIII).
func romanChapter(n int) string {
	if n >= 1 && n <= 8 {
		return [...]string{"I", "II", "III", "IV", "V", "VI", "VII", "VIII"}[n-1]
	}
	return strconv.Itoa(n)
}

// altCostSuffix is the label suffix of a cast paying alternative cost i
// (1-based), gorge's altCostLabel wording (engine/rules/statics_altcost.go).
func altCostSuffix(i int) string {
	if i == 1 {
		return " (alternative cost)"
	}
	return fmt.Sprintf(" (alternative cost %d)", i)
}

// playFaceAnswer is answer n of the ask which spell a cast an effect makes is, as
// gorge's playFaceAsk words it.
func (g *Game) playFaceAnswer(front, face dirac.CardID, n int) string {
	if n != 0 {
		front = face
	}
	label := "Cast"
	if f := g.face(front); f != nil && f.Name != "" {
		label = named(label, f.Name)
	}
	if n != 0 && g.tbl.Cards[face].FaceMode == kop.FacePrototype {
		label += " (prototype)"
	}
	return label
}

// kickerAnswer words answer n of the kicker ask, as gorge's playKickAsk does.
func (g *Game) kickerAnswer(n uint8) string {
	card, _, _, _ := g.s.Building()
	switch {
	case n == 0:
		return "No kicker"
	case !dirac.FeatKicker2(&g.tbl.Cards[card]):
		return "Kicked"
	case n == 3:
		return "Kicked both"
	}
	return "Kicked " + strconv.Itoa(int(n))
}
