package oracle

import (
	"errors"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/state"
)

// Omo, Queen of Vesuva's everything counter makes a land every land type, so it
// has all five intrinsic "{T}: Add [c]" abilities beside its own (CR 305.6).
// Ugin's Labyrinth's own ability makes a counted amount ({C}, or {C}{C} with a
// card exiled with it: static_landgrantdyn.go) and Cephalid Coliseum's deals
// damage (blgPainOnly): each was a refused matchup beside Omo. The decks hold
// spells of every colour, so all five intrinsic colours are wanted, and
// seven-mana colourless cards for the Labyrinth's imprint.
var omoLandDecks = [2][]string{
	omoLandDeck("Lightning Bolt", "Dark Ritual", "Savannah Lions", "Mulldrifter"),
	omoLandDeck("Shock", "Vampire Nighthawk", "Raise the Alarm", "Counterspell"),
}

func omoLandDeck(spells ...string) []string {
	var d []string
	add := func(n int, names ...string) {
		for _, c := range names {
			for range n {
				d = append(d, c)
			}
		}
	}
	add(4, "Omo, Queen of Vesuva", "Ugin's Labyrinth", "Cephalid Coliseum", "Devourer of Destiny")
	add(5, "Island", "Forest")
	add(2, "Llanowar Elves", "Mind Stone")
	add(3, spells[0], spells[1], spells[2], spells[3])
	return d
}

// omoReach counts the priority points at which a land of each kind stood
// untapped with an everything counter.
type omoReach struct{ one, two, pain int }

func (r *omoReach) check(g *GorgeSide, _ Side) *Divergence {
	for p := range 2 {
		for _, id := range g.E.G.Zone(state.ZBattlefield, state.PlayerID(p)) {
			o := g.E.G.Obj(id)
			if o == nil || o.Tapped || o.Face() == nil || o.Counter("EVERYTHING") == 0 {
				continue
			}
			switch o.Face().Name {
			case "Cephalid Coliseum":
				r.pain++
			case "Ugin's Labyrinth":
				if omoImprinted(g, id) {
					r.two++
				} else {
					r.one++
				}
			}
		}
	}
	return nil
}

// omoImprinted: some exiled card was exiled with the permanent id.
func omoImprinted(g *GorgeSide, id state.ObjID) bool {
	for p := range 2 {
		for _, x := range g.E.G.Zone(state.ZExile, state.PlayerID(p)) {
			if o := g.E.G.Obj(x); o != nil && o.ExiledWith == id {
				return true
			}
		}
	}
	return false
}

// omoLandPolicy is combatPolicy that leaves an imprinted card with the
// Labyrinth (its second ability, which would return it at once, is never used).
func omoLandPolicy(m *Matchup, seed uint64) Policy {
	base := combatPolicy(seed, nil)
	return PolicyFunc(func(c *PickCtx) Canon {
		d := *c.D
		d.Options = slices.DeleteFunc(slices.Clone(c.D.Options), func(o Canon) bool {
			return c.D.Kind == DPriority && o.Kind() == ActActivate && m.InstanceCard(int(o.Src())) == "Ugin's Labyrinth"
		})
		return base.Pick(&PickCtx{D: &d, G: c.G, Seq: c.Seq})
	})
}

// omoLandRun plays the seeds, on both surfaces in turn, and returns what the
// games reached and how many diverged or stalled.
func omoLandRun(t *testing.T, seeds uint64, report bool) (reach omoReach, bad int) {
	t.Helper()
	reg := synthReg(t)
	for seed := uint64(1); seed <= seeds; seed++ {
		r := &Repro{Format: reproFormat, Decks: [2]string{"omo_0", "omo_1"}, Cards: [2][]string{slices.Clone(omoLandDecks[0]), slices.Clone(omoLandDecks[1])},
			Seed: seed, PassElision: true, Surface: []string{"autopay", "full"}[seed%2], Kernel: "custom", MaxTurns: 40}
		res := customPlay(t, reg, r, func(m *Matchup) Policy { return omoLandPolicy(m, r.Seed) }, reach.check)
		if res.Div != nil {
			bad++
			if report {
				t.Errorf("seed %d (%s): diverged at decision %d: %s %s %v", seed, r.Surface, res.Div.At, res.Div.What, res.Div.Field, res.Div.Diff)
			}
		} else if res.StallUnmodelled {
			bad++
			if report {
				t.Errorf("seed %d (%s): kernel stopped: %s", seed, r.Surface, res.Stall)
			}
		}
	}
	return reach, bad
}

// TestOmoLandGrantLockstep: the lands Omo's counter reaches play in step, every
// shape is reached untapped, and the planner takes both faces of an imprinted
// Labyrinth.
func TestOmoLandGrantLockstep(t *testing.T) {
	if isolate(t) {
		return
	}
	reach, _ := omoLandRun(t, 60, true)
	own, intr := dirac.BlgStats.AltOwn.Load(), dirac.BlgStats.AltIntr.Load()
	t.Logf("untapped with the counter: Labyrinth %d, imprinted %d, Coliseum %d; imprinted Labyrinth paid its own {C}{C} %d times, a basic colour %d", reach.one, reach.two, reach.pain, own, intr)
	if reach.one == 0 || reach.two == 0 || reach.pain == 0 || own == 0 || intr == 0 {
		t.Error("a shape was not exercised")
	}
}

// TestOmoLandGrantRefusedWithoutViews: without its views each land is a refused
// matchup beside Omo again, the refusal naming it.
func TestOmoLandGrantRefusedWithoutViews(t *testing.T) {
	if isolate(t) {
		return
	}
	for _, c := range []struct {
		off  *bool
		land string
	}{
		{&dirac.DebugLandGrantDynOff, "Ugin's Labyrinth"},
		{&dirac.DebugLandGrantPainOnlyOff, "Cephalid Coliseum"},
	} {
		*c.off = true
		r := &Repro{Cards: omoLandDecks}
		_, _, _, err := reproSet(t, "custom", r).Matchup(landGrantEntries(r.Cards[0]), landGrantEntries(r.Cards[1]))
		*c.off = false
		var ir *cardset.InteractionRefusal
		if !errors.As(err, &ir) || ir.Reason != "landgrant" || !slices.Contains(ir.Cards, c.land) {
			t.Errorf("without its views: %v, want the landgrant refusal naming %s", err, c.land)
		}
	}
}
