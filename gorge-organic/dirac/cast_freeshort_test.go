package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// cascadeUnderLevy casts Annoyed Altisaur from floating mana beside Charitable Levy and board, with card on top of the library, and
// plays random answers. It reports whether the free cast of card was asked for a target and whether it was cast, over all tries.
func cascadeUnderLevy(t *testing.T, cfg Config, card string, board ...string) (asked, cast int, zone kop.Zone) {
	t.Helper()
	return cascadeUnderLevyEach(t, cfg, card, func(*State) {}, board...)
}

// cascadeUnderLevyEach is cascadeUnderLevy, with each called on every position after the cast.
func cascadeUnderLevyEach(t *testing.T, cfg Config, card string, each func(w *State), board ...string) (asked, cast int, zone kop.Zone) {
	t.Helper()
	return cascadeUnderLevyHand(t, cfg, card, nil, each, board...)
}

// cascadeUnderLevyHand is cascadeUnderLevyEach with more cards in hand.
func cascadeUnderLevyHand(t *testing.T, cfg Config, card string, hand []string, each func(w *State), board ...string) (asked, cast int, zone kop.Zone) {
	t.Helper()
	const altisaur = "Annoyed Altisaur"
	sc, id, hit := aeScen(t, cfg, append([]string{"Charitable Levy", "Forest"}, board...), "lib", card, append([]string{altisaur}, hand...)...)
	s := sc.s
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		if s.cardAt(m.first()) == id["Forest"] {
			s.perms[m.first()].flags |= pfTapped
		}
	}
	s.pl[0].pool[4] = 7
	var spell Obj
	for o := range Obj(s.nobj) {
		if s.objs[o].card == id[altisaur] && s.objs[o].zone == kop.ZoneHand {
			spell = o
		}
	}
	for seed := range uint64(60) {
		w, q := new(State), coverRNG(seed+1)
		w.CopyFrom(s)
		var d Decision
		w.StepInto(&d)
		did := false
		for _, a := range d.Options[:d.N] {
			if !did && a.Kind() == AkCast && a.Source() == TCode(spell) {
				w.Apply(a)
				did = true
			}
		}
		if !did {
			t.Fatalf("%v: %s is not offered", board, altisaur)
		}
		target, onStack := false, false
		for range 80 {
			w.StepInto(&d)
			onStack = onStack || w.objs[hit].zone == kop.ZoneStack && !w.buildLive()
			if d.Kind == DkNone || d.Kind == DkPriority && (w.sp == 0 && w.npend == 0 || onStack) {
				break
			}
			b := d.Options[q.n(int(d.N))]
			switch {
			case d.Kind == DkPriority:
				b = MakeAction(AkPass, 0, 0, 0)
			case d.Kind == DkChoose && d.Sub == ChGenCastFree:
				b = d.Options[1]
			case w.buildLive() && w.bld().e.obj == hit && d.Kind == DkTarget:
				target = true
			}
			w.Apply(b)
		}
		if target {
			asked++
		}
		if onStack {
			cast++
			each(w)
		} else {
			zone = w.objs[hit].zone
		}
	}
	return
}

