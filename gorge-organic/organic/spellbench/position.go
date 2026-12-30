package spellbench

import (
	"encoding/json"
	"fmt"
	"math"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/server/spellbench/protocol"
)

const unknownCard = kop.NoCard

type position struct {
	board         dirac.Projection
	decision      dirac.Decision
	cast          *organic.CastContext
	ids           map[string]dirac.TCode
	keywords      [dirac.MaxObj]kop.KwMask
	knownKeywords [dirac.MaxObj]bool
	exact         bool // enough public facts to try reconstructing a priority root
}

var steps = map[string]kop.Step{
	"untap": kop.StepUntap, "upkeep": kop.StepUpkeep, "draw": kop.StepDraw,
	"precombat_main": kop.StepMain1, "beginning_of_combat": kop.StepBeginCombat,
	"declare_attackers": kop.StepAttackers, "declare_blockers": kop.StepBlockers,
	"first_strike_damage": kop.StepFirstStrikeDamage, "combat_damage": kop.StepDamage,
	"end_of_combat": kop.StepEndCombat, "postcombat_main": kop.StepMain2,
	"end_step": kop.StepEnd, "cleanup": kop.StepCleanup,
}

func seat(name string) (uint8, bool) {
	switch name {
	case "p0":
		return 0, true
	case "p1":
		return 1, true
	default:
		return 0, false
	}
}

func (b *Bot) card(name *string) kop.CardID {
	if name != nil {
		if c, ok := b.cards[*name]; ok {
			return c
		}
	}
	return unknownCard
}

// Source strings carry identity only when the seat can see the source.
func (b *Bot) sourceCard(ref *protocol.ObjectRef) kop.CardID {
	if ref.Zone == "library" || ref.Zone == "hand" && ref.OwnerSeat != b.seatName {
		return unknownCard
	}
	return b.card(ref.CardName)
}

var keywords = map[string]kop.KwMask{
	"flying": kop.KwFlying, "reach": kop.KwReach, "first strike": kop.KwFirstStrike,
	"double strike": kop.KwDoubleStrike, "deathtouch": kop.KwDeathtouch, "lifelink": kop.KwLifelink,
	"trample": kop.KwTrample, "vigilance": kop.KwVigilance, "haste": kop.KwHaste,
	"menace": kop.KwMenace, "defender": kop.KwDefender, "flash": kop.KwFlash,
	"hexproof": kop.KwHexproof, "indestructible": kop.KwIndestructible, "prowess": kop.KwProwess,
	"protection from everything": kop.KwProtectionAll, "shroud": kop.KwShroud, "ward": kop.KwWard,
	"can't be blocked": kop.KwUnblockable, "can't block": kop.KwCantBlock, "wither": kop.KwWither,
	"kicker": kop.KwKicker, "flashback": kop.KwFlashback, "affinity": kop.KwAffinity,
	"fear": kop.KwFear, "shadow": kop.KwShadow,
}

var counters = map[string]kop.CounterKind{
	"+1/+1": kop.CtrP1P1, "p1p1": kop.CtrP1P1, "-1/-1": kop.CtrM1M1, "m1m1": kop.CtrM1M1,
	"loyalty": kop.CtrLoyalty, "stun": kop.CtrStun, "shield": kop.CtrShield, "flying": kop.CtrFlying,
	"lore": kop.CtrLore, "charge": kop.CtrCharge,
}

