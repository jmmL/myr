package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// TestFloatingXManaExileModeBesidePaidGap: Kozilek's Command ({X}{C}{C}) with Rosheen's
// floating {C}{C} (spent only on X costs) and two red sources can announce X = 2, so
// "exile target creature with mana value X or less" has its target. A paid mana ability
// on the board (Arena of Glory's exert) doesn't change that (CR 601.2b, 106.6).
func TestFloatingXManaExileModeBesidePaidGap(t *testing.T) {
	set := cardsettest.Set(t, "fdnblbmh3")
	const cmd = "Kozilek's Command"
	for name, land := range map[string]string{"paid gap": "Arena of Glory", "plain": "Mountain"} {
		sc, src := untappedSeat(t, set, PlayConfig(), untappedOffer{bf: []string{unRosheen, "Mountain", land, "Bark-Knuckle Boxer"}, hand: []string{cmd}, card: cmd})
		a, ok := offeredFor(sc.s.Step(), sc.s.perms[0].obj)
		if !ok {
			t.Fatalf("%s: Rosheen's ability is not offered", name)
		}
		sc.s.Apply(a)
		d := sc.s.Step()
		for d.Kind != DkPriority {
			pick := d.Options[0]
			for i := 0; i < int(d.N); i++ {
				if d.Options[i].Source() != 0 {
					pick = d.Options[i]
				}
			}
			sc.s.Apply(pick)
			d = sc.s.Step()
		}
		if a, ok = offeredFor(d, src); !ok {
			t.Fatalf("%s: %s is not offered", name, cmd)
		}
		sc.s.Apply(a)
		if n := int(sc.s.Step().N); n != 4 {
			t.Errorf("%s: %d modes offered, want 4", name, n)
		}
	}
}
