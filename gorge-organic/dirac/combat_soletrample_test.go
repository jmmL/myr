package dirac

import (
	"slices"
	"testing"
)

// CR 702.19b, 510.1c: a trampler's controller divides its damage even against
// one blocker: at least lethal to the blocker, any of the rest to it too.
func TestSoleBlockerTrampleIsDivided(t *testing.T) {
	// 7/7 trample against a 2/2: 2..7 on the blocker, six splits.
	for _, c := range []struct {
		split, hurt, over int
	}{{0, -1, 5}, {5, -1, 0}} {
		sc := divisionBoard(t)
		w, b := sc.perm(dfWurm, 0), sc.perm(dfBear, 1)
		life := sc.s.Life(1)
		blockAll(t, sc, w, b)
		d := toDamage(t, sc)
		if d.Kind != DkChoose || d.Sub != ChDivide || d.N != 6 || d.Player != 0 {
			t.Fatalf("not asked for six splits: %+v", d)
		}
		sc.s.Apply(d.Options[c.split])
		toDamage(t, sc)
		if got := damageOn(sc, []Obj{b}); !slices.Equal(got, []int{c.hurt}) || sc.s.Life(1) != life-c.over {
			t.Fatalf("split %d: damage %v, life %d from %d", c.split, got, sc.s.Life(1), life)
		}
	}
}

// Power that is only lethal leaves one legal split: nothing is asked.
func TestSoleBlockerTrampleWithoutExcessIsNotAsked(t *testing.T) {
	sc := divisionBoard(t)
	w, b := sc.perm(dfWurm, 0), sc.perm(dfWall, 1)
	life := sc.s.Life(1)
	blockAll(t, sc, w, b)
	if d := toDamage(t, sc); d.Kind == DkChoose && d.Sub == ChDivide {
		t.Fatal("asked")
	}
	if got := damageOn(sc, []Obj{b}); !slices.Equal(got, []int{7}) || sc.s.Life(1) != life {
		t.Fatalf("damage %v, life %d from %d", got, sc.s.Life(1), life)
	}
}

// Bots (AutoTrample) are not asked; the excess tramples over as before.
func TestAutoTrampleCoversASoleBlocker(t *testing.T) {
	for _, c := range []struct {
		name string
		divO uint8
		ask  bool
	}{
		{"no setting", 0, true},
		{"rule", divAuto, false},
		{"rule, the other seat a person's", divAuto | 2, false},
		{"rule, the attacker's seat a person's", divAuto | 1, true},
		{"an old game", divOldSole, false},
	} {
		sc := divisionBoard(t)
		sc.s.divO = c.divO
		w, b := sc.perm(dfWurm, 0), sc.perm(dfBear, 1)
		life := sc.s.Life(1)
		blockAll(t, sc, w, b)
		d := toDamage(t, sc)
		if asked := d.Kind == DkChoose && d.Sub == ChDivide; asked != c.ask {
			t.Fatalf("%s: asked %v", c.name, asked)
		}
		if c.ask {
			sc.s.Apply(d.Options[0])
			toDamage(t, sc)
		}
		if got := damageOn(sc, []Obj{b}); !slices.Equal(got, []int{-1}) || sc.s.Life(1) != life-5 {
			t.Fatalf("%s: damage %v, life %d from %d", c.name, got, sc.s.Life(1), life)
		}
	}
}

