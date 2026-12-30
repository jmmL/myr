package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Unit tests of the 24 Dec engine review's faults, each on the smallest board
// that shows it.

// staleBuild leaves in the idle scratch what a build of o's first ability,
// its source held out of the payment, would.
func staleBuild(sc *scen, o Obj, ab uint8) {
	*sc.s.bld() = build{holdSelf: true}
	e := &sc.s.bld().e
	e.kind, e.obj, e.card, e.ab, e.srcVer = seAbility, o, sc.s.objs[o].card, ab, sc.s.objs[o].ver
}

// TestCensusIgnoresIdleBuild: at priority no source is held out of the mana
// census or the planner's order, whatever build.holdSelf's byte says there.
func TestCensusIgnoresIdleBuild(t *testing.T) {
	deck := []cardset.Entry{{Name: "Forest", Count: 20}}
	tbl, da, _, err := cardsettest.Set(t, "fdn").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	sc := newScenTableLib(t, tbl, da[0], Config{NoElide: true})
	first := sc.perm(da[0], 0)
	sc.perm(da[0], 0)
	staleBuild(sc, first, 0)
	var av avail
	sc.s.availFor(sc.k, 0, &av)
	if av.total != 2 {
		t.Errorf("two Forests make %d mana", av.total)
	}
	var pk planner
	if _, n, _ := sc.s.planOrder(sc.k, 0, &pk, NoObj); n != 2 {
		t.Errorf("the planner sees %d of two Forests", n)
	}
	sc.s.ctl = ctlBuild // in a build the source is held out
	sc.s.availFor(sc.k, 0, &av)
	if av.total != 1 {
		t.Errorf("a build that holds one of two Forests out counts %d mana", av.total)
	}
}

// TestFilterWindowIgnoresIdleBuild: at priority the filter window uses every
// filter, whatever source build.e names there.
func TestFilterWindowIgnoresIdleBuild(t *testing.T) {
	var face kop.ManaCost
	face.Pips[kop.W] = 1
	sc, sig := signetScen(t, [kop.NumManaKinds]uint8{kop.G: 1})
	ab := slices.IndexFunc(sc.k.t.Cards[sc.s.objs[sig].card].Abilities, func(a kop.Ability) bool { return a.Cost.Flags&kop.CostTap != 0 })
	staleBuild(sc, sig, uint8(ab))
	sc.s.bld().holdSelf = false
	var av avail
	sc.s.availFor(sc.k, 0, &av)
	if !sc.s.faceReachable(sc.k, 0, &av, &face, 0) {
		t.Error("{G} through the Signet does not reach {W}")
	}
	cost := kop.ManaCost{X: 1}
	cost.Pips[kop.W] = 1
	if x := sc.s.filtMaxX(sc.k, 0, &cost, &av, false); x != 1 {
		t.Errorf("{G} through the Signet pays {X}{W} up to X = %d, want 1", x)
	}
	sc.s.ctl = ctlBuild // the Signet's own {T} is the cost being paid
	if sc.s.faceReachable(sc.k, 0, &av, &face, 0) {
		t.Error("a source tapped for its own cost made mana for it")
	}
}

// TestDelveCreditIsOneCards: a delve card's graveyard credit prices no other
// card's twobrid pips: not a later walk's (the flashback cast beside a delve
// card in hand), and not the caller's after a retrace or a command-zone walk.
func TestDelveCreditIsOneCards(t *testing.T) {
	_, id, base := twobridScen(t, "Spectral Procession", "Karn, Gilded Guardian")
	proc, delver := id["Spectral Procession"], id["Karn, Gilded Guardian"]
	tbl := *base // the cards are mutated on a private copy of the table
	tbl.Cards = slices.Clone(base.Cards)
	tbl.Cards[delver].Delve = true
	tbl.Cards[proc].Keywords |= kop.KwFlashback
	tbl.Cards[proc].AltCost = tbl.Cards[proc].Cost // flashback {2/W}{2/W}{2/W}
	for _, held := range []bool{false, true} {
		sc := newScenTableLib(t, &tbl, id["Plains"], Config{NoElide: true})
		sc.perm(id["Plains"], 0) // one land for three pips
		sc.grave(id["Plains"], 0, 6)
		spell := sc.grave(proc, 0, 1)[0]
		if held {
			sc.hand(delver, 0)
		}
		if casts := sc.castOptions(spell); len(casts) != 0 {
			t.Errorf("delve card in hand %v: a three-pip flashback offered with one land: %v", held, casts)
		}
	}
	tbl.Cards[delver].Retrace = true
	sc := newScenTableLib(t, &tbl, id["Plains"], Config{NoElide: true})
	sc.grave(delver, 0, 1)
	sc.s.pl[0].cmd = sc.obj(delver, 0)
	sc.s.objs[sc.s.pl[0].cmd].zone = kop.ZoneCommand
	var d Decision
	var av avail
	sc.s.offerRetraceCasts(sc.k, &d, 0, true, &av)
	if av.delve != 0 {
		t.Errorf("the retrace walk leaves a delve credit of %d", av.delve)
	}
	av.delve = 0
	sc.s.offerCommanderSlot(sc.k, &d, 0, &av, sc.s.pl[0].cmd)
	if av.delve != 0 {
		t.Errorf("the command-zone walk leaves a delve credit of %d", av.delve)
	}
}

