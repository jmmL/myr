package dirac

import (
	"fmt"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/vanilla"
)

// The silent-capacity fixes: each bounded pool in the
// kernel now stalls loud at capacity instead of clamping, dropping,
// evicting or recycling. The tests are synthetic-table scenarios in the
// pattern of TestLayerWalkCollectsTwentyFour (capacity_test.go)
// and TestDigWindowStallsLoud (trig_selfcast_test.go).

// wideLibScen is a vanilla scenario whose seat 0 library holds n cards.
func wideLibScen(t *testing.T, tbl *kop.Table, n int) (*scen, []Obj) {
	t.Helper()
	sc := newScenTable(t, tbl, Config{NoElide: true})
	pl := &sc.s.pl[0]
	for pl.libLen() > 0 {
		o := pl.lib[pl.libLo]
		pl.libLo++
		sc.s.objs[o].zone = kop.ZoneNone
	}
	lib := make([]Obj, n)
	for i := range lib {
		lib[i] = sc.obj(vanilla.Plains, 0)
		sc.s.objs[lib[i]].zone = kop.ZoneLibrary
		pl.libBottom(lib[i])
	}
	return sc, lib
}

// TestArrangeWholeLibrary: a scry or surveil of a whole hundred-card library
// asks over every card; the picks come back on top in pick order, the rest
// go to the bottom or the graveyard in the order the rest phase gave them.
func TestArrangeWholeLibrary(t *testing.T) {
	for _, tc := range []struct {
		name string
		op   kop.Op
		ask  uint8
	}{
		{"surveil", kop.OpSurveil, raSurveil},
		{"scry", kop.OpScry, raScryTop},
	} {
		for _, n := range []int{16, 17, 33, MaxDeck} {
			for _, order := range []bool{false, true} {
				t.Run(fmt.Sprintf("%s/%d/%v", tc.name, n, order), func(t *testing.T) {
					tbl, ids := kcapsTable(t, kop.CardDef{Name: "Test Look", Types: kop.TSorcery, Abilities: []kop.Ability{{
						Kind: kop.AbSpell, Prog: []kop.Instr{{Op: tc.op, Obj: kop.RefController, A: kop.Const(n)}}}}})
					sc, lib := wideLibScen(t, tbl, n)
					s, k := sc.s, sc.k
					if order {
						s.cfgx |= cfgxArrangeRest
					}
					s.ctl = ctlResolve
					s.res = resCtx{e: stackEntry{kind: seSpell, card: ids[0], ctrl: 0}, active: true}
					if s.exec(k, &s.prog(k)[0]) || s.Stalled() || s.res.ask != tc.ask || int(s.res.peekN) != n {
						t.Fatalf("ask %d over %d cards, stall %q", s.res.ask, s.res.peekN, StallName(s.StallReason()))
					}
					opts := func() (cards []Obj, done bool) {
						var d Decision
						s.resolveOptions(k, &d)
						for _, a := range d.Options[:d.N] {
							if a.Kind() == AkDone {
								done = true
							} else {
								cards = append(cards, Obj(a.Source()))
							}
						}
						return cards, done
					}
					// keep every third card, the deepest first
					var top, rest []Obj
					for i := n - 1; i >= 0; i-- {
						if i%3 == 0 {
							top = append(top, lib[i])
						}
					}
					for i, o := range lib {
						if i%3 != 0 {
							rest = append(rest, o)
						}
					}
					for i, o := range top {
						if got, done := opts(); len(got) != n-i || !done {
							t.Fatalf("pick %d: %d cards offered (done %v), want %d", i, len(got), done, n-i)
						}
						s.applyResolve(k, MakeAction(AkChoose, TCode(o), 0, 0))
					}
					if got, _ := opts(); !slices.Equal(got, rest) {
						t.Fatalf("left after the top picks: %v, want %v", got, rest)
					}
					s.applyResolve(k, MakeAction(AkDone, 0, 0, 0))
					if order { // the rest phase: the last card first, the final one implied
						slices.Reverse(rest)
						for i, o := range rest[:len(rest)-1] {
							if got, done := opts(); len(got) != len(rest)-i || done {
								t.Fatalf("rest pick %d: %d cards offered (done %v), want %d", i, len(got), done, len(rest)-i)
							}
							s.applyResolve(k, MakeAction(AkChoose, TCode(o), 0, 0))
						}
					}
					pl := &s.pl[0]
					want := slices.Clone(top)
					if tc.op == kop.OpScry {
						want = append(want, rest...)
					} else if got := pl.grave[:pl.graveN]; !slices.Equal(got[:len(rest)], rest) {
						t.Fatalf("graveyard %v, want %v", got, rest)
					}
					if got := pl.lib[pl.libLo:pl.libHi]; !slices.Equal(got, want) {
						t.Fatalf("library %v, want %v", got, want)
					}
				})
			}
		}
	}
}

