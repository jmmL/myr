package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Each {B} the kernel offers no life for refuses the table beside K'rrik's
// static, and the same card without a {B}, or without K'rrik, does not.
func TestPayLifeBlackPairGap(t *testing.T) {
	black := func(c kop.ManaCost) kop.ManaCost { c.Pips[kop.B]++; return c }
	red := func(c kop.ManaCost) kop.ManaCost { c.Pips[kop.R]++; return c }
	twobrid := func(col int) kop.ManaCost {
		return kop.ManaCost{Hyb: [5]kop.ColorMask{kop.HybTwobrid}, Tb: uint16(col + 1)}
	}
	pay := func(op kop.Op, kind, pips int16, f kop.FilterID) kop.CardDef {
		in := kop.Instr{Op: op, C: kind, F: f}
		in.B.N = pips
		return kop.CardDef{Abilities: []kop.Ability{{Kind: kop.AbTriggered, Prog: []kop.Instr{in}}}}
	}
	grant := func(kind kop.StaticKind, c kop.ManaCost) kop.CardDef {
		return kop.CardDef{Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kind, GrantCost: c}}}}
	}
	hyb := func(a, b uint8) kop.FilterID {
		f, ok := kop.PayManaF(0, [][2]uint8{{a, b}})
		if !ok {
			t.Fatal("hybrid pip does not pack")
		}
		return f
	}
	k := kop.CardDef{Name: "K", Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatPayLifeBlack}}}}
	z := kop.ManaCost{Generic: 1}
	six := kop.ManaCost{}
	six.Pips[kop.B] = 6
	for _, tc := range []struct {
		name string
		c    kop.CardDef
		want bool
	}{
		{"a {B} spell", kop.CardDef{Cost: black(z)}, false},
		{"suspend {1}{B}", kop.CardDef{Suspend: 2, SuspendCost: black(z)}, true},
		{"suspend {1}{R}", kop.CardDef{Suspend: 2, SuspendCost: red(z)}, false},
		{"plot {1}{B}", kop.CardDef{HasPlot: true, PlotCost: black(z)}, true},
		{"plot {1}{R}", kop.CardDef{HasPlot: true, PlotCost: red(z)}, false},
		{"madness {1}{B}", kop.CardDef{HasMadness: true, MadnessCost: black(z)}, true},
		{"madness {1}{R}", kop.CardDef{HasMadness: true, MadnessCost: red(z)}, false},
		{"miracle {1}{B}", kop.CardDef{MiracleCost: black(z)}, true},
		{"miracle {1}{R}", kop.CardDef{MiracleCost: red(z)}, false},
		{"a madness grant", grant(kop.StatMadnessGrant, z), true},
		{"a miracle grant", grant(kop.StatMiracleGrant, z), true},
		{"a warp grant of {1}{B}", grant(kop.StatWarpGrant, black(z)), true},
		{"a warp grant of {1}{R}", grant(kop.StatWarpGrant, red(z)), false},
		{"morph {1}{B}", kop.CardDef{MorphFamily: kop.MorphMegamorph, MorphCost: black(z)}, true},
		{"morph {1}{R}", kop.CardDef{MorphFamily: kop.MorphMegamorph, MorphCost: red(z)}, false},
		{"manifest", kop.CardDef{Abilities: []kop.Ability{{Prog: []kop.Instr{{Op: kop.OpManifest}}}}}, false},
		{"a Room with a {B} door", kop.CardDef{FaceMode: kop.FaceRoom, Faces: []kop.CardID{3, 2, 0, 0, 0, 0, 0, 0}}, true},
		{"a Room without", kop.CardDef{FaceMode: kop.FaceRoom, Faces: []kop.CardID{3, 3, 0, 0, 0, 0, 0, 0}}, false},
		{"may pay {B}", pay(kop.OpIfPaid, kop.PayMana, 1<<(3*kop.B), 0), false},
		{"may pay {B} after another instruction", kop.CardDef{Abilities: []kop.Ability{{Kind: kop.AbTriggered,
			Prog: []kop.Instr{{Op: kop.OpDraw}, pay(kop.OpIfPaid, kop.PayMana, 1<<(3*kop.B), 0).Abilities[0].Prog[0]}}}}, true},
		{"unless {B}", pay(kop.OpUnlessPaid, kop.PayMana, 1<<(3*kop.B), 0), true},
		{"may pay {R}", pay(kop.OpIfPaid, kop.PayMana, 1<<(3*kop.R), 0), false},
		{"may pay {W/B}", pay(kop.OpIfPaid, kop.PayMana, 0, hyb(0, 2)), false},
		{"may pay {G/W}", pay(kop.OpIfPaid, kop.PayMana, 0, hyb(4, 0)), false},
		{"a mana ability costing {B}", kop.CardDef{Abilities: []kop.Ability{{Kind: kop.AbMana, Cost: kop.Cost{Mana: black(z)}}}}, true},
		{"a mana ability costing {1}", kop.CardDef{Abilities: []kop.Ability{{Kind: kop.AbMana, Cost: kop.Cost{Mana: z}}}}, false},
		{"{2/B}", kop.CardDef{Cost: twobrid(kop.B)}, true},
		{"{2/R}", kop.CardDef{Cost: twobrid(kop.R)}, false},
		{"{B} six times", kop.CardDef{Cost: six}, true},
	} {
		tb := &kop.Table{Cards: []kop.CardDef{k, tc.c, {Cost: black(z)}, {Cost: red(z)}}}
		if got := payLifeBlackPairOn(tb); got != tc.want {
			t.Errorf("%s beside K'rrik: refused %v, want %v", tc.name, got, tc.want)
		}
		tb.Cards[0] = kop.CardDef{Name: "Plain"}
		if payLifeBlackPairOn(tb) {
			t.Errorf("%s without K'rrik: refused", tc.name)
		}
	}
}

// The MH3 cards that ask for {B} beyond a cast or an activation play beside
// K'rrik: extort, and a manifested card's turn-up. A keyword cost the kernel
// offers no life for still refuses the matchup by name.
func TestPayLifeBlackPairMatchups(t *testing.T) {
	const krrik = "K'rrik, Son of Yawgmoth"
	play := func(b string) error {
		tb, _, _, err := cardsettest.Set(t, "fdnblbmh3").Matchup([]cardset.Entry{{Name: krrik, Count: 1}, {Name: "Swamp", Count: 39}}, []cardset.Entry{{Name: b, Count: 1}, {Name: "Swamp", Count: 39}})
		if err == nil {
			ReleaseTable(tb)
		}
		return err
	}
	for _, c := range []string{"Guardian of the Forgotten", "Kozilek, the Broken Reality", "Sorin of House Markov"} {
		if err := play(c); err != nil {
			t.Errorf("K'rrik beside %s: %v", c, err)
		}
	}
	tb := &kop.Table{Cards: []kop.CardDef{
		{Name: krrik, Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatPayLifeBlack}}}},
		{Name: "M", HasMadness: true, MadnessCost: kop.ManaCost{Pips: [kop.NumManaKinds]uint8{kop.B: 1}}}}}
	if !payLifeBlackPairOn(tb) {
		t.Error("madness {B} beside K'rrik is not refused")
	}
}
