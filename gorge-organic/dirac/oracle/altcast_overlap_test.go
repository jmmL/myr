package oracle

import (
	"fmt"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/rules"
	"github.com/adams-shaun/gorge/engine/state"
)

// altCastBoard is an exact position of seat 0 in its first main phase: its
// permanents, hand, graveyard, exile and library top. Seat 1 has lands.
type altCastBoard struct {
	name                        string
	bf, hand, grave, exile, lib []string
	energy                      int32
	counters                    map[string]rules.StartCounter // on a permanent, by name
	theirs                      []string                      // seat 1's library top
	first                       string                        // cast or activated, and resolved, before the casts are compared
	// want is every way gorge must offer to cast the card want[0]: the cast
	// mode and AltCostIndex of each ("0/2").
	want []string
}

func altCastMatchup(t *testing.T, b altCastBoard, cfg Config) (*Matchup, SideFactory) {
	t.Helper()
	reg := synthReg(t)
	var deck [2][]string
	var start [2]rules.StartSeat
	add := func(s int, names []string) (at []int) {
		for _, n := range names {
			at = append(at, len(deck[s]))
			deck[s] = append(deck[s], n)
		}
		return at
	}
	start[0].Battlefield = add(0, b.bf)
	start[0].Hand = add(0, b.hand)
	start[0].Graveyard = add(0, b.grave)
	start[0].Exile = add(0, b.exile)
	start[0].Library = add(0, b.lib)
	for i, n := range b.bf {
		if c, ok := b.counters[n]; ok {
			c.Card = start[0].Battlefield[i]
			start[0].Counters = append(start[0].Counters, c)
		}
	}
	if b.energy > 0 {
		start[0].PlayerCounters = []rules.StartPlayerCounter{{Kind: "ENERGY", N: b.energy}}
	}
	start[1].Battlefield = add(1, []string{"Forest", "Island", "Grizzly Bears"})
	start[1].Library = add(1, b.theirs)
	for s := range deck {
		for i := 0; len(deck[s]) < 40; i++ {
			deck[s] = append(deck[s], []string{"Forest", "Island"}[i%2])
		}
	}
	var cs [2][]*cards.Card
	var ents [2][]cardset.Entry
	for s := range deck {
		for _, n := range deck[s] {
			c, ok := reg.Lookup(n)
			if !ok {
				t.Fatalf("%s is not in the corpus", n)
			}
			cs[s] = append(cs[s], c)
			ents[s] = append(ents[s], cardset.Entry{Name: n, Count: 1})
		}
	}
	set := rhysticCaveSet(t, deck)
	tbl, _, _, err := set.Matchup(ents[0], ents[1])
	if err != nil {
		t.Fatal(err)
	}
	m, err := NewMatchup(reg, [2]string{"a", "b"}, cs, 0)
	if err != nil {
		t.Fatal(err)
	}
	m.Start = &rules.StartSpec{Seats: start[:]}
	return m, SetSide(set, tbl, cfg)
}