// TestLayerWalkSubGrantOverflowStalls: 24 collected effects plus one
// subtype-grant StatContinuous (or an emblem subtype grant) stalls
// StallBoard rather than dropping the grant.
func TestLayerWalkSubGrantOverflowStalls(t *testing.T) {
	type build struct {
		sc     *scen
		target Obj
	}
	mk := func(t *testing.T, lords int, emblem bool) build {
		t.Helper()
		tbl := *vanilla.Table
		tbl.Cards = append([]kop.CardDef(nil), vanilla.Table.Cards...)
		tbl.Overrides = append([]kop.Override(nil), vanilla.Table.Overrides...)
		tbl.Exprs = make([]kop.Expr, 1) // force the generated path
		tbl.Overrides = append(tbl.Overrides, kop.Override{HasPT: true, SetP: 3, SetT: 3})
		ov := uint16(len(tbl.Overrides))
		tbl.Cards = append(tbl.Cards, kop.CardDef{Name: "Test Lord", Types: kop.TCreature, Power: 1, Toughness: 1,
			Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatOverride, Override: ov}}}})
		tbl.Cards = append(tbl.Cards, kop.CardDef{Name: "Test Grant", Types: kop.TCreature, Power: 1, Toughness: 1,
			Abilities: []kop.Ability{{Kind: kop.AbStatic, Static: kop.Static{Kind: kop.StatContinuous, AddSub: (kop.SubMask{}).With(0)}}}})
		lord := CardID(len(tbl.Cards) - 2)
		if emblem {
			tbl.Emblems = append([]kop.Emblem(nil), vanilla.Table.Emblems...)
			tbl.Emblems = append(tbl.Emblems, kop.Emblem{Abilities: []kop.Ability{{Kind: kop.AbStatic,
				Static: kop.Static{Kind: kop.StatContinuous, AddSub: (kop.SubMask{}).With(1)}}}})
		}
		sc := newScenTable(t, &tbl, Config{NoElide: true})
		target := sc.perm(vanilla.GrizzlyBears, 0)
		for i := 0; i < lords; i++ {
			sc.perm(lord, 0)
		}
		if !emblem {
			sc.perm(CardID(len(tbl.Cards)-1), 0) // the subtype grant source
		}
		if emblem {
			sc.s.g.nemb[0] = 1
			sc.s.g.emb[0][0] = 1
		}
		sc.s.g.stalled = 0
		return build{sc, target}
	}

	t.Run("subtype grant", func(t *testing.T) {
		b := mk(t, 23, false)
		var fx [maxLfx]lfx
		if got := b.sc.s.lfxCollect(b.sc.k, b.sc.slot(b.target), &fx); got != 24 {
			t.Fatalf("23 lords + grant: collected %d, want 24", got)
		}
		if b.sc.s.Stalled() {
			t.Fatalf("23 lords + grant: stalled %q", StallName(b.sc.s.StallReason()))
		}
		b = mk(t, 24, false)
		if got := b.sc.s.lfxCollect(b.sc.k, b.sc.slot(b.target), &fx); got != 24 {
			t.Fatalf("24 lords + grant: collected %d, want 24", got)
		}
		if got := b.sc.s.StallReason(); got != StallBoard {
			t.Fatalf("24 lords + grant: stall %q, want board", StallName(got))
		}
	})

	t.Run("emblem subtype grant", func(t *testing.T) {
		b := mk(t, 23, true)
		var fx [maxLfx]lfx
		if got := b.sc.s.lfxCollect(b.sc.k, b.sc.slot(b.target), &fx); got != 24 {
			t.Fatalf("23 lords + emblem: collected %d, want 24", got)
		}
		if b.sc.s.Stalled() {
			t.Fatalf("23 lords + emblem: stalled %q", StallName(b.sc.s.StallReason()))
		}
		b = mk(t, 24, true)
		if got := b.sc.s.lfxCollect(b.sc.k, b.sc.slot(b.target), &fx); got != 24 {
			t.Fatalf("24 lords + emblem: collected %d, want 24", got)
		}
		if got := b.sc.s.StallReason(); got != StallBoard {
			t.Fatalf("24 lords + emblem: stall %q, want board", StallName(got))
		}
	})
}

