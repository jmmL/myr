package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestOneDeathListsItsTriggersInWalkOrder: a creature's death queues the
// battlefield's dies and leaves triggers source by source, then a graveyard
// card's dies trigger, then an effect's, as gorge's one walk over the event
// does. Each shape leaves out one of the listeners that would put the merged
// walk on by itself.
func TestOneDeathListsItsTriggersInWalkOrder(t *testing.T) {
	const leaves, dies, grave, effect = "leaves", "dies", "graveyard dies", "effect dies"
	for _, c := range []struct {
		name string
		want []string
	}{
		{"battlefield", []string{leaves, dies}},
		{"graveyard", []string{leaves, grave}},
		{"effect", []string{leaves, effect}},
		{"graveyard and effect, no leaves", []string{grave, effect}},
		{"all", []string{leaves, dies, grave, effect}},
	} {
		t.Run(c.name, func(t *testing.T) {
			deck := []cardset.Entry{{Name: "Plains", Count: 20}}
			tbl, _, _, err := cardsettest.Set(t, "fdn").Matchup(deck, deck)
			if err != nil {
				t.Fatal(err)
			}
			card := func(name string, tr kop.Trigger, flags kop.AbilityFlags) CardID {
				tbl.Cards = append(tbl.Cards, kop.CardDef{Name: name, Types: kop.TCreature, Power: 2, Toughness: 2,
					Abilities: []kop.Ability{{Kind: kop.AbTriggered, AFlags: flags, Trig: tr,
						Prog: []kop.Instr{{Op: kop.OpGainLife, Obj: kop.RefController, A: kop.Const(1)}}}}})
				return CardID(len(tbl.Cards) - 1)
			}
			var place []func(sc *scen)
			for _, w := range c.want {
				switch w {
				case leaves:
					id := card(w, kop.Trigger{Event: kop.TrigLeaves}, 0)
					place = append(place, func(sc *scen) { sc.perm(id, 0) })
				case dies:
					id := card(w, kop.Trigger{Event: kop.TrigDies}, 0)
					place = append(place, func(sc *scen) { sc.perm(id, 0) })
				case grave:
					id := card(w, kop.Trigger{Event: kop.TrigDies, Zone: kop.ZoneGraveyard}, 0)
					place = append(place, func(sc *scen) { sc.grave(id, 0, 1) })
				case effect:
					tr := kop.Trigger{Event: kop.TrigDies, Zone: kop.ZoneCommand}
					id := card(w, tr, kop.AfLatent)
					ab := tbl.Cards[id].Abilities[0]
					ab.AFlags = 0
					tbl.Cards[id].Types = kop.TSorcery
					tbl.Emblems = append(tbl.Emblems, kop.Emblem{Abilities: []kop.Ability{ab}, UntilEOT: true})
					emb := uint8(len(tbl.Emblems))
					place = append(place, func(sc *scen) {
						g := &sc.s.g
						g.emb[0][0], g.embC[0][0], g.embO[0][0] = emb, id, sc.obj(id, 0)
						g.nemb[0] = 1
					})
				}
			}
			tbl.Cards = append(tbl.Cards, kop.CardDef{Name: "victim", Types: kop.TCreature, Power: 1, Toughness: 1})
			victim := CardID(len(tbl.Cards) - 1)
			sc := newScenTable(t, tbl, Config{NoElide: true})
			sc.s.g.on = true
			for _, f := range place {
				f(sc)
			}
			v := sc.perm(victim, 0)
			sc.s.npend = 0
			sc.s.leave(sc.k, sc.slot(v), kop.ZoneGraveyard, false)
			var got []string
			for _, p := range sc.s.pend[:sc.s.npend] {
				got = append(got, sc.k.t.Cards[p.card].Name)
			}
			if !slices.Equal(got, c.want) {
				t.Fatalf("queued %v, want %v", got, c.want)
			}
		})
	}
}