// altCastRun plays b from its start in lockstep once per cast the first main
// phase offers, and once more declining them all; after its pick a game
// continues at random for a few decisions, each position copied.
func altCastRun(t *testing.T, b altCastBoard, cfg Config) (casts []string, errs []string) {
	t.Helper()
	m0, side := altCastMatchup(t, b, cfg)
	for pick := 0; ; pick++ {
		m := *m0
		seed := uint64(1)
		for ; ; seed++ { // a seed on which seat 0 starts
			g, err := NewGorgeSide(&m, seed, cfg, nil)
			if err != nil {
				t.Fatal(err)
			}
			if g.E.G.Active == 0 {
				break
			}
		}
		k, err := side(&m, seed)
		if err != nil {
			t.Fatal(err)
		}
		done, offered, first := false, 0, b.first
		rnd := RandomPolicy(seed + uint64(pick))
		pol := PolicyFunc(func(c *PickCtx) Canon {
			if done || c.D.Kind != DPriority {
				if c.D.Kind == DPriority && c.D.Player == 0 {
					for _, o := range c.D.Options { // the next casts show which effect is used up
						if (o.Kind() == ActCast || o.Kind() == ActCastKickedAlt) && c.Seq%2 == 0 {
							return o
						}
					}
				}
				return rnd.Pick(c)
			}
			if c.D.Player != 0 || c.G.E.G.Step != state.StepMain1 {
				return Pack(ActPass, RefNone, RefNone, 0) // the board stays as it was laid out
			}
			if first != "" || len(c.G.E.G.Stack) > 0 {
				for _, o := range c.D.Options {
					if first != "" && (o.Kind() == ActCast || o.Kind() == ActActivate) && refCardName(c.G, o.Src()) == first {
						first = ""
						return o
					}
				}
				return Pack(ActPass, RefNone, RefNone, 0)
			}
			done = true
			var opts []Canon
			for _, o := range c.D.Options {
				if o.Kind() == ActCast || o.Kind() == ActCastKickedAlt || o.Kind() == ActCastFace {
					opts = append(opts, o)
				}
			}
			offered = len(opts)
			if pick == 0 {
				for _, o := range opts {
					casts = append(casts, fmt.Sprintf("%s %d/%d", refCardName(c.G, o.Src()), o.Mode()&15, o.Mode()>>4))
				}
			}
			if pick < len(opts) {
				return opts[pick]
			}
			return rnd.Pick(c)
		})
		var cp dirac.State
		var cd dirac.Decision
		check := func(_ *GorgeSide, s Side) *Divergence {
			r := s.(*realSide)
			cp.CopyFrom(&r.s)
			cp.StepInto(&cd)
			if !slices.Equal(cd.Options[:cd.N], r.d.Options[:r.d.N]) || cd.Kind != r.d.Kind || cd.Sub != r.d.Sub {
				return &Divergence{What: "copy", Detail: "a copied position poses another decision"}
			}
			return nil
		}
		res := Lockstep(&m, seed, k, pol, RunConfig{Config: cfg, MaxDecisions: 80, MaxTurns: 3, Check: check})
		CloseSide(k)
		if testing.Verbose() {
			t.Logf("pick %d: %v", pick, actionStrings(res.Actions[:min(24, len(res.Actions))]))
		}
		if d := res.Div; d != nil {
			errs = append(errs, fmt.Sprintf("pick %d: diverged at %d: %s %s %v %s\nref %v\nker %v\nafter %v", pick, d.At, d.What, d.Field, d.Diff, d.Detail, d.RefOptions, d.KerOptions, actionStrings(res.Actions)))
		} else if strings.HasPrefix(res.Stall, KernelStallPrefix) {
			errs = append(errs, fmt.Sprintf("pick %d: %s after %d decisions", pick, res.Stall, res.Decisions))
		}
		if !done {
			t.Fatalf("no main phase of seat 0 reached (%s, %d decisions)", res.Stall, res.Decisions)
		}
		if pick >= offered {
			return casts, errs
		}
	}
}

func rep(n string, k int) []string { return slices.Repeat([]string{n}, k) }

var fiveLands = []string{"Forest", "Island", "Plains", "Swamp", "Mountain"}

