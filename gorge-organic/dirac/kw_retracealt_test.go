package dirac

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// retraceAltCase is one board of p0's main phase beside Six ("During your turn,
// nonland permanent cards in your graveyard have retrace."): is card's cast from
// the graveyard of this kind on the menu, and what does it do.
type retraceAltCase struct {
	name               string
	board, hand, grave []string
	card               string
	want               bool
	pick               map[ChoiceKind]string // the card a question of this kind is answered with; else the first option (X: the largest)
	tapped             int                   // mana paid: the lands tapped
	drawn              uint8                 // cards drawn
	promise            bool                  // the gift is promised
	check              func(t *testing.T, s *State, id map[string]CardID)
}

// runRetraceAlts plays each case's way (is names its action) on both play menus,
// and checks that a recorded game's surface lists it only where gorge does.
func runRetraceAlts(t *testing.T, is func(a Action) bool, gorge bool, cases []retraceAltCase) {
	t.Helper()
	for _, tc := range cases {
		narrow, wide := PlayConfig(), PlayAllConfig()
		rec := PlayConfig()
		rec.PlanFees = false
		for name, cfg := range map[string]Config{"narrow": narrow, "wide": wide, "recorded": rec} {
			t.Run(tc.name+"/"+name, func(t *testing.T) {
				cfg.NoElide = true
				sc, id := offerScen(t, cfg, tc.board, tc.hand, tc.grave)
				s := sc.s
				var d Decision
				a, got := offeredAction(s, &d, func(a Action) bool {
					return is(a) && s.objs[Obj(a.Source())].card == id[tc.card] && s.objs[Obj(a.Source())].zone == kop.ZoneGraveyard
				})
				want := tc.want && (gorge || name != "recorded")
				if got != want {
					t.Fatalf("offered %v, want %v", got, want)
				}
				if !got {
					return
				}
				hand, undos, discards := s.pl[0].handN, s.undos, 0
				for s.Apply(a); ; s.Apply(a) {
					s.StepInto(&d)
					if d.Kind == DkNone || d.Kind == DkPriority && s.sp == 0 {
						break
					}
					a = d.Options[0]
					if d.Kind == DkPriority {
						a = MakeAction(AkPass, 0, 0, 0)
						continue
					}
					if d.Sub == ChGenGift && tc.promise {
						a = d.Options[1]
					}
					if d.Sub == ChX {
						a = d.Options[d.N-1]
					}
					if d.Sub == ChCostDiscard {
						discards++
						for _, x := range d.Options[:d.N] {
							if !s.k().cards[s.objs[Obj(x.Source())].card].land {
								t.Errorf("a nonland card may be discarded for retrace")
							}
						}
					}
					for _, x := range d.Options[:d.N] {
						o := Obj(x.Source())
						if d.Kind == DkTarget {
							o = Obj(x.Target())
						}
						if n, ok := tc.pick[d.Sub]; ok && int(o) < len(s.objs) && s.objs[o].card == id[n] {
							a = x
							break
						}
					}
				}
				if r := s.StallReason(); r != 0 {
					t.Fatalf("stall %q", StallName(r))
				}
				if s.undos != undos {
					t.Fatal("the cast was taken back")
				}
				if discards != 1 || s.pl[0].handN != hand-1+tc.drawn {
					t.Errorf("%d discards, hand %d -> %d: want one land discarded, %d drawn", discards, hand, s.pl[0].handN, tc.drawn)
				}
				if cardIn(s, id["Forest"], kop.ZoneGraveyard) == nil {
					t.Error("the discarded Forest is not in the graveyard")
				}
				tapped := 0
				for m := s.ctrlM[0]; m.any(); m = m.rest() {
					if sl := m.first(); s.k().cards[s.cardAt(sl)].land && s.perms[sl].flags&pfTapped != 0 {
						tapped++
					}
				}
				if tapped != tc.tapped {
					t.Errorf("%d lands tapped, want %d", tapped, tc.tapped)
				}
				tc.check(t, s, id)
			})
		}
	}
}

// cardIn is the objects of card c in zone z.
func cardIn(s *State, c CardID, z kop.Zone) (out []Obj) {
	for o := range s.objs {
		if s.objs[o].card == c && s.objs[o].zone == z {
			out = append(out, Obj(o))
		}
	}
	return out
}

// lands is board with n more of land.
func lands(n int, land string, board ...string) []string {
	for i := 0; i < n; i++ {
		board = append(board, land)
	}
	return board
}