// CR 702.19b counts the damage another attacker assigns the same blocker in
// the step: the second of two tramplers on one blocker owes only what is left.
func TestTramplersSharingABlockerCountEachOther(t *testing.T) {
	sc := divisionBoard(t)
	w1, w2 := sc.perm(dfWurm, 0), sc.perm(dfWurm, 0)
	b := sc.perm(dfTwins, 1) // 7/7, blocks two
	life := sc.s.Life(1)
	xbAttack(t, sc, w1, w2)
	sc.do(t, AkBlock, TCode(b), TCode(w1))
	sc.do(t, AkBlock, TCode(b), TCode(w2))
	sc.do(t, AkDone, scAny, scAny)
	// The first owes all 7 (no excess, not asked); the second then owes nothing.
	d := toDamage(t, sc)
	if d.Kind != DkChoose || d.Sub != ChDivide || d.N != 8 {
		t.Fatalf("second trampler not asked for eight splits: %+v", d)
	}
	sc.s.Apply(d.Options[0])
	// Then the blocker's controller divides its own damage.
	d = toDamage(t, sc)
	if d.Kind != DkChoose || d.Sub != ChDivide || d.Player != 1 {
		t.Fatalf("blocker's division: player %d", d.Player)
	}
	sc.s.Apply(d.Options[0])
	toDamage(t, sc)
	if sc.s.Life(1) != life-7 {
		t.Fatalf("life %d from %d", sc.s.Life(1), life)
	}
}

// sharedBoard is an earlier non-trampler and a later trampler on one 7/7 that
// blocks two, the first also on a 0/9 so it has a division of its own.
func sharedBoard(t *testing.T, trampler CardID) (*scen, Obj, Obj) {
	t.Helper()
	sc := divisionBoard(t)
	a1, w := sc.perm(dfThree, 0), sc.perm(trampler, 0)
	b, wall := sc.perm(dfTwins, 1), sc.perm(dfWall, 1)
	xbAttack(t, sc, a1, w)
	sc.do(t, AkBlock, TCode(b), TCode(a1))
	sc.do(t, AkBlock, TCode(wall), TCode(a1))
	sc.do(t, AkBlock, TCode(b), TCode(w))
	sc.do(t, AkDone, scAny, scAny)
	return sc, b, wall
}

// What the earlier attacker chose decides whether the trampler has a choice.
func TestSharedBlockerFollowsTheEarlierChoice(t *testing.T) {
	for _, c := range []struct {
		split, options int // of a1's 0..3 to the shared blocker (first declared)
	}{{3, 4}, {0, 0}} {
		sc, _, _ := sharedBoard(t, dfWurm)
		d := toDamage(t, sc)
		if d.Kind != DkChoose || d.N != 4 {
			t.Fatalf("first attacker: %+v", d)
		}
		sc.s.Apply(d.Options[c.split])
		d = toDamage(t, sc)
		got := 0
		if d.Kind == DkChoose && d.Sub == ChDivide && d.Player == 0 {
			got = int(d.N)
		}
		if got != c.options {
			t.Fatalf("a1 split %d: trampler has %d splits, want %d", c.split, got, c.options)
		}
	}
}

// CR 702.2c, 702.19b: a deathtouch trampler still assigns a shared blocker 1
// when the others' damage there is less than its toughness.
func TestSharedBlockerDeathtouchStillOwesOne(t *testing.T) {
	sc, _, _ := sharedBoard(t, dfTouch)
	d := toDamage(t, sc)
	sc.s.Apply(d.Options[2])
	d = toDamage(t, sc)
	if d.Kind != DkChoose || d.N != 5 { // 1..5 on the blocker
		t.Fatalf("deathtouch trampler: %d splits, want 5", d.N)
	}
}

// The trampler first: the later non-trampler can only assign the shared
// blocker, so the trampler may send everything over.
func TestSharedBlockerCountsLaterForcedDamage(t *testing.T) {
	sc := divisionBoard(t)
	w, bear := sc.perm(dfWurm, 0), sc.perm(dfBear, 0)
	b := sc.perm(dfTwins, 1)
	xbAttack(t, sc, w, bear)
	sc.do(t, AkBlock, TCode(b), TCode(w))
	sc.do(t, AkBlock, TCode(b), TCode(bear))
	sc.do(t, AkDone, scAny, scAny)
	d := toDamage(t, sc)
	if d.Kind != DkChoose || d.Sub != ChDivide || d.Player != 0 || d.N != 3 { // 5, 6 or 7 on the blocker
		t.Fatalf("trampler: player %d, %d splits, want 3", d.Player, d.N)
	}
}