// TestDmgLatchNinthListenerStalls: a ninth DamageDealtOnce listener on one
// source in one combat batch stalls StallDmgLatch; eight latch and queue
// once each.
func TestDmgLatchNinthListenerStalls(t *testing.T) {
	tbl := *vanilla.Table
	tbl.Cards = append([]kop.CardDef(nil), vanilla.Table.Cards...)
	tbl.Exprs = make([]kop.Expr, 1) // force the generated path
	tbl.Cards = append(tbl.Cards, kop.CardDef{Name: "Test Watcher", Types: kop.TCreature, Power: 1, Toughness: 1,
		Abilities: []kop.Ability{{Kind: kop.AbTriggered, Trig: kop.Trigger{Event: kop.TrigDamageDealtOnce}}}})
	watcher := CardID(len(tbl.Cards) - 1)

	build := func(t *testing.T, n int) (*scen, *dmgLatch) {
		t.Helper()
		sc := newScenTable(t, &tbl, Config{NoElide: true})
		src := sc.perm(vanilla.GrizzlyBears, 0)
		for i := 0; i < n; i++ {
			sc.perm(watcher, 0)
		}
		sc.s.g.stalled = 0
		sc.s.npend = 0
		latch := &dmgLatch{total: 1}
		sc.s.fireDamageEvGen(sc.k, sc.slot(src), 1, false, true, latch, 0, nil)
		return sc, latch
	}

	sc, latch := build(t, 8)
	if sc.s.Stalled() {
		t.Fatalf("8 listeners: stalled %q", StallName(sc.s.StallReason()))
	}
	if latch.n != 8 || sc.s.npend != 8 {
		t.Fatalf("8 listeners: latched %d, pending %d, want 8 and 8", latch.n, sc.s.npend)
	}

	sc, latch = build(t, 9)
	if got := sc.s.StallReason(); got != StallDmgLatch {
		t.Fatalf("9 listeners: stall %q, want dmglatch", StallName(got))
	}
	if latch.n != 8 {
		t.Fatalf("9 listeners: latched %d, want 8 (the ninth never drops into a full latch)", latch.n)
	}
}

// overrideRecordsTable is the vanilla table plus nine override records
// (the first sets P/T 10/10), and the index of the first.
func overrideRecordsTable() (kop.Table, int) {
	tbl := *vanilla.Table
	tbl.Cards = append([]kop.CardDef(nil), vanilla.Table.Cards...)
	tbl.Overrides = append([]kop.Override(nil), vanilla.Table.Overrides...)
	tbl.Exprs = make([]kop.Expr, 1)
	base := len(tbl.Overrides)
	for i := 0; i < 9; i++ {
		ov := kop.Override{}
		if i == 0 {
			ov.HasPT, ov.SetP, ov.SetT = true, 10, 10
		}
		tbl.Overrides = append(tbl.Overrides, ov)
	}
	return tbl, base
}