// TestRetraceBestow: Nyxborn Unicorn's bestow {3}{W} is an alternative cost (CR
// 702.103a) and retrace's discard an additional one (CR 702.81a), so both may be
// paid for a cast from the graveyard (CR 118.9d). Enchanted creature gets +2/+2.
func TestRetraceBestow(t *testing.T) {
	is := func(a Action) bool { return a.Kind() == AkBestow && a.Target() == TCode(retraceTgt) }
	aura := func(card string, pow, tou int) func(*testing.T, *State, map[string]CardID) {
		return func(t *testing.T, s *State, id map[string]CardID) {
			six, u := cardIn(s, id["Six"], kop.ZoneBattlefield), cardIn(s, id[card], kop.ZoneBattlefield)
			if len(u) != 1 || len(six) != 1 {
				t.Fatalf("%d %s and %d Six on the battlefield", len(u), card, len(six))
			}
			k, ss, us := s.k(), s.objs[six[0]].slot, s.objs[u[0]].slot
			if s.perms[us].attached != ss || s.isCreature(k, us) {
				t.Errorf("%s: attached to %d (Six is %d), a creature %v", card, s.perms[us].attached, ss, s.isCreature(k, us))
			}
			if p, q := s.pt(k, ss); p != pow || q != tou {
				t.Errorf("Six is %d/%d, want %d/%d", p, q, pow, tou)
			}
		}
	}
	const uni, hyd, phx = "Nyxborn Unicorn", "Nyxborn Hydra", "Detective's Phoenix"
	forest := []string{"Forest"}
	runRetraceAlts(t, is, true, []retraceAltCase{
		{name: "four Plains", board: lands(4, "Plains", "Six"), hand: forest, grave: []string{uni}, card: uni, want: true, tapped: 4, check: aura(uni, 4, 6)},
		{name: "three Plains", board: lands(3, "Plains", "Six"), hand: forest, grave: []string{uni}, card: uni},
		{name: "no land in hand", board: lands(4, "Plains", "Six"), hand: []string{"Serra Angel"}, grave: []string{uni}, card: uni},
		{name: "no Six", board: lands(4, "Plains", "Serra Angel"), hand: forest, grave: []string{uni}, card: uni},
		{name: "X is 2", board: lands(4, "Forest", "Six"), hand: forest, grave: []string{hyd}, card: hyd, want: true, tapped: 4, check: aura(hyd, 4, 6)},
		{name: "beside its own permission", board: lands(1, "Mountain", "Six"), hand: forest, grave: []string{phx, "Nulldrifter"}, card: phx, want: true, tapped: 1, check: aura(phx, 4, 6)},
		{name: "evidence of 5", board: lands(1, "Mountain", "Six"), hand: forest, grave: []string{phx, "Serra Angel"}, card: phx},
	})
}

// TestRetraceEvoke: Nulldrifter's evoke {2}{U} is an alternative cost (CR 702.74a)
// beside retrace's discard. "When you cast this spell, draw two cards"; evoked,
// it is sacrificed when it enters.
func TestRetraceEvoke(t *testing.T) {
	is := func(a Action) bool { return a.Kind() == AkCast && a.Mode() == 2 && a.Target() == castEvokeTgt }
	const nd = "Nulldrifter"
	forest := []string{"Forest"}
	sacrificed := func(t *testing.T, s *State, id map[string]CardID) {
		if len(cardIn(s, id[nd], kop.ZoneGraveyard)) != 1 {
			t.Error("the evoked Nulldrifter is not back in the graveyard")
		}
	}
	runRetraceAlts(t, is, true, []retraceAltCase{
		{name: "three Islands", board: lands(3, "Island", "Six"), hand: forest, grave: []string{nd}, card: nd, want: true, tapped: 3, drawn: 2, check: sacrificed},
		{name: "two Islands", board: lands(2, "Island", "Six"), hand: forest, grave: []string{nd}, card: nd},
		{name: "no blue mana", board: lands(4, "Forest", "Six"), hand: forest, grave: []string{nd}, card: nd},
		{name: "no land in hand", board: lands(3, "Island", "Six"), hand: []string{"Serra Angel"}, grave: []string{nd}, card: nd},
		{name: "no Six", board: lands(3, "Island", "Serra Angel"), hand: forest, grave: []string{nd}, card: nd},
	})
}

