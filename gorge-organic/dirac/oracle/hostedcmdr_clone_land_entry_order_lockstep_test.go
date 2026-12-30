package oracle

import (
	"sync/atomic"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// A Vesuva land play that elects to copy a Forest beside Spelunking ("lands
// you control enter untapped"): CR 616.1c applies the copy (IntoPlayTapped$
// True) first and the untap after it, so neither engine asks an order and the
// copy is untapped.

// cloneLandCount is how many permanents named n seat p controls.
func cloneLandCount(g *GorgeSide, p uint8, n string) int {
	c := 0
	for _, id := range g.E.G.Zone(state.ZBattlefield, state.PlayerID(p)) {
		if o := g.E.G.Obj(id); o != nil && o.Face() != nil && o.Face().Name == n {
			c++
		}
	}
	return c
}

// cloneLandEntry reports whether the last permanent to enter is a copy, and
// whether it is untapped.
func cloneLandEntry(g *GorgeSide) (copied, untapped bool) {
	log := g.E.L.Events
	for i := len(log) - 1; i >= 0; i-- {
		if e := log[i]; e.Kind == events.MoveZone && e.To == state.ZBattlefield {
			o := g.E.G.Obj(e.Obj)
			return o != nil && o.CopyFace != nil, o != nil && !o.Tapped
		}
	}
	return false, false
}

// TestHostedCmdrCloneLandEntryOrder plays Vesuva beside Spelunking decision
// by decision against gorge: Vesuva is played only once Spelunking is out, its
// copy election takes a Forest, and the copy must enter untapped with no order
// ask in either engine.
func TestHostedCmdrCloneLandEntryOrder(t *testing.T) {
	deck := []cardset.Entry{
		{Name: "Spelunking", Count: 10}, {Name: "Vesuva", Count: 12},
		{Name: "Forest", Count: 18},
	}
	var entries, asks, tappedEntries atomic.Int64
	policy := func(seed uint64) Policy {
		rnd := RandomPolicy(seed)
		pending := false // a Vesuva land play beside Spelunking whose copy election took a Forest
		return PolicyFunc(func(c *PickCtx) Canon {
			if c.G == nil {
				return rnd.Pick(c)
			}
			switch c.D.Kind {
			case DReplacement:
				if pending {
					asks.Add(1)
					pending = false
				}
			case DPriority:
				if pending {
					if copied, untapped := cloneLandEntry(c.G); copied {
						entries.Add(1)
						if !untapped {
							tappedEntries.Add(1)
						}
					}
					pending = false
				}
				spel := cloneLandCount(c.G, c.D.Player, "Spelunking")
				var land, cast, vesuva Canon
				var hasLand, hasCast, hasVesuva bool
				for _, a := range c.D.Options {
					switch {
					case a.Kind() == ActPlayLand && refCardName(c.G, a.Src()) == "Vesuva":
						vesuva, hasVesuva = a, true
					case a.Kind() == ActPlayLand:
						land, hasLand = a, true
					case a.Kind() == ActCast && spel == 0 && len(c.G.E.G.Stack) == 0:
						cast, hasCast = a, true // one Spelunking: a second one is a three-way order (not modelled for a land)
					}
				}
				switch {
				case hasVesuva && spel == 1 && cloneLandCount(c.G, c.D.Player, "Forest") > 0:
					pending = true
					return vesuva
				case hasCast:
					return cast
				case hasLand:
					return land
				}
				d := *c.D
				d.Options = nil
				for _, a := range c.D.Options {
					if a.Kind() != ActCast && a.Kind() != ActCastFace && a.Kind() != ActPlayLand {
						d.Options = append(d.Options, a) // only the plays above: never a second Spelunking, nor Vesuva beside two
					}
				}
				if len(d.Options) > 0 {
					return rnd.Pick(&PickCtx{D: &d, G: c.G, Seq: c.Seq})
				}
			default:
				for _, a := range c.D.Options {
					if a.Kind() == ActChoose && a.Mode() == 0 && refCardName(c.G, a.Src()) == "Forest" {
						return a // the copy election: copy a Forest
					}
				}
				if len(c.G.E.G.Stack) > 0 {
					// Spelunking's "put a land card from your hand": never Vesuva, a
					// put rather than a land play (a separate route)
					d := *c.D
					d.Options = nil
					for _, a := range c.D.Options {
						if refCardName(c.G, a.Src()) != "Vesuva" {
							d.Options = append(d.Options, a)
						}
					}
					if len(d.Options) > 0 {
						return rnd.Pick(&PickCtx{D: &d, G: c.G, Seq: c.Seq})
					}
				}
			}
			return rnd.Pick(c)
		})
	}
	decks := [2][]cardset.Entry{deck, deck}
	reg, set, gd := lockstepPool(t, "hosted-cmdr", decks)
	// seeds 8 and 16 would play lockstepSeeds' plain random policy, which
	// reaches the shapes above: run the policy's seeds only
	for _, r := range [][2]uint64{{1, 7}, {9, 15}, {17, 23}} {
		if _, _, n := lockstepSeeds(t, reg, set, "hosted-cmdr", decks, gd, r[0], r[1], false, nil, nil, policy); n != 0 {
			t.Fatalf("seeds %d-%d: %d diverged", r[0], r[1], n)
		}
	}
	if entries.Load() < 3 {
		t.Fatalf("only %d Vesuva copies entered beside Spelunking: the lockstep proves nothing", entries.Load())
	}
	if asks.Load() != 0 || tappedEntries.Load() != 0 {
		t.Fatalf("%d order asks and %d tapped copies, want none (CR 616.1c)", asks.Load(), tappedEntries.Load())
	}
}