// TestOverrideRecordsFitEight: eight distinct override records live on one
// slot in application order; the ninth stalls StallTables and no record is
// evicted.
func TestOverrideRecordsFitEight(t *testing.T) {
	tbl, base := overrideRecordsTable()
	sc := newScenTable(t, &tbl, Config{NoElide: true})
	target := sc.perm(vanilla.GrizzlyBears, 0)
	sl := sc.slot(target)
	var firstTS uint16
	for i := 0; i < 8; i++ {
		sc.s.applyOverridePT(sc.k, sl, base+i, vanilla.GrizzlyBears, 0, 10, 10)
		if i == 0 {
			firstTS = sc.s.ovRecs(sl)[0].ts
		}
	}
	if sc.s.Stalled() {
		t.Fatalf("8 records: stalled %q", StallName(sc.s.StallReason()))
	}
	recs := sc.s.ovRecs(sl)
	for i := 0; i < 8; i++ {
		if recs[i].idx == 0 {
			t.Fatalf("record %d missing", i)
		}
		if i > 0 && recs[i].ts <= recs[i-1].ts {
			t.Fatalf("records out of timestamp order at %d: %d then %d", i, recs[i-1].ts, recs[i].ts)
		}
	}
	if got := recs[0].ts; got != firstTS {
		t.Fatalf("oldest record timestamp %d, want %d (never evicted)", got, firstTS)
	}
	if c := sc.s.chars(sc.k, sl, upTo7b); c.bp != 10 || c.bt != 10 {
		t.Fatalf("chars P/T %d/%d, want 10/10 from the oldest record", c.bp, c.bt)
	}

	sc.s.applyOverridePT(sc.k, sl, base+8, vanilla.GrizzlyBears, 0, 0, 0)
	if got := sc.s.StallReason(); got != StallTables {
		t.Fatalf("9th record: stall %q, want tables", StallName(got))
	}
	if recs := sc.s.ovRecs(sl); recs[0].ts != firstTS {
		t.Fatalf("9th record evicted the oldest (ts %d, want %d)", recs[0].ts, firstTS)
	}
}

// TestCapacityHashPins: a slot's ObjHash and ViewHash read the override
// records ovRecs returns, never the storage they sit in. It asserts the
// property, not a pinned constant: the hashes of a slot with three records
// equal the hashes of an identical slot built the same way in a fresh
// scenario table, and stale bytes in the record storage past the last record
// (where a fourth..eighth record would sit) move neither hash.
func TestCapacityHashPins(t *testing.T) {
	tbl, base := overrideRecordsTable()
	three := func(t *testing.T) (*scen, Obj, Slot) {
		t.Helper()
		sc := newScenTable(t, &tbl, Config{NoElide: true})
		ht := sc.perm(vanilla.GrizzlyBears, 0)
		sl := sc.slot(ht)
		for i := 0; i < 3; i++ {
			sc.s.applyOverridePT(sc.k, sl, base+i, vanilla.GrizzlyBears, 0, 10, 10)
		}
		return sc, ht, sl
	}
	a, ht, sl := three(t)
	obj, view := a.s.ObjHash(ht), a.s.ViewHash(0, nil)
	// Stale records past the third, written beyond nfx where no reader of
	// the pool looks (hasOvRec and ovRecs stop at nfx): neither hash moves.
	stale := ovRec{idx: 9, src: vanilla.GrizzlyBears, ts: 0xffff, fl: ovEOT, p: 3, t: 3}
	if int(a.s.g.nfx)+5 > maxFx {
		t.Fatalf("nfx %d leaves no room for stale records", a.s.g.nfx)
	}
	for i := 0; i < 5; i++ {
		a.s.g.fx[int(a.s.g.nfx)+i] = fxRec{sl: sl, kind: fxOverride, r: stale}
	}
	if h := a.s.ObjHash(ht); h != obj {
		t.Fatalf("stale record storage moved ObjHash: %#x, want %#x", h, obj)
	}
	if h := a.s.ViewHash(0, nil); h != view {
		t.Fatalf("stale record storage moved ViewHash: %#x, want %#x", h, view)
	}
	// An identical slot built the same way in a fresh scenario table hashes
	// the same: the hashes are pure functions of the records (and of the
	// build's layout), so no pinned number is needed.
	b, ht2, _ := three(t)
	if h := b.s.ObjHash(ht2); h != obj {
		t.Fatalf("fresh three-record slot: ObjHash %#x, want %#x", h, obj)
	}
	if h := b.s.ViewHash(0, nil); h != view {
		t.Fatalf("fresh three-record slot: ViewHash %#x, want %#x", h, view)
	}
}