// TestDealHiddenShortPool: a pool shorter than the hand deals what it has.
func TestDealHiddenShortPool(t *testing.T) {
	deck := []cardset.Entry{{Name: "Forest", Count: 20}, {Name: "Plains", Count: 20}}
	tbl, da, _, err := cardsettest.Set(t, "fdn").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	forest, plains := da[0], da[len(da)-1]
	sc := newScenTableLib(t, tbl, forest, Config{NoElide: true})
	h := []Obj{sc.hand(forest, 1), sc.hand(forest, 1), sc.hand(forest, 1)}
	r := NewRand(1, 2)
	sc.s.DealHidden(1, &r, []CardID{plains})
	if sc.s.objs[h[0]].card != plains || sc.s.objs[h[1]].card != forest {
		t.Errorf("hand after a one-card deal: %d %d", sc.s.objs[h[0]].card, sc.s.objs[h[1]].card)
	}
}

// tySourceScen has a Grizzly-sized creature beside one static permanent, which is
// a Harbinger of the Seas (it changes types) or an Anthem of Champions (it does not).
func tySourceScen(t *testing.T) (id map[string]CardID, board func(static string) (*scen, Slot, Slot)) {
	t.Helper()
	deck := []cardset.Entry{{Name: "Harbinger of the Seas", Count: 4}, {Name: "Anthem of Champions", Count: 4}, {Name: "Urza's Cave", Count: 4}, {Name: "Forest", Count: 20}}
	tbl, da, _, err := cardsettest.Set(t, "fdnblbmh3").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id = map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	return id, func(static string) (*scen, Slot, Slot) {
		sc := newScenTableLib(t, tbl, id["Forest"], Config{NoElide: true})
		cave := sc.slot(sc.perm(id["Urza's Cave"], 0))
		src := sc.slot(sc.perm(id[static], 0))
		sc.s.refreshTy(sc.k)
		if !sc.k.tyCache || !sc.s.statM.has(src) {
			t.Fatalf("precondition: a types cache (%v) and %s a static in force (%v)", sc.k.tyCache, static, sc.s.statM.has(src))
		}
		return sc, cave, src
	}
}

// wantTySources asks for a type and fails unless the types cache then knows the
// type sources in force.
func wantTySources(t *testing.T, sc *scen, ask Slot) {
	t.Helper()
	sc.s.typesGen(sc.k, ask)
	var now tyCache
	sc.s.tySrcs(sc.k, &now)
	if m := &sc.s.pool.tyc; m.srcM != now.srcM || m.exM != now.exM {
		t.Errorf("the cache's type sources are %v, those in force %v", m.srcM, now.srcM)
	}
}

// TestTySourcesAfterCopy: a State overwritten with a position whose static
// permanent is another card in the same slot takes the type sources again.
func TestTySourcesAfterCopy(t *testing.T) {
	_, board := tySourceScen(t)
	for _, c := range [][2]string{{"Anthem of Champions", "Harbinger of the Seas"}, {"Harbinger of the Seas", "Anthem of Champions"}} {
		sc, cave, src := board(c[0])
		sc.s.UseForkPool(NewForkPool())
		wantTySources(t, sc, cave)
		to, cave2, src2 := board(c[1])
		if cave != cave2 || src != src2 || sc.s.statM != to.s.statM {
			t.Fatal("precondition: the same slots")
		}
		sc.s.CopyFrom(to.s)
		wantTySources(t, sc, cave)
	}
}

// TestTySourcesAfterInPlaceChange: so does a State whose static permanent
// becomes another card where it stands.
func TestTySourcesAfterInPlaceChange(t *testing.T) {
	id, board := tySourceScen(t)
	for _, c := range [][2]string{{"Anthem of Champions", "Harbinger of the Seas"}, {"Harbinger of the Seas", "Anthem of Champions"}} {
		sc, cave, src := board(c[0])
		sc.s.UseForkPool(NewForkPool())
		wantTySources(t, sc, cave)
		statM := sc.s.statM
		p := &sc.s.perms[src]
		p.ovr.flags |= ovCopy
		p.ovr.copyOf = id[c[1]]
		sc.s.touchSl(src)
		if sc.s.statM != statM || sc.s.cardAt(src) != id[c[1]] {
			t.Fatal("precondition: another card, the same statics in force")
		}
		wantTySources(t, sc, cave)
	}
}

