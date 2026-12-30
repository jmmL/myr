package dirac

import (
	"fmt"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

// kcapsTable copies vanilla's table and appends extra cards, returning the
// ids of the appended cards. The copy shares the original's other tables.
func kcapsTable(t *testing.T, extra ...kop.CardDef) (*kop.Table, []CardID) {
	t.Helper()
	tbl := *v.Table
	tbl.Cards = append([]kop.CardDef(nil), v.Table.Cards...)
	first := len(tbl.Cards)
	tbl.Cards = append(tbl.Cards, extra...)
	ids := make([]CardID, len(extra))
	for i := range ids {
		ids[i] = CardID(first + i)
	}
	return &tbl, ids
}

// TestLookWindowHoldsALibrary: a dig over a hundred-card library offers every
// card, whatever its place in the window; the picks go to the hand and the
// rest are ordered to the bottom one by one.
func TestLookWindowHoldsALibrary(t *testing.T) {
	for _, n := range []int{24, 25, 33, 65, MaxDeck} {
		t.Run(fmt.Sprint(n), func(t *testing.T) {
			tbl, ids := kcapsTable(t, kop.CardDef{Name: "Test Dig", Types: kop.TSorcery,
				Abilities: []kop.Ability{{Kind: kop.AbSpell, Prog: []kop.Instr{{
					Op: kop.OpDigEx, Obj: kop.RefController, A: kop.Const(n), B: kop.Const(-2),
					C: int16(kop.ZoneHand)}}}}})
			sc, lib := wideLibScen(t, tbl, n)
			s, k := sc.s, sc.k
			s.ctl = ctlResolve
			s.res = resCtx{e: stackEntry{kind: seSpell, card: ids[0], ctrl: 0}, active: true}
			s.startDig(k, &s.prog(k)[0])
			hand0 := int(s.pl[0].handN)
			opts := func() (cards []Obj) {
				var d Decision
				s.resolveOptions(k, &d)
				for _, a := range d.Options[:d.N] {
					if a.Kind() == AkChoose {
						cards = append(cards, Obj(a.Source()))
					}
				}
				return cards
			}
			if got := opts(); s.res.ask != raGenDig || !slices.Equal(got, lib) {
				t.Fatalf("ask %d offers %d cards, want the whole library (%d)", s.res.ask, len(got), n)
			}
			// take the last card, then every fifth
			take := []Obj{lib[n-1]}
			var rest []Obj
			for i, o := range lib[:n-1] {
				if i%5 == 0 {
					take = append(take, o)
				} else {
					rest = append(rest, o)
				}
			}
			for _, o := range take {
				s.applyResolve(k, MakeAction(AkChoose, TCode(o), 0, 0))
			}
			if got := opts(); !slices.Equal(got, rest) {
				t.Fatalf("after the picks: %v offered, want %v", got, rest)
			}
			s.applyResolve(k, MakeAction(AkDone, 0, 0, 0))
			if got := s.pl[0].hand[hand0:s.pl[0].handN]; !slices.Equal(got, take) {
				t.Fatalf("taken %v, want %v in pick order", got, take)
			}
			if s.res.ask != raGenDigArrange {
				t.Fatalf("ask %d after the take, want the rest's ordering", s.res.ask)
			}
			slices.Reverse(rest)
			for i, o := range rest {
				if got := opts(); len(got) != len(rest)-i {
					t.Fatalf("ordering pick %d: %d cards offered, want %d", i, len(got), len(rest)-i)
				}
				s.applyResolve(k, MakeAction(AkChoose, TCode(o), 0, 0))
			}
			if got := s.pl[0].lib[s.pl[0].libLo:s.pl[0].libHi]; !slices.Equal(got, rest) || s.Stalled() {
				t.Fatalf("library %v, want %v (stall %q)", got, rest, StallName(s.StallReason()))
			}
		})
	}
}

// TestLookWindowEntersPicks: a dig over a hundred cards onto the battlefield
// (Genesis Wave) enters every pick, in pick order, from any place in the
// window, and the rest go to the graveyard in window order.
func TestLookWindowEntersPicks(t *testing.T) {
	tbl, ids := kcapsTable(t, kop.CardDef{Name: "Test Wave", Types: kop.TSorcery,
		Abilities: []kop.Ability{{Kind: kop.AbSpell, Prog: []kop.Instr{{
			Op: kop.OpDigEx, Obj: kop.RefController, A: kop.Const(MaxDeck), B: kop.Const(-2),
			C: int16(kop.ZoneBattlefield) | int16(kop.ZoneGraveyard)<<3}}}}})
	sc, lib := wideLibScen(t, tbl, MaxDeck)
	s, k := sc.s, sc.k
	s.ctl = ctlResolve
	s.res = resCtx{e: stackEntry{kind: seSpell, card: ids[0], ctrl: 0}, active: true}
	s.startDig(k, &s.prog(k)[0])
	var take, rest []Obj
	for i := MaxDeck - 1; i >= 0; i-- {
		if i%2 == 0 {
			take = append(take, lib[i])
		}
	}
	for i, o := range lib {
		if i%2 != 0 {
			rest = append(rest, o)
		}
	}
	for _, o := range take {
		s.applyResolve(k, MakeAction(AkChoose, TCode(o), 0, 0))
	}
	s.applyResolve(k, MakeAction(AkDone, 0, 0, 0))
	last := uint16(0)
	for i, o := range take {
		if s.objs[o].zone != kop.ZoneBattlefield {
			t.Fatalf("pick %d is in zone %d", i, s.objs[o].zone)
		}
		if ts := s.perms[s.objs[o].slot].ts; ts < last {
			t.Fatalf("pick %d entered at %d, after a later pick (%d)", i, ts, last)
		} else {
			last = ts
		}
	}
	if got := s.pl[0].grave[:s.pl[0].graveN]; !slices.Equal(got[:min(len(got), len(rest))], rest) || s.pl[0].libLen() != 0 || s.Stalled() {
		t.Fatalf("graveyard %v, want %v (library %d, stall %q)", got, rest, s.pl[0].libLen(), StallName(s.StallReason()))
	}
}

// TestLookPickMaskIsPerCard: every look slot of a full window has its own pick bit.
func TestLookPickMaskIsPerCard(t *testing.T) {
	sc := newScen(t, Config{NoElide: true})
	s := sc.s
	s.g.nlook = maxLook
	for i := 0; i < maxLook; i++ {
		s.resArm().lookM = slotMask{}
		s.resArm().lookM.set(Slot(i))
		for j := 0; j < maxLook; j++ {
			if s.lookPicked(j) != (i == j) || s.lookPickedAfter(j) != (i > j) {
				t.Fatalf("pick %d: slot %d picked %v, after %v", i, j, s.lookPicked(j), s.lookPickedAfter(j))
			}
		}
	}
}

// TestMayPlayPermissionsFitSixteen: 16 play-from-exile permissions fit
// (two resolutions of 12 then 4 remembered cards); a 17th stalls with
// StallMayPlay (value_validagg.go mayPlayRemembered).
func TestMayPlayPermissionsFitSixteen(t *testing.T) {
	sc := newScen(t, Config{NoElide: true})
	exiled := make([]Obj, 17)
	for i := range exiled {
		exiled[i] = sc.obj(v.GrizzlyBears, 0)
		sc.s.place(exiled[i], kop.ZoneExile, false)
	}
	remember := func(objs []Obj) {
		copy(sc.s.g.rem[:], objs)
		sc.s.g.nrem = uint8(len(objs))
		in := kop.Instr{Op: kop.OpMayPlay, C: int16(kop.ZoneExile), B: kop.Const(0)}
		sc.s.mayPlayRemembered(sc.k, &in, 0)
	}
	remember(exiled[:12])
	if n := sc.s.g.nmay; n != 12 || sc.s.Stalled() {
		t.Fatalf("12 permissions: %d, stalled %v", n, sc.s.Stalled())
	}
	remember(exiled[12:16])
	if n := sc.s.g.nmay; n != 16 || sc.s.Stalled() {
		t.Fatalf("16 permissions: %d, stalled %v", n, sc.s.Stalled())
	}
	remember(exiled[16:])
	if got := sc.s.StallReason(); got != StallMayPlay {
		t.Fatalf("17th permission: stall %q, want mayplay", StallName(got))
	}
}

// TestTapPowerPicksPastTwentyFour: a CostTapPower cost with 24 picks made
// goes on asking while another candidate is left (an artifact crewed with more
// than 24 Eldrazi Spawns), and ends when none is (kw_crewsaddle.go
// tapPowerOptions).
func TestTapPowerPicksPastTwentyFour(t *testing.T) {
	build := func(t *testing.T, n int) *scen {
		t.Helper()
		tbl, ids := kcapsTable(t, kop.CardDef{Name: "Test Crew", Types: kop.TArtifact,
			Abilities: []kop.Ability{{Kind: kop.AbActivated, Cost: kop.Cost{Flags: kop.CostTapPower, N: 25}}}})
		sc := newScenTable(t, tbl, Config{NoElide: true})
		src := sc.perm(ids[0], 0)
		sc.s.perms[sc.slot(src)].flags |= pfTapped
		bears := make([]Obj, n)
		for i := range bears {
			bears[i] = sc.perm(v.GrizzlyBears, 0)
		}
		s := sc.s
		s.bld().e = stackEntry{kind: seAbility, card: ids[0], ab: 0, ctrl: 0, obj: src, srcVer: s.objs[src].ver}
		for i := 0; i < 24 && i < n; i++ {
			s.bld().picks[i], s.bld().pickKs[i] = bears[i], pkTapX
		}
		s.bld().pickN = 24
		s.ctl = ctlBuild // a live build: picked() reads arm B's picks only then
		var d Decision
		s.tapPowerOptions(sc.k, &d)
		return sc
	}
	for _, n := range []int{24, 25, 60} {
		sc := build(t, n)
		if sc.s.Stalled() {
			t.Fatalf("%d candidates: stalled %q", n, StallName(sc.s.StallReason()))
		}
		var d Decision
		if asked := sc.s.tapPowerOptions(sc.k, &d); asked != (n > 24) {
			t.Fatalf("%d candidates, 24 picked: asked %v", n, asked)
		} else if asked && int(d.N) != n-24+1 { // each one left, and Done
			t.Fatalf("%d candidates, 24 picked: %d options, want %d", n, d.N, n-24+1)
		}
	}
}

// TestLayerWalkCollectsTwentyFour: the layer walk collects 24 override
// statics on one slot; a 25th stalls with StallBoard (static_layerwalk.go
// lfxCollect, maxLfx doubled by kcaps2x).
func TestLayerWalkCollectsTwentyFour(t *testing.T) {
	build := func(t *testing.T, n int) *scen {
		t.Helper()
		tbl := *v.Table
		tbl.Cards = append([]kop.CardDef(nil), v.Table.Cards...)
		tbl.Exprs = make([]kop.Expr, 1) // force the generated path (Exprs[0] is unused)
		tbl.Overrides = append([]kop.Override(nil), v.Table.Overrides...)
		tbl.Overrides = append(tbl.Overrides, kop.Override{HasPT: true, SetP: 3, SetT: 3})
		ov := uint16(len(tbl.Overrides))
		tbl.Cards = append(tbl.Cards, kop.CardDef{Name: "Test Lord", Types: kop.TCreature, Power: 1, Toughness: 1,
			Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatOverride, Override: ov}}}})
		lord := CardID(len(tbl.Cards) - 1)
		sc := newScenTable(t, &tbl, Config{NoElide: true})
		target := sc.perm(v.GrizzlyBears, 0)
		for i := 0; i < n; i++ {
			sc.perm(lord, 0)
		}
		sc.s.g.stalled = 0
		var fx [maxLfx]lfx
		if got := sc.s.lfxCollect(sc.k, sc.slot(target), &fx); got != 24 {
			t.Fatalf("%d sources: collected %d, want 24", n, got)
		}
		return sc
	}
	if sc := build(t, 24); sc.s.Stalled() {
		t.Fatalf("24 sources: stalled %q", StallName(sc.s.StallReason()))
	}
	sc := build(t, 25)
	if got := sc.s.StallReason(); got != StallBoard {
		t.Fatalf("25 sources: stall %q, want board", StallName(got))
	}
}