func (b *Bot) position(d *protocol.SeatDecision) (*position, error) {
	o := &d.Observation
	if d.ActingSeat != b.seatName || o.Viewer != b.seatName || len(d.Candidates) == 0 || len(d.Candidates) > dirac.MaxOptions {
		return nil, fmt.Errorf("decision does not belong to this seat or has an invalid candidate count")
	}
	p := &position{ids: make(map[string]dirac.TCode), exact: len(o.Stack) == 0 && len(o.PendingTriggers) == 0 && (o.DayNight == nil || *o.DayNight == "none")}
	// A dummy keeps unknown option fields distinct from a visible object at code 0.
	p.board.NObj = 1
	p.board.Turn = uint16(min(o.Turn, math.MaxUint16))
	p.board.Step = steps[o.PhaseStep]
	p.board.Active, p.board.Prio = b.starter, b.player
	if o.ActiveSeat != nil {
		var ok bool
		p.board.Active, ok = seat(*o.ActiveSeat)
		p.exact = p.exact && ok
	} else {
		p.exact = false
	}
	if o.PrioritySeat == nil || *o.PrioritySeat != b.seatName {
		p.exact = false
	}
	add := func(ref protocol.ObjectRef, zone kop.Zone, i int, faceDown bool) (dirac.Obj, bool) {
		owner, ok := seat(ref.OwnerSeat)
		ctrl, ctrlOK := seat(ref.ControllerSeat)
		if !ok || !ctrlOK || p.board.NObj >= dirac.MaxObj || ref.ObjectID == "" {
			p.exact = false
			return 0, false
		}
		if _, exists := p.ids[ref.ObjectID]; exists {
			p.exact = false
			return 0, false
		}
		card := unknownCard
		if !faceDown || owner == b.player {
			card = b.card(ref.CardName)
		}
		n := p.board.NObj
		p.board.NObj++
		p.ids[ref.ObjectID] = dirac.TCode(n)
		p.board.Objs[n] = dirac.ProjObj{Card: card, Owner: owner, Ctrl: ctrl, Zone: zone,
			ZoneIdx: uint8(min(i, math.MaxUint8)), Attached: dirac.NoObj, Blocks: dirac.NoObj, Attacks: dirac.NoTarget}
		if faceDown || card == unknownCard || b.set.InertID(card) {
			p.exact = false
		}
		return n, true
	}
	for i := range o.Players {
		pl := &o.Players[i]
		side, ok := seat(pl.Seat)
		if !ok || int(side) != i {
			return nil, fmt.Errorf("invalid observation seat order")
		}
		m := pl.ManaPool
		p.board.Life[side] = int16(max(math.MinInt16, min(pl.Life, math.MaxInt16)))
		p.board.HandN[side] = uint8(min(pl.HandCount, math.MaxUint8))
		p.board.LibN[side] = uint8(min(pl.LibraryCount, math.MaxUint8))
		p.board.GraveN[side] = uint8(min(len(pl.Graveyard), math.MaxUint8))
		p.board.ExileN[side] = uint8(min(len(pl.Exile), math.MaxUint8))
		p.board.Lands[side] = uint8(min(pl.LandsPlayedThisTurn, math.MaxUint8))
		for k, n := range [6]uint32{m.W, m.U, m.B, m.R, m.G, m.C} {
			p.board.Pool[side][k] = uint8(min(n, math.MaxUint8))
		}
		if len(pl.Command) != 0 || len(pl.Designations) != 0 || len(pl.Counters) != 0 || pl.Poison != nil && *pl.Poison != 0 {
			p.exact = false
		}
		for _, z := range []struct {
			zone    kop.Zone
			records []protocol.ObjectRecord
		}{
			{kop.ZoneBattlefield, pl.Battlefield}, {kop.ZoneHand, pl.Hand},
			{kop.ZoneGraveyard, pl.Graveyard}, {kop.ZoneExile, pl.Exile},
		} {
			if z.zone == kop.ZoneHand && side != b.player {
				continue // The opponent's hand stays masked, including malformed packets.
			}
			for i, r := range z.records {
				if z.zone == kop.ZoneHand && r.OwnerSeat != b.seatName {
					p.exact = false
					continue
				}
				n, ok := add(r.ObjectRef, z.zone, i, r.FaceDown)
				if !ok {
					continue
				}
				obj := &p.board.Objs[n]
				obj.Token = r.Token
				if r.FaceDown {
					obj.Flags |= dirac.ProjFaceDown
				}
				if r.Copy {
					obj.Flags |= dirac.ProjCopy
					p.exact = false
				}
				if r.ExiledBy != nil || r.Permanent != nil && (r.Permanent.PhasedOut || len(r.Permanent.Chosen) != 0 || r.Permanent.ClassLevel != nil || len(r.Permanent.Statuses) != 0) {
					p.exact = false
				}
				if perm := r.Permanent; perm != nil && z.zone == kop.ZoneBattlefield {
					obj.Flags |= flags(perm)
					obj.Damage = uint8(min(perm.Damage, math.MaxUint8))
					for name, count := range perm.Counters {
						k, known := counters[strings.ToLower(name)]
						if !known {
							k = kop.CtrOther
							p.exact = false
						}
						if k < kop.NumCounterKinds2 {
							obj.Counters[k] = uint16(min(uint32(obj.Counters[k])+count, math.MaxUint16))
						} else if k >= kop.CtrCharge && int(k-kop.CtrCharge) < len(obj.CountersX) {
							obj.CountersX[k-kop.CtrCharge] = uint16(min(count, math.MaxUint16))
						} else {
							p.exact = false
						}
					}
				} else if z.zone == kop.ZoneBattlefield {
					p.exact = false
				}
				if c := r.Characteristics; c != nil && z.zone == kop.ZoneBattlefield {
					if c.Power != nil {
						obj.Power = int16(max(math.MinInt16, min(*c.Power, math.MaxInt16)))
					}
					if c.Toughness != nil {
						obj.Tough = int16(max(math.MinInt16, min(*c.Toughness, math.MaxInt16)))
					}
					p.knownKeywords[n] = c.Keywords != nil
					for _, name := range c.Keywords {
						name = strings.ToLower(name)
						key := keywords[name]
						if strings.HasPrefix(name, "ward ") || strings.HasPrefix(name, "ward:") {
							key = kop.KwWard
						}
						p.keywords[n] |= key
					}
				}
				if !p.knownKeywords[n] && obj.Card != unknownCard {
					p.keywords[n] = b.table.Cards[obj.Card].Keywords
				}
			}
		}
	}

	// Spellbench orders the stack bottom to top. Put spells in the same
	// object namespace as hand cards so a later target can point to them.
	for i, item := range o.Stack {
		if i == len(p.board.Stack) {
			break
		}
		se := &p.board.Stack[i]
		se.Source = dirac.NoObj
		se.Ctrl, _ = seat(item.ControllerSeat)
		se.Card = b.card(item.CardName)
		se.Ability = 255
		switch item.StackKind {
		case "spell":
			n, ok := add(item.ObjectRef, kop.ZoneStack, i, item.FaceDown)
			if ok {
				se.Source = n
			}
		case "activated_ability", "activated":
			se.Kind = 1
		default:
			se.Kind = 2
		}
		if se.Kind != 0 {
			p.ids[item.ObjectID] = dirac.StackCode(i)
		}
		if se.Kind != 0 && item.Source != nil {
			se.Card = b.sourceCard(item.Source)
		}
		if item.FaceDown {
			se.Card = unknownCard
		}
		if item.XValue != nil {
			se.X = uint8(min(*item.XValue, math.MaxUint8))
		}
		for j := range se.Targets {
			se.Targets[j] = dirac.NoTarget
		}
		p.board.NStack++
	}
	for i, item := range o.Stack[:p.board.NStack] {
		for j, t := range item.Targets {
			if j == len(p.board.Stack[i].Targets) {
				break
			}
			p.board.Stack[i].Targets[j] = p.target(t)
		}
	}
	for _, pl := range o.Players {
		for _, r := range pl.Battlefield {
			if r.Permanent == nil {
				continue
			}
			n, ok := p.ids[r.ObjectID]
			if !ok {
				continue
			}
			obj := &p.board.Objs[n]
			if t := p.target(r.Permanent.AttachedTo); dirac.IsObjTarget(t) {
				obj.Attached = dirac.Obj(t)
			} else if r.Permanent.AttachedTo != nil {
				p.exact = false
			}
			obj.Attacks = p.target(r.Permanent.AttackTarget)
			if len(r.Permanent.BlockedAttackers) > 0 {
				obj.Blocks = dirac.Obj(p.ref(&r.Permanent.BlockedAttackers[0]))
			}
		}
	}
	p.decision.Player = b.player
	p.decision.Kind, p.decision.Sub = decisionKind(d)
	for _, c := range d.Candidates {
		// An offered scry/surveil card may be named to the player by the
		// candidate. Only the identity of that offered object is encoded.
		switch c.Semantic.Kind {
		case "arrange_card", "order_pick", "select_object", "choose_target":
			for _, r := range []*protocol.ObjectRef{objectField(c.Semantic, "card"), itemField(c.Semantic), targetObject(c.Semantic, "choice"), targetObject(c.Semantic, "target")} {
				if r != nil && r.OwnerSeat == b.seatName && r.Zone == "library" {
					if _, known := p.ids[r.ObjectID]; !known {
						add(*r, kop.ZoneLibrary, 0, false)
					}
				}
			}
		}
	}
	for i, c := range d.Candidates {
		p.decision.Options[i] = p.action(c.Semantic)
	}
	p.decision.N = uint16(len(d.Candidates))
	if src := d.Context.Source; src != nil && (p.decision.Kind == dirac.DkTarget || p.decision.Kind == dirac.DkModes || p.decision.Sub == dirac.ChX) {
		p.cast = &organic.CastContext{Card: b.sourceCard(src), Ability: 255, TargetSlot: -1}
		if p.decision.Kind == dirac.DkTarget {
			p.cast.TargetSlot = number(d.Candidates[0].Semantic, "slot")
		}
	}
	return p, nil
}