// TestReplCandsOverflowStalls: the two CR 616.1 candidate writers stall
// StallReplCands on a fifth candidate instead of silently leaving it out. The
// "doesn't untap" lines are no candidates and never stall.
func TestReplCandsOverflowStalls(t *testing.T) {
	type cards struct{ stay, freeze, tyrant, barricade CardID }
	mk := func(t *testing.T) (cards, *scen) {
		t.Helper()
		tbl := *vanilla.Table
		tbl.Cards = append([]kop.CardDef(nil), vanilla.Table.Cards...)
		tbl.Filters = append([]kop.Filter(nil), vanilla.Table.Filters...)
		tbl.Exprs = make([]kop.Expr, 1)
		tbl.Filters = append(tbl.Filters, kop.Filter{Flags: kop.FOther})
		other := kop.FilterID(len(tbl.Filters) - 1)
		tbl.Cards = append(tbl.Cards,
			kop.CardDef{Name: "Test Stay", Types: kop.TCreature, Power: 1, Toughness: 1,
				Abilities: []kop.Ability{{Kind: kop.AbReplacement, Repl: kop.Repl{Kind: kop.ReplDoesntUntap}}}},
			kop.CardDef{Name: "Test Freeze", Types: kop.TCreature, Power: 1, Toughness: 1,
				Abilities: []kop.Ability{{Kind: kop.AbReplacement, Repl: kop.Repl{Kind: kop.ReplOthersDoesntUntap, Filter: other}}}},
			kop.CardDef{Name: "Test Tyrant", Types: kop.TCreature, Power: 1, Toughness: 1,
				Abilities: []kop.Ability{{Kind: kop.AbReplacement, Repl: kop.Repl{Kind: kop.ReplDoubleDamageToOpps}}}},
			kop.CardDef{Name: "Test Barricade", Types: kop.TCreature, Power: 1, Toughness: 1,
				Abilities: []kop.Ability{{Kind: kop.AbReplacement, Repl: kop.Repl{Kind: kop.ReplPreventNoncombatToOthers}}}},
		)
		n := len(tbl.Cards)
		c := cards{CardID(n - 4), CardID(n - 3), CardID(n - 2), CardID(n - 1)}
		return c, newScenTable(t, &tbl, Config{NoElide: true})
	}

	t.Run("doesn't untap", func(t *testing.T) {
		c, sc := mk(t)
		stay := sc.perm(c.stay, 0)
		free := sc.perm(c.tyrant, 1)
		if !sc.s.untapStays(sc.k, sc.slot(stay)) || sc.s.untapStays(sc.k, sc.slot(free)) {
			t.Fatal("only Test Stay stays tapped")
		}
		for i := 0; i < 5; i++ {
			sc.perm(c.freeze, 0) // six lines: they pose no ask, so their number has no limit (six Starlight Snares)
		}
		sc.s.g.stalled = 0
		if !sc.s.untapStays(sc.k, sc.slot(stay)) || sc.s.Stalled() {
			t.Fatalf("six lines: stall %q, want none", StallName(sc.s.StallReason()))
		}
	})

	t.Run("damage doubler", func(t *testing.T) {
		c, sc := mk(t)
		src := sc.perm(vanilla.GrizzlyBears, 0)
		for i := 0; i < 4; i++ {
			sc.perm(c.tyrant, 0)
		}
		sc.s.g.stalled = 0
		if ok := sc.s.parkNC(sc.k, 0, sc.slot(src), vanilla.GrizzlyBears, TCode(PlayerTarget1), 3, 0); !ok || sc.s.Stalled() {
			t.Fatalf("4 doublers: park %v stall %q, want true and none", ok, StallName(sc.s.StallReason()))
		}
		if sc.s.g.ro.n != 4 {
			t.Fatalf("4 doublers: candidates %d, want 4", sc.s.g.ro.n)
		}
		sc.perm(c.tyrant, 0) // the fifth candidate
		sc.s.g.ro = replOrd{}
		sc.s.g.nc = ncDmg{}
		sc.s.g.stalled = 0
		if ok := sc.s.parkNC(sc.k, 0, sc.slot(src), vanilla.GrizzlyBears, TCode(PlayerTarget1), 3, 0); ok {
			t.Fatalf("5 doublers: park succeeded, want no ask")
		}
		if got := sc.s.StallReason(); got != StallReplCands {
			t.Fatalf("5 doublers: stall %q, want replcands", StallName(got))
		}
	})

	t.Run("noncombat prevention", func(t *testing.T) {
		c, sc := mk(t)
		src := sc.perm(vanilla.GrizzlyBears, 0)
		dst := sc.perm(vanilla.GrizzlyBears, 1)
		// the caster's doubler beside three preventers: four bare
		// preventions alone are not ordered at all (repl_bareprev.go)
		sc.perm(c.tyrant, 0)
		for i := 0; i < 3; i++ {
			sc.perm(c.barricade, 1)
		}
		sc.s.g.stalled = 0
		code := uint8(dst)
		if ok := sc.s.parkNC(sc.k, 0, sc.slot(src), vanilla.GrizzlyBears, TCode(code), 3, 0); !ok || sc.s.Stalled() {
			t.Fatalf("4 preventers: park %v stall %q, want true and none", ok, StallName(sc.s.StallReason()))
		}
		if sc.s.g.ro.n != 4 {
			t.Fatalf("4 preventers: candidates %d, want 4", sc.s.g.ro.n)
		}
		sc.perm(c.barricade, 1) // the fifth candidate
		sc.s.g.ro = replOrd{}
		sc.s.g.nc = ncDmg{}
		sc.s.g.stalled = 0
		if ok := sc.s.parkNC(sc.k, 0, sc.slot(src), vanilla.GrizzlyBears, TCode(code), 3, 0); ok {
			t.Fatalf("5 preventers: park succeeded, want no ask")
		}
		if got := sc.s.StallReason(); got != StallReplCands {
			t.Fatalf("5 preventers: stall %q, want replcands", StallName(got))
		}
		// played, not compared with gorge: the fifth prevention is left out,
		// since every order prevents the damage (CR 616.1)
		sc.s.offerM = 3
		sc.s.g.ro, sc.s.g.nc, sc.s.g.stalled = replOrd{}, ncDmg{}, 0
		if ok := sc.s.parkNC(sc.k, 0, sc.slot(src), vanilla.GrizzlyBears, TCode(code), 3, 0); !ok || sc.s.Stalled() || sc.s.g.ro.n != 4 || sc.s.g.nc.n > 0 {
			t.Fatalf("5 preventers, played: park %v stall %q, %d candidates, damage %d; want an ask of 4 and no damage", ok, StallName(sc.s.StallReason()), sc.s.g.ro.n, sc.s.g.nc.n)
		}
	})
}