// TestRetraceEmerge: "Each creature spell you cast has emerge. The emerge cost is
// equal to its mana cost" (Herigast) reaches a spell cast through retrace, and so
// does a printed emerge: the emerge cost less the sacrificed creature's mana value
// is the alternative cost (CR 702.119a), the land the additional one. Serra Angel
// ({3}{W}{W}) by sacrificing Nyxborn Unicorn (2) costs {1}{W}{W}, by Six (3) {W}{W}.
// Crabomination's emerge from artifact {5}{B}{B} by Vexing Bauble (1) is {4}{B}{B}.
func TestRetraceEmerge(t *testing.T) {
	granted := func(a Action) bool {
		return a.Kind() == AkMayFlash && a.Mode() == emergeRetrace|emergeGrantAct
	}
	printed := func(a Action) bool {
		return a.Kind() == AkMayFlash && a.Mode() == emergeRetrace
	}
	const sa, uni, crab = "Serra Angel", "Nyxborn Unicorn", "Crabomination"
	emerged := func(card, sac string) func(*testing.T, *State, map[string]CardID) {
		return func(t *testing.T, s *State, id map[string]CardID) {
			if len(cardIn(s, id[card], kop.ZoneBattlefield)) != 1 || len(cardIn(s, id[sac], kop.ZoneGraveyard)) != 1 {
				t.Errorf("%s is not on the battlefield with %s sacrificed", card, sac)
			}
		}
	}
	forest := []string{"Forest"}
	const her = "Herigast, Erupting Nullkite"
	by := func(n string) map[ChoiceKind]string { return map[ChoiceKind]string{ChCostSacrifice: n} }
	runRetraceAlts(t, granted, true, []retraceAltCase{
		{name: "sacrificing Six", board: lands(2, "Plains", "Six", her, uni), hand: forest, grave: []string{sa}, card: sa, pick: by("Six"), want: true, tapped: 2, check: emerged(sa, "Six")},
		{name: "sacrificing Herigast", board: lands(2, "Plains", "Six", her), hand: forest, grave: []string{sa}, card: sa, pick: by(her), want: true, tapped: 2, check: emerged(sa, her)},
		{name: "one Plains", board: lands(1, "Plains", "Six", her), hand: forest, grave: []string{sa}, card: sa},
		{name: "no land in hand", board: lands(2, "Plains", "Six", her), hand: []string{uni}, grave: []string{sa}, card: sa},
		{name: "no Herigast", board: lands(5, "Plains", "Six"), hand: forest, grave: []string{sa}, card: sa},
	})
	runRetraceAlts(t, printed, true, []retraceAltCase{
		{name: "printed emerge", board: lands(6, "Swamp", "Six", "Vexing Bauble"), hand: forest, grave: []string{crab}, card: crab, want: true, tapped: 6, check: emerged(crab, "Vexing Bauble")},
		{name: "printed emerge, five Swamps", board: lands(5, "Swamp", "Six", "Vexing Bauble"), hand: forest, grave: []string{crab}, card: crab},
		{name: "printed emerge, no artifact", board: lands(8, "Swamp", "Six"), hand: forest, grave: []string{crab}, card: crab},
	})
}

// TestRetraceOffspring: "You may pay an additional {2} as you cast this spell. If
// you do, when this creature enters, create a 1/1 token copy of it" (CR
// 702.175a): one more additional cost beside retrace's discard. Pawpatch Recruit
// ({G}, 2/1) costs {2}{G}.
func TestRetraceOffspring(t *testing.T) {
	is := func(a Action) bool { return a.Kind() == AkCast && a.Target() == TCode(retraceTgt) && a.Mode() == 3 }
	const pr = "Pawpatch Recruit"
	forest := []string{"Forest"}
	runRetraceAlts(t, is, false, []retraceAltCase{
		{name: "three Forests", board: lands(3, "Forest", "Six"), hand: forest, grave: []string{pr}, card: pr, want: true, tapped: 3, check: func(t *testing.T, s *State, id map[string]CardID) {
			var full, small int
			for m := s.ctrlM[0]; m.any(); m = m.rest() {
				sl := m.first()
				switch p, q := s.pt(s.k(), sl); {
				case s.k().t.Cards[s.cardAt(sl)].Name != pr:
				case p == 2 && q == 1 && s.objs[s.perms[sl].obj].of&ofToken == 0:
					full++
				case p == 1 && q == 1 && s.objs[s.perms[sl].obj].of&ofToken != 0:
					small++
				}
			}
			if full != 1 || small != 1 {
				t.Errorf("%d 2/1 cards and %d 1/1 tokens of %s, want one of each", full, small, pr)
			}
		}},
		{name: "two Forests", board: lands(2, "Forest", "Six"), hand: forest, grave: []string{pr}, card: pr},
		{name: "no land in hand", board: lands(3, "Forest", "Six"), hand: []string{"Serra Angel"}, grave: []string{pr}, card: pr},
		{name: "no Six", board: lands(3, "Forest", "Serra Angel"), hand: forest, grave: []string{pr}, card: pr},
		{name: "no offspring", board: lands(6, "Forest", "Six"), hand: forest, grave: []string{"Llanowar Elves"}, card: "Llanowar Elves"},
	})
}