// TestFreeCastShortOfTheTaxAsksNoTarget: Sundering Eruption cast without paying its mana cost by cascade still owes Charitable Levy's
// {1} (CR 118.9d, 601.2f). Rosheen's mana pays only for costs with X (CR 106.6), so with nothing else untapped the cast is reversed
// before its target is asked, and the card goes to the library. Any source that can pay the {1} keeps the question and the cast.
func TestFreeCastShortOfTheTaxAsksNoTarget(t *testing.T) {
	const tries = 60
	for _, tc := range []struct {
		board []string
		want  int
	}{
		{[]string{unRosheen}, 0},
		{nil, 0},
		{[]string{unRosheen, "Mountain"}, tries},
		{[]string{"Mountain"}, tries},
		{[]string{offerSpawn}, tries},
		{[]string{offerTreasure}, tries},
		{[]string{"Phyrexian Tower"}, tries},
		{[]string{"Solar Transformer"}, tries},
		{[]string{"Barbarian Ring"}, tries},
		{[]string{"Nightshade Dryad"}, tries},
	} {
		asked, cast, zone := cascadeUnderLevy(t, PlayAllConfig(), "Sundering Eruption", tc.board...)
		if asked != tc.want || cast != tc.want || tc.want == 0 && zone != kop.ZoneLibrary {
			t.Errorf("%v: target asked in %d and cast in %d of %d tries, want %d; the card ends in zone %d", tc.board, asked, cast, tries, tc.want, zone)
		}
	}
	// Feed the Cycle owes {B} for its additional cost and the {1}: Phyrexian Tower's {B}{B} for a creature pays both
	for _, tc := range []struct {
		board []string
		want  int
	}{
		{[]string{"Phyrexian Tower", "Savannah Lions", "Six"}, tries},
		{[]string{"Phyrexian Tower", unRosheen}, tries},
		{[]string{"Phyrexian Tower", "Savannah Lions", "Mountain"}, tries},
		{[]string{"Phyrexian Tower", "Six", "Swamp"}, tries},
		{[]string{"Savannah Lions", "Swamp"}, 0},
	} {
		if asked, cast, _ := cascadeUnderLevy(t, PlayAllConfig(), "Feed the Cycle", tc.board...); asked != tc.want || cast != tc.want {
			t.Errorf("Feed the Cycle beside %v: target asked in %d and cast in %d of %d tries, want %d", tc.board, asked, cast, tries, tc.want)
		}
	}
	for _, tc := range []struct {
		card  string
		board []string
	}{
		{"Sundering Eruption", []string{"Phyrexian Tower", "Savannah Lions", "Charitable Levy"}},
		{"Sundering Eruption", []string{"Phyrexian Tower", "Savannah Lions", "Six", "Charitable Levy"}},
		{"Sundering Eruption", []string{"Phyrexian Tower", unRosheen, "Charitable Levy"}},
		{"Sundering Eruption", []string{"Phyrexian Tower", offerSpawn, "Charitable Levy"}},
		{"Sundering Eruption", []string{"Phyrexian Tower", "Llanowar Elves", "Charitable Levy", "Charitable Levy"}},
		{"Feed the Cycle", []string{"Llanowar Elves", "Phyrexian Tower", "Charitable Levy"}},
		{"Feed the Cycle", []string{"Phyrexian Tower", "Llanowar Elves", "Charitable Levy"}},
		{"Feed the Cycle", []string{"Phyrexian Tower", "Llanowar Elves", "Six", "Charitable Levy"}},
	} {
		if asked, cast, _ := cascadeUnderLevy(t, PlayAllConfig(), tc.card, tc.board...); asked != tries || cast != tries {
			t.Errorf("%s beside %v: target asked in %d and cast in %d of %d tries, want all", tc.card, tc.board, asked, cast, tries)
		}
	}
	// Bloom Tender's {G}{W} pays without a sacrifice
	for _, tc := range []struct {
		card  string
		board []string
	}{
		{"Sundering Eruption", []string{"Bloom Tender", "Phyrexian Tower", "Charitable Levy"}},
		{"Sundering Eruption", []string{"Phyrexian Tower", "Bloom Tender", "Charitable Levy", "Charitable Levy", "Savannah Lions"}},
		{"Feed the Cycle", []string{"Bloom Tender", "Phyrexian Tower", "Charitable Levy"}},
	} {
		left := 0
		asked, cast, _ := cascadeUnderLevyEach(t, PlayAllConfig(), tc.card, func(w *State) { left += w.ctrlM[0].count() }, tc.board...)
		if n := tries * (len(tc.board) + 2); tc.card != "Feed the Cycle" && left != n || asked != tries || cast != tries {
			t.Errorf("%s beside %v: target asked in %d and cast in %d of %d tries, %d permanents left, want %d", tc.card, tc.board, asked, cast, tries, left, n)
		}
	}
	for _, card := range []string{"Sundering Eruption", "Feed the Cycle"} {
		if asked, cast, _ := cascadeUnderLevy(t, PlayAllConfig(), card, "Phyrexian Tower", "Savannah Lions", "Charitable Levy", "Charitable Levy"); asked != 0 || cast != 0 {
			t.Errorf("%s with three Levys: target asked in %d and cast in %d of %d tries, want none", card, asked, cast, tries)
		}
	}
	// a creature that convokes pays once
	for _, tc := range []struct {
		card  string
		board []string
	}{
		{"Burst Lightning", []string{"Party Thrasher", "Charitable Levy"}},
		{"Orim's Chant", []string{"Party Thrasher", "Aegis Turtle", "Charitable Levy", "Charitable Levy"}},
	} {
		if asked, cast, _ := cascadeUnderLevy(t, PlayAllConfig(), tc.card, tc.board...); asked != 0 || cast != 0 {
			t.Errorf("%s beside %v: target asked in %d and cast in %d of %d tries, want none", tc.card, tc.board, asked, cast, tries)
		}
	}
	DebugFreeTargetLoose = true
	defer func() { DebugFreeTargetLoose = false }()
	if asked, cast, _ := cascadeUnderLevy(t, PlayAllConfig(), "Sundering Eruption", unRosheen); asked == 0 || cast != 0 {
		t.Errorf("without the check: target asked in %d and cast in %d tries, so the test shows nothing", asked, cast)
	}
}