// TestTokenMintAtMaxObjStalls: at MaxObj the mint stalls StallBoard and
// never reuses a ceased token's object index; a direct newToken is an
// invariant panic no guarded caller reaches.
func TestTokenMintAtMaxObjStalls(t *testing.T) {
	sc := newScen(t, Config{NoElide: true})
	sc.s.nobj = MaxObj
	// A ceased token in the last object slot: the base recycler would take it.
	ceased := Obj(MaxObj - 1)
	sc.s.objs[ceased] = object{card: vanilla.GrizzlyBears, chosen: 255, of: ofToken, slot: NoSlot, acts: 0}
	before := sc.s.objs[ceased]
	sc.s.res = resCtx{e: stackEntry{ctrl: 0}, active: true}
	sc.s.exec(sc.k, &kop.Instr{Op: kop.OpCreateToken, Obj: kop.RefController, A: kop.Const(1), C: int16(vanilla.GrizzlyBears)})
	if got := sc.s.StallReason(); got != StallBoard {
		t.Fatalf("mint at MaxObj: stall %q, want board", StallName(got))
	}
	if sc.s.nobj != MaxObj {
		t.Fatalf("mint at MaxObj: nobj %d, want %d (no reuse)", sc.s.nobj, MaxObj)
	}
	if sc.s.objs[ceased] != before {
		t.Fatalf("mint at MaxObj: reused ceased object %d", ceased)
	}

	sc = newScen(t, Config{NoElide: true})
	sc.s.nobj = MaxObj
	defer func() {
		if recover() == nil {
			t.Fatalf("newToken at MaxObj did not panic")
		}
	}()
	sc.s.newToken(vanilla.GrizzlyBears, 0)
}