// TestAltCastOverlapLockstep: every way to cast a card that two or more effects
// give at once, without paying or for another cost, is offered and played alike
// by both engines, each at its own cost and spending its own effect's turn (CR
// 118.9, 118.9a). The FDN and MH3 boards pair effects of one booster set.
func TestAltCastOverlapLockstep(t *testing.T) {
	c := func(x ...[]string) []string { return slices.Concat(x...) }
	pp, om := []string{"Primal Prayers"}, []string{"Omniscience"}
	foretold := []string{"As Foretold"}
	three := map[string]rules.StartCounter{"As Foretold": {Kind: "TIME", N: 3}}
	five := map[string]rules.StartCounter{"As Foretold": {Kind: "TIME", N: 9}}
	for _, b := range []altCastBoard{
		// Foundations
		{name: "FDN Omniscience+Edict13", bf: c(om, rep("Grizzly Bears", 13), []string{"Swamp"}), hand: []string{"Blasphemous Edict", "Think Twice", "Grizzly Bears", "Burst Lightning"}},
		{name: "FDN Omniscience x2", bf: c(om, om, fiveLands), hand: []string{"Think Twice", "Grizzly Bears", "Burst Lightning"}},
		{name: "FDN Omniscience+Muldrotha", bf: c(om, []string{"Muldrotha, the Gravetide"}, fiveLands), hand: []string{"Grizzly Bears", "Quilled Greatwurm"}, grave: []string{"Grizzly Bears", "Adventuring Gear", "Quilled Greatwurm", "Think Twice", "Gnarlid Colony"}},
		{name: "FDN Muldrotha x2+Greatwurm", bf: c([]string{"Muldrotha, the Gravetide", "Tinybones, Bauble Burglar"}, fiveLands, fiveLands), grave: []string{"Quilled Greatwurm", "Solemn Simulacrum", "Bulk Up"}, counters: map[string]rules.StartCounter{"Tinybones, Bauble Burglar": {Kind: "P1P1", N: 7}}},
		{name: "FDN Omniscience+Zul", bf: c(om, []string{"Zul Ashur, Lich Lord", "Muldrotha, the Gravetide"}, fiveLands), grave: []string{"Diregraf Ghoul"}, hand: []string{"Etali, Primal Storm", "Strongbox Raider"}},
		// MH3
		{name: "MH3 Prayers x2 hand", bf: c(pp, pp, fiveLands), energy: 5, hand: []string{"Endurance", "Grief", "Frogmyr Enforcer", "Nulldrifter", "Glyph Elemental", "Triton Wavebreaker", "Trickster's Elk"}},
		{name: "MH3 Prayers+Flares+evoke", bf: c(pp, fiveLands, []string{"Grizzly Bears"}), energy: 5, hand: []string{"Flare of Cultivation", "Endurance", "Solitude", "Fangs of Kalonia", "Nethergoyf", "Phlage, Titan of Fire's Fury"}},
		{name: "MH3 Prayers+Herigast", bf: c(pp, []string{"Herigast, Erupting Nullkite"}, fiveLands), energy: 5, hand: []string{"Endurance", "Glyph Elemental", "Nethergoyf", "Twisted Riddlekeeper", "Nyxborn Hydra"}},
		{name: "MH3 Prayers+Eladamri", bf: c(pp, []string{"Eladamri, Korvecdal"}, fiveLands), energy: 5, lib: []string{"Triton Wavebreaker", "Endurance"}, hand: []string{"Glyph Elemental"}},
		{name: "MH3 Prayers+2 Eladamri-like", bf: c(pp, pp, []string{"Eladamri, Korvecdal", "Coram, the Undertaker"}, fiveLands), energy: 5, lib: []string{"Endurance"}, grave: []string{"Nethergoyf"}},
		{name: "MH3 Prayers+grave", bf: c(pp, fiveLands, fiveLands), energy: 5, grave: []string{"Detective's Phoenix", "Nethergoyf", "Phlage, Titan of Fire's Fury", "Sevinne's Reclamation", "Deep Analysis", "Molten Gatekeeper"}},
		{name: "MH3 Coram+Laelia", bf: c(pp, []string{"Coram, the Undertaker", "Laelia, the Blade Reforged", "Party Thrasher"}, fiveLands), energy: 5, lib: []string{"Triton Wavebreaker", "Glyph Elemental", "Endurance"}},
		{name: "MH3 Prayers+Amulet/Iteration/Glimpse", bf: c(pp, fiveLands, fiveLands), energy: 5, hand: []string{"Unstable Amulet", "Expressive Iteration", "Glimpse the Impossible", "Wheel of Potential", "Amped Raptor", "Powerbalance"}, lib: []string{"Triton Wavebreaker", "Glyph Elemental", "Endurance", "Nethergoyf"}},
		// two effects in one game, across sets
		{name: "effect: Bloodcaster, Omniscience, Prayers", first: "Marshland Bloodcaster", bf: c([]string{"Marshland Bloodcaster"}, om, pp, []string{"Jodah, Archmage Eternal"}, fiveLands, fiveLands), energy: 3, hand: []string{"Grizzly Bears", "Think Twice", "Fireblast", "Land Grant", "Endurance"}},
		{name: "effect: Bloodcaster, Foretold", first: "Marshland Bloodcaster", bf: c([]string{"Marshland Bloodcaster"}, foretold, fiveLands, fiveLands), counters: three, hand: []string{"Grizzly Bears", "Think Twice", "Fireblast", "Land Grant", "Endurance"}},
		{name: "exile: Glimpse, Prayers, Foretold, Smile", first: "Glimpse the Impossible", bf: c(pp, foretold, []string{"Dragon's Smile"}, fiveLands, fiveLands), counters: three, energy: 3, hand: []string{"Glimpse the Impossible"}, lib: []string{"Grizzly Bears", "Think Twice", "Elvish Mystic"}},
		{name: "exile: Glimpse, Prayers, Weftwalking", first: "Glimpse the Impossible", bf: c(pp, foretold, []string{"Weftwalking"}, fiveLands, fiveLands), counters: three, energy: 3, hand: []string{"Glimpse the Impossible"}, lib: []string{"Grizzly Bears", "Think Twice", "Elvish Mystic"}},
		{name: "exile: Xander's Pact, Prayers, Foretold", first: "Xander's Pact", bf: c(pp, foretold, fiveLands, fiveLands), counters: three, energy: 3, hand: []string{"Xander's Pact"}, theirs: []string{"Grizzly Bears", "Think Twice", "Elvish Mystic"}},
		{name: "exile: Inside Information, Prayers", first: "Inside Information", bf: c(pp, foretold, fiveLands, fiveLands), counters: three, energy: 3, hand: []string{"Inside Information"}, theirs: []string{"Grizzly Bears", "Think Twice", "Elvish Mystic"}},
		{name: "Omniscience, Prayers", want: []string{"Grizzly Bears", "0/0", "0/1", "0/2"}, bf: c(om, pp, fiveLands), energy: 3, hand: []string{"Grizzly Bears", "Endurance", "Think Twice", "Gnarlid Colony", "Voidpouncer", "Wastescape Battlemage"}},
		{name: "Prayers, Omniscience", bf: c(pp, om, fiveLands), energy: 3, hand: []string{"Grizzly Bears", "Endurance", "Think Twice", "Gnarlid Colony", "Voidpouncer", "Wastescape Battlemage"}},
		{name: "Muldrotha, Prayers", want: []string{"Grizzly Bears", "3/0", "3/1"}, bf: c(pp, []string{"Muldrotha, the Gravetide"}, fiveLands), energy: 3, grave: []string{"Grizzly Bears", "Solemn Simulacrum", "Ornithopter", "Gnarlid Colony"}},
		{name: "Foretold, Prayers", bf: c(pp, foretold, fiveLands), counters: three, energy: 3, hand: []string{"Grizzly Bears", "Think Twice", "Voidpouncer"}},
		{name: "Foretold x2", want: []string{"Grizzly Bears", "0/0", "0/1", "0/2"}, bf: c(foretold, foretold, fiveLands), counters: three, hand: []string{"Grizzly Bears", "Grizzly Bears", "Think Twice"}},
		{name: "Foretold, Omniscience", bf: c(om, foretold, fiveLands), counters: three, hand: []string{"Grizzly Bears", "Think Twice", "Burst Lightning"}},
		{name: "Foretold, Muldrotha", want: []string{"Grizzly Bears", "3/0", "3/1"}, bf: c([]string{"Muldrotha, the Gravetide"}, foretold, fiveLands), counters: three, grave: []string{"Grizzly Bears", "Solemn Simulacrum", "Elvish Mystic"}},
		{name: "Omniscience, Dracogenesis", bf: c(om, []string{"Dracogenesis"}, pp), energy: 3, hand: []string{"Dragon Hatchling", "Shivan Dragon", "Grizzly Bears"}},
		{name: "Omniscience, Unraveler", bf: c(om, []string{"Conspiracy Unraveler"}, pp), energy: 3, hand: []string{"Grizzly Bears", "Think Twice"}, grave: []string{"Shivan Dragon", "Shivan Dragon"}},
		{name: "own cost, Foretold", bf: c(foretold, []string{"Mountain", "Mountain", "Forest"}), counters: five, hand: []string{"Fireblast", "Land Grant", "Mogg Salvage", "Flare of Cultivation"}},
		{name: "own cost, Foretold, Omniscience", want: []string{"Fireblast", "0/1", "0/2", "0/3"}, bf: c(om, foretold, []string{"Mountain", "Mountain", "Swamp"}, rep("Grizzly Bears", 13)), counters: five, hand: []string{"Fireblast", "Land Grant", "Blasphemous Edict"}},
		{name: "granted cost, Prayers, Foretold", bf: c([]string{"Jodah, Archmage Eternal"}, pp, foretold, fiveLands), counters: three, energy: 3, hand: []string{"Grizzly Bears", "Think Twice", "Land Grant"}},
		{name: "granted cost, own cost", bf: c([]string{"Jodah, Archmage Eternal", "Fist of Suns"}, fiveLands), hand: []string{"Fireblast", "Land Grant", "Flare of Cultivation"}},
		{name: "library: Citadel, Eladamri", bf: c([]string{"Bolas's Citadel", "Eladamri, Korvecdal"}, fiveLands), lib: []string{"Grizzly Bears"}},
		{name: "library: Citadel, Eladamri, Prayers, Foretold", want: []string{"Grizzly Bears", "3/0", "3/1", "3/2", "3/3"}, bf: c([]string{"Bolas's Citadel", "Eladamri, Korvecdal"}, pp, foretold, fiveLands), counters: three, energy: 3, lib: []string{"Grizzly Bears"}},
		{name: "library: Citadel, Prayers", bf: c([]string{"Bolas's Citadel"}, pp, fiveLands), energy: 3, lib: []string{"Grizzly Bears", "Elvish Mystic"}},
		{name: "library: Citadel x2", bf: c([]string{"Bolas's Citadel", "Bolas's Citadel"}, fiveLands), lib: []string{"Grizzly Bears"}},
		{name: "Weftwalking, Omniscience, Prayers", bf: c([]string{"Weftwalking"}, om, pp, fiveLands), energy: 3, hand: []string{"Grizzly Bears", "Elvish Mystic"}},
		{name: "library: Weftwalking, Citadel, Eladamri, Foretold", want: []string{"Grizzly Bears", "3/0", "3/1", "3/2"}, bf: c([]string{"Weftwalking", "Bolas's Citadel", "Eladamri, Korvecdal"}, foretold, fiveLands), counters: three, lib: []string{"Grizzly Bears", "Elvish Mystic"}},
		{name: "Weftwalking, Muldrotha, Prayers", bf: c([]string{"Weftwalking", "Muldrotha, the Gravetide"}, pp, fiveLands), energy: 3, grave: []string{"Grizzly Bears", "Elvish Mystic"}},
		{name: "Vision, Omniscience", want: []string{"Think Twice", "0/0", "0/1", "0/2"}, bf: c([]string{"Vision, Spectral Synthezoid"}, om, fiveLands), hand: []string{"Think Twice", "Think Twice", "Glorious Anthem"}},
		{name: "Vision, own cost, Foretold", bf: c([]string{"Vision, Spectral Synthezoid"}, foretold, []string{"Mountain", "Mountain", "Mountain", "Mountain"}), counters: five, hand: []string{"Fireblast", "Fireblast", "Land Grant"}},
		{name: "Weftwalking, Eladamri, Foretold", bf: c([]string{"Weftwalking", "Eladamri, Korvecdal"}, foretold, pp, fiveLands), counters: three, energy: 3, lib: []string{"Grizzly Bears", "Elvish Mystic"}},
		{name: "Demon, Nissa, Muldrotha", bf: c([]string{"Demon of Fate's Design", "Nissa, Worldsoul Speaker", "Muldrotha, the Gravetide"}, om, fiveLands), energy: 8, hand: []string{"Glorious Anthem", "Grizzly Bears"}, grave: []string{"Glorious Anthem"}},
	} {
		t.Run(b.name, func(t *testing.T) {
			t.Parallel()
			casts, errs := altCastRun(t, b, Config{})
			_, auto := altCastRun(t, b, Config{GorgeAutopaySurface: true})
			errs = append(errs, auto...)
			t.Log(casts)
			if len(b.want) > 0 {
				var got []string
				for _, a := range casts {
					if w, ok := strings.CutPrefix(a, b.want[0]+" "); ok {
						got = append(got, w)
					}
				}
				slices.Sort(got)
				if got = slices.Compact(got); !slices.Equal(got, b.want[1:]) {
					t.Errorf("casts of %s: %v, want %v", b.want[0], got, b.want[1:])
				}
			}
			for _, e := range errs {
				t.Error(e)
			}
		})
	}
}