func flags(p *protocol.Permanent) (v uint8) {
	if p.Tapped {
		v |= dirac.ProjTapped
	}
	if p.SummoningSick {
		v |= dirac.ProjSick
	}
	if p.Attacking {
		v |= dirac.ProjAttacking
	}
	if p.Blocking {
		v |= dirac.ProjBlocking
	}
	return
}

func (p *position) ref(r *protocol.ObjectRef) dirac.TCode {
	if r != nil {
		if id, ok := p.ids[r.ObjectID]; ok {
			return id
		}
	}
	return dirac.NoTarget
}

func (p *position) target(r *protocol.TargetRef) dirac.TCode {
	if r != nil {
		if r.Player != nil {
			if s, ok := seat(*r.Player); ok {
				return dirac.PlayerTarget0 + dirac.TCode(s)
			}
		}
		return p.ref(r.Object)
	}
	return dirac.NoTarget
}

func readField[T any](s protocol.Semantic, key string) *T {
	field := s.Fields[key]
	if v, ok := field.(T); ok {
		return &v
	}
	if v, ok := field.(*T); ok {
		return v
	}
	raw, ok := field.(json.RawMessage)
	if !ok {
		return nil
	}
	var v *T
	if json.Unmarshal(raw, &v) != nil {
		return nil
	}
	return v
}

func objectField(s protocol.Semantic, key string) *protocol.ObjectRef {
	return readField[protocol.ObjectRef](s, key)
}

func itemField(s protocol.Semantic) *protocol.ObjectRef {
	if r := readField[protocol.OrderItem](s, "item"); r != nil {
		if r.Object != nil {
			return r.Object
		}
		if r.Trigger != nil {
			return r.Trigger.Source
		}
	}
	return nil
}

func targetObject(s protocol.Semantic, key string) *protocol.ObjectRef {
	if r := readField[protocol.TargetRef](s, key); r != nil {
		return r.Object
	}
	return nil
}

func label(s protocol.Semantic, key string) string {
	v, _ := s.Fields[key].(string)
	return v
}
func number(s protocol.Semantic, key string) int {
	value, err := strconv.Atoi(fmt.Sprint(s.Fields[key]))
	if err != nil || value < 0 {
		return 0
	}
	return min(value, math.MaxUint8)
}
func yes(s protocol.Semantic, key string) uint8 {
	if v, _ := s.Fields[key].(bool); v {
		return 1
	}
	return 0
}