// TestRetraceGrantedOffspring: "Creature spells you cast have offspring {2}"
// (Zinnia, Valley's Voice) reaches a creature spell cast through retrace. No pool
// holds Zinnia and a retrace grant, so Grizzly Bears is given retrace here.
func TestRetraceGrantedOffspring(t *testing.T) {
	deck := []cardset.Entry{{Name: "Zinnia, Valley's Voice", Count: 1}, {Name: "Grizzly Bears", Count: 1}, {Name: "Forest", Count: 10}}
	base, da, _, err := cardsettest.Set(t, "staticzones").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[base.Cards[c].Name] = c
	}
	for _, tc := range []struct {
		forests int
		zinnia  bool
		want    bool
	}{{4, true, true}, {3, true, false}, {4, false, false}} {
		tbl := *base // the card is changed on a private copy of the table
		tbl.Cards = slices.Clone(base.Cards)
		tbl.Cards[id["Grizzly Bears"]].Retrace = true
		tbl.Cards[id["Grizzly Bears"]].RetraceCost = kop.Cost{Flags: kop.CostDiscard, N: 1}
		sc := newScenTableLib(t, &tbl, id["Forest"], PlayConfig())
		if tc.zinnia {
			sc.perm(id["Zinnia, Valley's Voice"], 0)
		}
		for i := 0; i < tc.forests; i++ {
			sc.perm(id["Forest"], 0)
		}
		sc.hand(id["Forest"], 0)
		sc.grave(id["Grizzly Bears"], 0, 1)
		var d Decision
		a, got := offeredAction(sc.s, &d, func(a Action) bool {
			return a.Kind() == AkCast && a.Target() == TCode(retraceTgt) && a.Mode() == 3
		})
		if got != tc.want {
			t.Errorf("%d Forests, Zinnia %v: offered %v, want %v", tc.forests, tc.zinnia, got, tc.want)
			continue
		}
		if !got {
			continue
		}
		if !finishPlay(sc.s, a) {
			t.Fatal("the cast was taken back")
		}
		bears := map[int]int{}
		for m := sc.s.ctrlM[0]; m.any(); m = m.rest() {
			if sl := m.first(); tbl.Cards[sc.s.cardAt(sl)].Name == "Grizzly Bears" {
				bears[sc.s.power(sc.k, sl)]++
			}
		}
		if bears[2] != 1 || bears[1] != 1 || sc.s.pl[0].handN != 0 {
			t.Errorf("Grizzly Bears by power %v, %d cards in hand; want a 2/2, a 1/1 token and the land discarded", bears, sc.s.pl[0].handN)
		}
	}
}

// TestRetraceGift: "You may promise an opponent a gift as you cast this spell" (CR
// 702.174a) is asked of a retrace cast as of any other. Starforged Sword ({4}):
// promised, the opponent creates a tapped 1/1 Fish and the Sword enters and is
// attached to target creature you control (+3/+3).
func TestRetraceGift(t *testing.T) {
	is := func(a Action) bool { return a.Kind() == AkCast && a.Target() == TCode(retraceTgt) && a.Mode() == 2 }
	const sw = "Starforged Sword"
	given := func(fish, pow int) func(*testing.T, *State, map[string]CardID) {
		return func(t *testing.T, s *State, id map[string]CardID) {
			n := 0
			for m := s.ctrlM[1]; m.any(); m = m.rest() {
				if sl := m.first(); s.isCreature(s.k(), sl) && s.perms[sl].flags&pfTapped != 0 {
					n++
				}
			}
			six := s.objs[cardIn(s, id["Six"], kop.ZoneBattlefield)[0]].slot
			if n != fish || s.power(s.k(), six) != pow || len(cardIn(s, id[sw], kop.ZoneBattlefield)) != 1 {
				t.Errorf("the opponent has %d tapped creatures and Six's power is %d; want %d and %d", n, s.power(s.k(), six), fish, pow)
			}
		}
	}
	forest := []string{"Forest"}
	runRetraceAlts(t, is, false, []retraceAltCase{
		{name: "promised", board: lands(4, "Forest", "Six"), hand: forest, grave: []string{sw}, card: sw, want: true, tapped: 4, promise: true, check: given(1, 5)},
		{name: "not promised", board: lands(4, "Forest", "Six"), hand: forest, grave: []string{sw}, card: sw, want: true, tapped: 4, check: given(0, 2)},
		{name: "three Forests", board: lands(3, "Forest", "Six"), hand: forest, grave: []string{sw}, card: sw},
		{name: "no land in hand", board: lands(4, "Forest", "Six"), hand: []string{"Serra Angel"}, grave: []string{sw}, card: sw},
	})
}