// TestPayLifeBesideWaivedOffersBoth: a pay-life permission beside one that
// waives the mana cost is two casts, one an alternative (CR 118.9a); it used to
// stall the game while the priority options were built.
func TestPayLifeBesideWaivedOffersBoth(t *testing.T) {
	sc, o := payLifeBeside(t, kop.StWithoutManaCost, 0)
	d := sc.s.Step()
	if sc.s.Stalled() {
		t.Fatalf("stalled (%s)", StallName(sc.s.StallReason()))
	}
	casts := 0
	for _, a := range d.Options[:d.N] {
		if a.Kind() == AkCast && a.Source() == TCode(o) {
			casts++
		}
	}
	if casts != 2 {
		t.Fatalf("%d casts of the top card, want the waived one and the pay-life one", casts)
	}
}

// TestStallBuildingOptionsPosesNothing: more pay-life permissions for one card
// than an option can name stall the game while the priority options are built,
// and Step returns no decision to answer.
func TestStallBuildingOptionsPosesNothing(t *testing.T) {
	tbl := playTopTable(kop.StMayPayLife)
	em := &tbl.Emblems[len(tbl.Emblems)-1]
	for len(em.Abilities) <= payLifeAltMax {
		em.Abilities = append(em.Abilities, em.Abilities[0])
	}
	sc := newScenTable(t, tbl, Config{NoElide: true})
	playTopPutOnTop(sc, vanilla.ThinkTwice)
	sc.s.g.emb[0][0], sc.s.g.nemb[0] = uint8(len(tbl.Emblems)), 1
	sc.s.pl[0].life = 20
	if sc.s.Stalled() {
		t.Fatalf("stalled (%s) before the offer", StallName(sc.s.StallReason()))
	}
	d := sc.s.Step()
	if got := sc.s.StallReason(); got != StallPayLifeShared {
		t.Fatalf("stall %q, want %q", StallName(got), StallName(StallPayLifeShared))
	}
	if d.Kind != DkNone || d.N != 0 {
		t.Fatalf("a stalled game posed decision kind %d with %d options", d.Kind, d.N)
	}
}

