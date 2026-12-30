package rules

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/state"
)

// elsewhereModes is the evoked, emerged and bestowed options offered for a card of the
// named zone, from a floating pool, beside perm on the battlefield.
func elsewhereModes(t *testing.T, perm *cards.Card, zone state.Zone, name string) []string {
	t.Helper()
	e := handEngine(t)
	putOnBattlefield(t, e, 0, perm)
	putOnBattlefield(t, e, 0, corpusCard(t, "Serra Angel"))
	o := e.G.AddObject(corpusCard(t, name), 0)
	o.Zone = zone
	cur := slices.Clone(e.G.Zone(zone, 0))
	e.G.SetZone(zone, 0, append([]state.ObjID{o.ID}, cur...)) // the library's top is first
	e.G.Players[0].Pool[state.ManaIndex('U')] = 2
	e.G.Players[0].Pool[state.ManaIndex('C')] = 2
	e.G.Players[0].Pool[state.ManaIndex('W')] = 1
	var got []string
	for _, opt := range e.legalActions(0) {
		if opt.Obj == o.ID && altModeElsewhere(opt.Mode) {
			got = append(got, opt.Mode)
		}
	}
	return got
}

// Evoke and emerge are alternative costs: a permission that lets the card be
// cast offers them, one that waives its mana cost does not (CR 118.9a,
// 702.74a, 702.119a). A bestowed spell is no creature spell, so a permission to cast
// creature spells does not cover it (CR 702.103d).
func TestAltCostsElsewhere(t *testing.T) {
	t.Parallel()
	free, diags := cards.ParseBytes("free_top.txt", []byte("Name:Free Top\nManaCost:1\nTypes:Enchantment\n"+
		"S:Mode$ Continuous | Affected$ Creature.TopLibrary+YouCtrl | AffectedZone$ Library | MayPlay$ True | MayPlayWithoutManaCost$ True | Description$ Cast them free.\n"))
	if len(diags) != 0 {
		t.Fatal(diags)
	}
	anySpell, diags := cards.ParseBytes("any_top.txt", []byte("Name:Any Top\nManaCost:1\nTypes:Enchantment\n"+
		"S:Mode$ Continuous | Affected$ Card.TopLibrary+YouCtrl | AffectedZone$ Library | MayPlay$ True | Description$ Play them.\n"))
	if len(diags) != 0 {
		t.Fatal(diags)
	}
	paying := corpusCard(t, "Eladamri, Korvecdal")
	for _, c := range []struct {
		perm *cards.Card
		card string
		want []string
	}{
		{paying, "Nulldrifter", []string{"evoked"}},
		{paying, "Twisted Riddlekeeper", []string{"emerged"}},
		{anySpell, "Nyxborn Unicorn", []string{"bestowed"}},
		{paying, "Nyxborn Unicorn", nil},
		{free, "Nyxborn Unicorn", nil},
		{free, "Nulldrifter", nil},
		{free, "Twisted Riddlekeeper", nil},
	} {
		if got := elsewhereModes(t, c.perm, state.ZLibrary, c.card); !slices.Equal(got, c.want) {
			t.Errorf("%s beside %s: offered %v, want %v", c.card, c.perm.Faces[0].Name, got, c.want)
		}
	}
}