// TestGrantedPaysKeepsTheMemo: grantedPays prices a cost on the board without
// its source, taken out of ctrlM in place. What a source that counts devotion
// makes there must not stay in the walk's memo.
func TestGrantedPaysKeepsTheMemo(t *testing.T) {
	deck := []cardset.Entry{{Name: "Elvish Archdruid", Count: 4}, {Name: "Llanowar Elves", Count: 4}, {Name: "Forest", Count: 20}, {Name: "Muldrotha, the Gravetide", Count: 1}}
	tbl, da, _, err := cardsettest.Set(t, "fdn").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	tb := *tbl // a private copy: the Archdruid's {G} for each Elf becomes one for each green devotion
	tb.Cards = slices.Clone(tbl.Cards)
	arch := &tb.Cards[id["Elvish Archdruid"]]
	arch.Abilities = slices.Clone(arch.Abilities)
	for i := range arch.Abilities {
		if a := &arch.Abilities[i]; a.Kind == kop.AbMana {
			a.ManaV.K, a.ManaV.N = kop.VExpr, int16(len(tb.Exprs))
		}
	}
	tb.Exprs = append(slices.Clone(tbl.Exprs), kop.Expr{Kind: kop.ExDevotion, N: int16(kop.ColG), Mul: 1, Div: 1})
	sc := newScenTableLib(t, &tb, id["Forest"], Config{NoElide: true, OfferAll: 1})
	druid := sc.slot(sc.perm(id["Elvish Archdruid"], 0))
	elf := sc.slot(sc.perm(id["Llanowar Elves"], 0))
	sc.s.refreshTy(sc.k)
	sc.s.pcMemoOpen(sc.k)
	defer sc.s.pcMemoClose()
	if !sc.k.pcMemo || sc.s.pcMemoLive() == nil {
		t.Fatal("precondition: the memo runs on this table")
	}
	a := kop.Ability{Cost: kop.Cost{Flags: kop.CostTap, Mana: kop.ManaCost{Generic: 1}}}
	if !sc.s.grantedPays(sc.k, 0, elf, &a) {
		t.Error("the Archdruid does not pay the Elves' {1}")
	}
	if got, want := sc.s.manaPCGen(sc.k, druid), sc.s.manaPCGenCalc(sc.k, druid); got != want {
		t.Errorf("the memo's Archdruid makes %d mana, the board's %d", got.manaN, want.manaN)
	}
}

// TestPermissionCastPaidAsPlanned: a card cast from the graveyard through
// Muldrotha's once-per-turn permission taps the lands the planner chose, the
// ones the same card cast from hand taps. Before, the permission's mark
// (bflUsedMark) also read as "the plan was cut" (bflPlanCut), and the payment
// took lands in battlefield order, or died a pip short.
func TestPermissionCastPaidAsPlanned(t *testing.T) {
	pay := func(from kop.Zone) (tapped []string) {
		sc, id := newObjScen(t, []cardset.Entry{{Name: "Muldrotha, the Gravetide", Count: 1}, {Name: "Soul-Shackled Zombie", Count: 1},
			{Name: "Jungle Hollow", Count: 3}, {Name: "Mountain", Count: 2}, {Name: "Swamp", Count: 2}})
		var lands []Obj
		for _, n := range []string{"Jungle Hollow", "Jungle Hollow", "Jungle Hollow", "Mountain", "Mountain", "Swamp", "Swamp"} {
			l := sc.perm(id[n], 0)
			sc.s.perms[sc.slot(l)].flags &^= pfTapped // the Hollow enters tapped
			lands = append(lands, l)
		}
		sc.perm(id["Muldrotha, the Gravetide"], 0)
		z := sc.obj(id["Soul-Shackled Zombie"], 0)
		sc.s.place(z, from, false)
		d := sc.s.Step()
		i := slices.IndexFunc(d.Options[:d.N], func(a Action) bool { return a.Kind() == AkCast && a.Source() == TCode(uint8(z)) })
		if i < 0 {
			t.Fatalf("from zone %d the Zombie is not offered", from)
		}
		sc.s.Apply(d.Options[i])
		sc.s.Step()
		if sc.s.objs[z].zone != kop.ZoneStack {
			t.Fatalf("from zone %d the Zombie is not cast", from)
		}
		for _, l := range lands {
			if sc.tapped(l) {
				tapped = append(tapped, sc.k.t.Cards[sc.s.objs[l].card].Name)
			}
		}
		return tapped
	}
	hand, grave := pay(kop.ZoneHand), pay(kop.ZoneGraveyard)
	if len(hand) != 4 || !slices.Equal(hand, grave) {
		t.Errorf("cast from hand taps %v, through Muldrotha %v", hand, grave)
	}
}