// TestPoolAddPast255Stalls: a pool colour is a byte, so poolAdd saturates at
// 255 and stalls StallDynMana instead of wrapping (200 + 100 once left 44).
func TestPoolAddPast255Stalls(t *testing.T) {
	const col = 0
	fresh := func(have uint8) *scen {
		sc := newScen(t, Config{NoElide: true})
		sc.s.pl[0].pool[col] = have
		if sc.s.pl[0].pool[col] != have || sc.s.Stalled() {
			t.Fatalf("precondition: pool %d stalled %v", sc.s.pl[0].pool[col], sc.s.Stalled())
		}
		return sc
	}
	sc := fresh(200)
	sc.s.poolAdd(0, col, 100)
	if got := sc.s.pl[0].pool[col]; got != 255 || sc.s.g.stalled != StallDynMana {
		t.Fatalf("200+100: pool %d stalled %d, want 255 and StallDynMana", got, sc.s.g.stalled)
	}
	sc = fresh(200)
	sc.s.poolAdd(0, col, 55)
	if got := sc.s.pl[0].pool[col]; got != 255 || sc.s.Stalled() {
		t.Fatalf("200+55: pool %d stalled %d, want 255 and no stall", got, sc.s.g.stalled)
	}
	for _, n := range []int{0, -3} {
		sc = fresh(200)
		sc.s.poolAdd(0, col, n)
		if got := sc.s.pl[0].pool[col]; got != 200 || sc.s.Stalled() {
			t.Fatalf("add %d: pool %d stalled %d, want 200 and no stall", n, got, sc.s.g.stalled)
		}
	}
}

// TestDynManaPast255Stalls: a dynamic mana amount above 255 stalls
// StallDynMana at the amount (dynManaN) and at the pool add (OpAddMana), where
// uint8(300) used to leave 44 in the pool with no stall.
func TestDynManaPast255Stalls(t *testing.T) {
	t.Run("dynManaN", func(t *testing.T) {
		sc, c := actProliferateScen(t)
		sl := sc.slot(sc.perm(c.bear, 0))
		ab := kop.Ability{Kind: kop.AbMana, ManaV: kop.Const(255)}
		if got := sc.s.dynManaN(sc.k, &ab, sl); got != 255 || sc.s.Stalled() {
			t.Fatalf("amount 255: got %d stalled %d, want 255 and no stall", got, sc.s.g.stalled)
		}
		ab.ManaV = kop.Const(300)
		if got := sc.s.dynManaN(sc.k, &ab, sl); got != 300 || sc.s.g.stalled != StallDynMana {
			t.Fatalf("amount 300: got %d stalled %d, want 300 and StallDynMana", got, sc.s.g.stalled)
		}
	})
	t.Run("addMana", func(t *testing.T) {
		sc := newScen(t, Config{NoElide: true})
		sc.s.res = resCtx{e: stackEntry{ctrl: 0}, active: true}
		in := &kop.Instr{Op: kop.OpAddMana, Obj: kop.RefController, A: kop.Const(255), C: 1}
		sc.s.exec(sc.k, in)
		if got := sc.s.pl[0].pool[0]; got != 255 || sc.s.Stalled() {
			t.Fatalf("255: pool %d stalled %d, want 255 and no stall", got, sc.s.g.stalled)
		}
		sc = newScen(t, Config{NoElide: true})
		sc.s.res = resCtx{e: stackEntry{ctrl: 0}, active: true}
		in.A = kop.Const(300)
		sc.s.exec(sc.k, in)
		if got := sc.s.pl[0].pool[0]; got != 255 || sc.s.g.stalled != StallDynMana {
			t.Fatalf("300: pool %d stalled %d, want 255 and StallDynMana", got, sc.s.g.stalled)
		}
	})
}