// TestXTapPicksStopAtTheXAsk: a tap may pay one generic of an announced X, and
// the X ask goes to maxXAsk, so a pick past that many could never be announced:
// the build stops loudly there. One pick fewer still asks, and a board of
// exactly maxXAsk candidates ends its picks without a stop.
func TestXTapPicksStopAtTheXAsk(t *testing.T) {
	x := kop.ManaCost{X: 1}
	defs := map[string]kop.CardDef{
		"convoke": {Name: "Test Chord", Types: kop.TSorcery, Cost: x, Convoke: true},
		"waterbend": {Name: "Test Bender", Types: kop.TArtifact,
			Abilities: []kop.Ability{{Kind: kop.AbActivated, Cost: kop.Cost{Flags: kop.CostWaterbend, Mana: x}}}},
	}
	for name, def := range defs {
		for _, tc := range []struct {
			cands, picked int
			ask, stall    bool
		}{{61, 59, true, false}, {60, 60, false, false}, {61, 60, false, true}} {
			tbl, ids := kcapsTable(t, def)
			sc := newScenTable(t, tbl, Config{NoElide: true})
			s := sc.s
			e := stackEntry{card: ids[0], ctrl: 0}
			if name == "convoke" {
				e.kind, e.obj = seSpell, sc.hand(ids[0], 0)
			} else {
				e.kind, e.obj = seAbility, sc.perm(ids[0], 0)
				s.perms[sc.slot(e.obj)].flags |= pfTapped
				e.srcVer = s.objs[e.obj].ver
			}
			bears := make([]Obj, tc.cands)
			for i := range bears {
				bears[i] = sc.perm(v.GrizzlyBears, 0)
			}
			sc.k.gen = &genPrep{anyConvoke: true, anyWaterbend: true, flags: make([]uint32, len(tbl.Cards))}
			s.bld().e = e
			kind := convokePickMask | 5 // one generic
			if name == "waterbend" {
				kind = pkWaterbend
			}
			for i := 0; i < tc.picked; i++ {
				s.bld().picks[i], s.bld().pickKs[i] = bears[i], kind
			}
			s.bld().pickN = uint8(tc.picked)
			s.ctl = ctlBuild
			var d Decision
			var ask bool
			if name == "convoke" {
				ask = s.convokeOptions(sc.k, &d)
			} else {
				ask = s.waterbendOptions(sc.k, &d)
			}
			if ask != tc.ask || s.Stalled() != tc.stall {
				t.Errorf("%s, %d candidates, %d picked: asked %v, stalled %v (%s); want %v, %v",
					name, tc.cands, tc.picked, ask, s.Stalled(), StallName(s.StallReason()), tc.ask, tc.stall)
			}
		}
	}
}
