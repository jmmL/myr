package oracle

import (
	"encoding/json"
	"path/filepath"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// stepGame plays a recorded MH3 game with c armed as StepCheck arms it.
func stepGame(t *testing.T, c *stepCheck) *Divergence {
	t.Helper()
	reg := synthReg(t)
	r, err := ReadRepro(filepath.Join("testdata", "repro", "mh3_everything_counter_makes_an_angel.repro.json"))
	if err != nil {
		t.Fatal(err)
	}
	set := reproSet(t, r.Pool, r)
	m, err := r.Matchup(reg)
	if err != nil {
		t.Fatal(err)
	}
	tbl, _, _, err := set.Matchup(ReproEntries(reg, set, r.Cards[0]), ReproEntries(reg, set, r.Cards[1]))
	if err != nil {
		t.Fatal(err)
	}
	rc := r.RunConfig()
	rc.MaxDecisions = len(r.Actions) + 1
	rc, pol := c.arm(rc, &ScriptPolicy{Actions: r.Actions}, 1)
	side, err := SetSide(set, tbl, rc.Config)(m, r.Seed)
	if err != nil {
		t.Fatal(err)
	}
	return Lockstep(m, r.Seed, side, pol, rc).Div
}

// TestStepCheck: a recorded game is clean, and a copy that differs from its game
// is reported.
func TestStepCheck(t *testing.T) {
	t.Parallel()
	var st StepStats
	if dv := stepGame(t, &stepCheck{st: &st}); dv != nil {
		t.Fatalf("%+v", *dv)
	}
	if st.Positions == 0 || st.Copies < 2 || st.Beside < 40 || st.Moves == 0 {
		t.Fatalf("the game checks too little: %+v", st.StepCounts)
	}
	// The copy is a decision ahead of its game.
	dv := stepGame(t, &stepCheck{st: &StepStats{}, spoil: func(r *realSide) {
		if r.d.Kind == dirac.DkPriority {
			r.s.Apply(r.d.Options[r.d.N-1])
			r.Step()
		}
	}})
	if dv == nil || dv.Field != "copy" {
		t.Errorf("a copy that differs is reported as %+v", dv)
	}
}

// TestStepCheckBrokenRules plants each kind of forbidden position.
func TestStepCheckBrokenRules(t *testing.T) {
	t.Parallel()
	seen := map[string]bool{}
	first := func(p *Projection, ok func(*CardProj) bool) *CardProj {
		for i := range p.Cards[:p.NInst] {
			if ok(&p.Cards[i]) {
				return &p.Cards[i]
			}
		}
		return nil
	}
	in := func(z uint8) func(*CardProj) bool { return func(x *CardProj) bool { return x.Zone == z } }
	creature := func(x *CardProj) bool { return x.Zone == ZoneBattlefield && x.Toughness > 0 }
	faults := map[string]func(*Projection) bool{
		"in no zone": func(p *Projection) bool {
			x := first(p, in(ZoneHand))
			return x != nil && put(&x.Zone, uint8(ZoneCeased))
		},
		"counted as":     func(p *Projection) bool { p.LibCount[0]++; return true },
		"at 0 life":      func(p *Projection) bool { p.Life[1] = 0; return true },
		"mana pool":      func(p *Projection) bool { p.Pool[0][2] = -1; return true },
		"a token, is in": func(p *Projection) bool { x := first(p, in(ZoneHand)); return x != nil && put(&x.Flags, FToken) },
		"with toughness": func(p *Projection) bool { x := first(p, creature); return x != nil && put(&x.Toughness, 0) },
		"704.5g":         func(p *Projection) bool { x := first(p, creature); return x != nil && put(&x.Damage, 99) },
		"cards of a deck": func(p *Projection) bool { // a card made from nothing
			x := first(p, func(x *CardProj) bool { return x.Flags&FToken != 0 && x.Zone == ZoneBattlefield })
			return x != nil && put(&x.Flags, x.Flags&^FToken) && put(&x.Card, 0)
		},
		"shares its place": func(p *Projection) bool {
			x := first(p, in(ZoneLibrary))
			y := first(p, func(y *CardProj) bool { return y.Zone == ZoneLibrary && y != x && x != nil && y.Owner == x.Owner })
			return y != nil && put(&y.Pos, x.Pos)
		},
		"still in combat": func(p *Projection) bool {
			x := first(p, creature)
			return x != nil && p.Step == 3 && put(&x.Flags, x.Flags|FAttacking)
		},
	}
	var c *stepCheck
	c = &stepCheck{st: &StepStats{}, spoil: func(r *realSide) {
		if r.d.Kind != dirac.DkPriority {
			return
		}
		for want, plant := range faults {
			var p Projection
			r.Project(&p)
			if plant(&p) {
				if why := c.brokenRule(&p, r); !strings.Contains(why, want) {
					t.Errorf("planted %q, reported %q", want, why)
				}
				seen[want] = true
			}
		}
	}}
	if dv := stepGame(t, c); dv != nil {
		t.Fatalf("%+v", *dv)
	}
	for want := range faults {
		if !seen[want] {
			t.Errorf("the game never let %q be planted", want)
		}
	}
}

func put[T any](x *T, v T) bool { *x = v; return true }

// TestStepCheckLegendsAndHosts: a legend is told by the name it has now, and an
// Aura or Equipment by what it may be attached to.
func TestStepCheckLegendsAndHosts(t *testing.T) {
	t.Parallel()
	c := &Corpus{Reg: synthReg(t)}
	r, err := c.payPosition(&PayProbe{Card: "Six", Setup: json.RawMessage(
		`{"p0":{"hand":["Dog Umbra","Imprisoned in the Moon"],"battlefield":["Six","Nadu, Winged Wisdom","Forest","Savannah Lions","Meteoric Mace","Herald of Eternal Dawn"]},"p1":{}}`)},
		func([]string) (cardset.Set, error) { return cardsettest.Set(t, "fdnblbmh3"), nil })
	if err != nil {
		t.Fatal(err)
	}
	var p Projection
	r.Project(&p)
	at := map[string]int{}
	for i := range p.Cards[:p.NInst] {
		if p.Cards[i].Zone == ZoneBattlefield || p.Cards[i].Zone == ZoneHand {
			at[r.gname[r.kp.Objs[i].Card]] = i
		}
	}
	moon := at["Imprisoned in the Moon"]
	six, nadu, forest, lions, umbra, sword := at["Six"], at["Nadu, Winged Wisdom"], at["Forest"], at["Savannah Lions"], at["Dog Umbra"], at["Meteoric Mace"]
	for _, x := range []struct {
		name, want string
		plant      func(*Projection)
	}{
		{"as it is", "", func(*Projection) {}},
		{"two legends printed alike", "", func(p *Projection) { p.Cards[six].NameHash = p.Cards[nadu].NameHash }},
		{"a copy of a legend printed otherwise", "704.5j", func(*Projection) { r.kp.Objs[six].Card = r.kp.Objs[nadu].Card }},
		{"an Aura on a land", "704.5m", func(p *Projection) { p.Cards[umbra].AttachedTo = Ref(forest) }},
		{"an Aura for a creature, land or planeswalker on a land", "", func(p *Projection) {
			m := &p.Cards[moon]
			m.Zone, m.Chars.Types, m.AttachedTo = ZoneBattlefield, uint16(kop.TEnchantment|kop.TAura), Ref(forest)
			p.HandCount[0]--
		}},
		{"Equipment on a land", "704.5n", func(p *Projection) { p.Cards[sword].AttachedTo = Ref(forest) }},
		{"Equipment on a creature", "", func(p *Projection) { p.Cards[sword].AttachedTo = Ref(lions) }},
		{"a creature on a land", "704.5p", func(p *Projection) { p.Cards[lions].AttachedTo = Ref(forest) }},
		{"no life under Herald of Eternal Dawn", "", func(p *Projection) { p.Life[0], p.Poison[0] = -3, 12 }},
		{"no life without it", "704.5a", func(p *Projection) { p.Life[1] = -3 }},
	} {
		r.Project(&p)
		// The set-up can't put an Aura on a creature, so the projection does.
		u := &p.Cards[umbra]
		u.Zone, u.Chars.Types, u.AttachedTo = ZoneBattlefield, uint16(kop.TEnchantment|kop.TAura), Ref(lions)
		p.HandCount[0]--
		x.plant(&p)
		if why := (&stepCheck{}).brokenRule(&p, r); x.want == "" && why != "" || !strings.Contains(why, x.want) {
			t.Errorf("%s: reported %q, want %q", x.name, why, x.want)
		}
	}
}
