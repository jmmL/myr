package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

// TestElectedTapPaysOnce: "{2}, Tap an untapped creature you control" with two
// tap-another sources (Springleaf Drum's shape), three creatures and an elected
// creature. The payment asks each source's tap in turn; the creature elected for the
// cost is never among the options, since one creature can't be tapped twice (CR
// 601.2h, 602.2b), and the activation finishes with every cost paid.
func TestElectedTapPaysOnce(t *testing.T) {
	_, f, _ := newModeTable()
	tbl, _, ids := newModeTable(
		kop.CardDef{Name: "Test Drum", Types: kop.TArtifact, Abilities: []kop.Ability{
			{Kind: kop.AbMana, Cost: kop.Cost{Flags: kop.CostTap | kop.CostTapX, N: 1, Filter: f}, ManaColors: kop.ColAny, ManaN: 1}}},
		kop.CardDef{Name: "Test Engine", Types: kop.TEnchantment, Abilities: []kop.Ability{
			{Kind: kop.AbActivated, Cost: kop.Cost{Flags: kop.CostTapX, N: 1, Filter: f, Mana: kop.ManaCost{Generic: 2}},
				Prog: []kop.Instr{{Op: kop.OpGainLife, Obj: kop.RefController, A: kop.Const(1)}}}}},
		kop.CardDef{Name: "Test Dork", Types: kop.TCreature, Power: 1, Toughness: 1, Abilities: []kop.Ability{
			{Kind: kop.AbMana, Cost: kop.Cost{Flags: kop.CostTap}, ManaColors: kop.ColG, ManaN: 1}}},
	)
	drumID, engineID, dorkID := ids[0], ids[1], ids[2]
	cfg := LockstepConfig(SurfaceFull)
	cfg.NoElide = true
	sc := newScenTable(t, tbl, cfg)
	drums := []Obj{sc.perm(drumID, 0)}
	dork := sc.perm(dorkID, 0)
	for i := 0; i < 3; i++ {
		sc.perm(v.GrizzlyBears, 0)
	}
	drums = append(drums, sc.perm(drumID, 0))
	sc.perm(v.Mountain, 0)
	eng := sc.perm(engineID, 0)

	pick := func(d Decision, o Obj) bool {
		for _, a := range d.Options[:d.N] {
			if a.Kind() == AkChoose && Obj(a.Source()) == o {
				sc.s.Apply(a)
				return true
			}
		}
		return false
	}
	d := sc.s.Step()
	var act Action
	for _, a := range d.Options[:d.N] {
		if a.Kind() == AkActivate && Obj(a.Source()) == eng {
			act = a
		}
	}
	if act == 0 {
		t.Fatal("precondition: the engine's ability is not offered")
	}
	sc.s.Apply(act)
	if d = sc.s.Step(); !pick(d, dork) {
		t.Fatalf("precondition: %+v does not offer the Dork for the tap cost", d.Options[:d.N])
	}
	picks := 0
	for i := 0; i < 20; i++ {
		if d = sc.s.Step(); d.Kind != DkChoose {
			break
		}
		if d.Sub == ChWindowTap {
			picks++
			if pick(d, dork) {
				t.Fatalf("pick %d offers the Dork, already tapped for the ability's own cost", picks)
			}
		}
		sc.s.Apply(d.Options[0])
	}
	if picks != 2 {
		t.Fatalf("%d sources asked which creature to tap, want both", picks)
	}
	n := 0
	for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
		if sc.s.perms[m.first()].flags&pfTapped != 0 {
			n++
		}
	}
	if sc.s.sp != 1 || n != 5 || !sc.tapped(dork) || !sc.tapped(drums[0]) || !sc.tapped(drums[1]) {
		t.Fatalf("stack %d, %d permanents tapped: want the ability on the stack, paid by the Dork, both sources and two other creatures", sc.s.sp, n)
	}
}
