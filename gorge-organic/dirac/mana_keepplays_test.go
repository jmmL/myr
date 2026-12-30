package dirac

import (
	"fmt"
	"reflect"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// keepKinds has one card for each kind of mana cost in Foundations and Modern Horizons 3, and the plays read for it with a creature
// on each side and a land still to play: "q" and the chance that the play is wanted, in quarters, then each way as its cost and "/w"
// its value. A hybrid pip is shown with both its colours.
var keepKinds = []struct {
	set  string
	zone kop.Zone
	card string
	why  string
	want string
}{
	{"fdn", kop.ZoneHand, "Burst Lightning", "kicker", "q2: {R}/w3 {4}{R}/w7"},
	{"fdn", kop.ZoneHand, "Blasphemous Edict", "alternative cost ({B} with 13 creatures out)", "q3: {3}{B}{B}/w7"},
	{"fdn", kop.ZoneHand, "Eaten Alive", "sacrifice a creature or pay {3}{B}", "q3: {B}/w3 {3}{B}{B}/w7"},
	{"fdn", kop.ZoneHand, "Exsanguinate", "{X}, at 1", "q3: {1}{B}{B}/w4"},
	{"fdn", kop.ZoneHand, "Tolarian Terror", "no reduction yet", "q3: {6}{U}/w9"},
	{"fdn", kop.ZoneHand, "Essence Scatter", "a counterspell, with nothing to counter now", "q2: {1}{U}/w4"},
	{"fdn", kop.ZoneGraveyard, "Flamewake Phoenix", "a trigger in the graveyard that asks for {R}", "q1: {R}/w2"},
	{"fdn", kop.ZoneGraveyard, "Reassembling Skeleton", "an ability in the graveyard", "q1: {1}{B}/w3"},
	{"fdn", kop.ZoneGraveyard, "Think Twice", "flashback", "q2: {2}{U}/w5"},
	{"fdn", kop.ZoneBattlefield, "Frenzied Goblin", "an attack trigger that asks for {R}", "q1: {R}/w2"},
	{"fdn", kop.ZoneBattlefield, "Quick-Draw Katana", "equip", "q1: {2}/w3"},
	{"fdn", kop.ZoneBattlefield, "Rogue's Passage", "a land's ability, which can't use its own mana", "q1: {3}{C}/w5"},
	{"fdn", kop.ZoneBattlefield, "Burnished Hart", "sacrifice as part of the cost", "q1: {3}/w4"},
	{"fdn", kop.ZoneBattlefield, "Muldrotha, the Gravetide", "casts from the graveyard by permission", "Dwynen's Elite q3: {1}{G}/w4"},
	{"fdnblbmh3", kop.ZoneHand, "Bountiful Landscape", "cycling a land", "q1: {U}{R}{G}/w4"},
	{"fdnblbmh3", kop.ZoneHand, "Decree of Justice", "{X}{X} and cycling", "q3: {4}{W}{W}/w6 {2}{W}/w4"},
	{"fdnblbmh3", kop.ZoneHand, "Drownyard Lurker", "cycling", "q3: {7}/w9 {2}{U}/w4"},
	{"fdnblbmh3", kop.ZoneHand, "Angel of the Ruins", "plainscycling", "q3: {5}{W}{W}/w9 {2}/w3"},
	{"fdnblbmh3", kop.ZoneHand, "Nyxborn Unicorn", "bestow", "q3: {1}{W}/w4 {3}{W}/w6"},
	{"fdnblbmh3", kop.ZoneHand, "Voidpouncer", "kicker", "q3: {1}{R}/w4 {3}{R}{C}/w7"},
	{"fdnblbmh3", kop.ZoneHand, "Twisted Riddlekeeper", "emerge", "q3: {8}/w10 {5}{U}{C}/w9"},
	{"fdnblbmh3", kop.ZoneHand, "Consign to Memory", "replicate", "q2: {U}/w3 {1}{U}/w4"},
	{"fdnblbmh3", kop.ZoneHand, "Collective Resistance", "escalate", "q2: {1}{G}/w4 {1}{G}{G}/w5"},
	{"fdnblbmh3", kop.ZoneHand, "Fangs of Kalonia", "overload", "q3: {1}{G}/w4 {4}{G}{G}/w8"},
	{"fdnblbmh3", kop.ZoneHand, "Frogmyr Enforcer", "prototype", "q3: {7}/w9 {3}{R}/w6"},
	{"fdnblbmh3", kop.ZoneHand, "Gravedig", "entwine", "q3: {1}{B}/w4 {3}{B}/w6"},
	{"fdnblbmh3", kop.ZoneHand, "Nulldrifter", "evoke", "q3: {7}/w9 {2}{U}/w5"},
	{"fdnblbmh3", kop.ZoneHand, "Ondu Knotmaster", "adventure", "q3: {2}{W}{B}/w6 {W}{B}/w4"},
	{"fdnblbmh3", kop.ZoneHand, "Boggart Trawler", "a spell that can be a land instead", "q3: {2}{B}/w5"},
	{"fdnblbmh3", kop.ZoneHand, "Drowner of Truth", "hybrid", "q3: {5}{UG}{UG}/w9"},
	{"fdnblbmh3", kop.ZoneHand, "Expel the Unworthy", "kicker", "q3: {1}{W}/w4 {3}{W}{W}/w7"},
	{"fdnblbmh3", kop.ZoneGraveyard, "Phlage, Titan of Fire's Fury", "escape", "q3: {W}{W}{R}{R}/w6"},
	{"fdnblbmh3", kop.ZoneGraveyard, "Retrofitted Transmogrant", "an ability in the graveyard", "q1: {3}{B}/w5"},
	{"fdnblbmh3", kop.ZoneGraveyard, "Fanatic of Rhonas", "eternalize", "q1: {2}{G}{G}/w5"},
	{"fdnblbmh3", kop.ZoneGraveyard, "Molten Gatekeeper", "unearth", "q1: {R}/w2"},
	{"fdnblbmh3", kop.ZoneGraveyard, "Deep Analysis", "flashback with life", "q3: {1}{U}/w4"},
	{"fdnblbmh3", kop.ZoneBattlefield, "Envoy of the Ancestors", "outlast", "q1: {W}/w2"},
	{"fdnblbmh3", kop.ZoneBattlefield, "Etherium Pteramander", "adapt", "q1: {6}{B}/w8"},
	{"fdnblbmh3", kop.ZoneBattlefield, "Monumental Henge", "a land's ability", "q1: {1}{W}{W}{W}/w5"},
	{"fdnblbmh3", kop.ZoneBattlefield, "Springheart Nantuko", "a landfall trigger that asks for {1}{G}", "q1: {1}{G}/w3"},
}

func (y *keepWay) String() string {
	s, generic := "", int(y.total)
	for i, m := range y.pips[:y.np] {
		n := int(y.need[m])
		for _, sub := range y.pips[:i] {
			if sub&^m == 0 {
				n -= int(y.need[sub])
			}
		}
		pip := ""
		for c := range 6 {
			if m>>c&1 != 0 {
				pip += string("WUBRGC"[c])
			}
		}
		s += strings.Repeat("{"+pip+"}", n)
		generic -= n
	}
	if generic > 0 {
		s = fmt.Sprintf("{%d}", generic) + s
	}
	return fmt.Sprintf("%s/w%d", s, y.w)
}

// keepScen is a scene of seat 0's main phase with three Plains and a creature on each side, and the ids of names.
func keepScen(t *testing.T, set string, names ...string) (*scen, map[string]CardID) {
	t.Helper()
	bear := map[string]string{"fdn": "Dwynen's Elite", "fdnblbmh3": "Gnarlid Colony"}[set]
	deck := []cardset.Entry{{Name: "Plains", Count: 40}, {Name: bear, Count: 4}}
	for _, n := range names {
		deck = append(deck, cardset.Entry{Name: n, Count: 4})
	}
	tbl, da, _, err := cardsettest.Set(t, set).Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	sc := newScenTableLib(t, tbl, id["Plains"], Config{NoElide: true, KeepBest: 1})
	sc.perm(id[bear], 0)
	sc.perm(id[bear], 1)
	for range 3 {
		sc.perm(id["Plains"], 0)
	}
	return sc, id
}

// keepRead lists seat 0's plays, the ones of card without its name.
func keepRead(sc *scen, card string) string {
	var l keepList
	sc.s.keepPlays(sc.k, 0, NoObj, &l)
	var out []string
	for i := range l.plays {
		x := &l.plays[i]
		p := fmt.Sprintf("q%d:", x.q)
		if n := sc.k.t.Cards[sc.s.objs[x.o].card].Name; n != card {
			p = n + " " + p
		}
		for j := range x.ways {
			p += " " + x.ways[j].String()
		}
		out = append(out, p)
	}
	return strings.Join(out, "; ")
}

func TestKeepPlays(t *testing.T) {
	for _, c := range keepKinds {
		t.Run(c.card+": "+c.why, func(t *testing.T) {
			sc, id := keepScen(t, c.set, c.card)
			switch c.zone {
			case kop.ZoneHand:
				sc.hand(id[c.card], 0)
				if c.why == "entwine" {
					sc.grave(id["Gnarlid Colony"], 0, 1) // its second mode's target
				}
			case kop.ZoneGraveyard:
				sc.grave(id[c.card], 0, 1)
				if c.why == "escape" {
					sc.grave(id["Gnarlid Colony"], 0, 5)
				}
			default:
				sc.hand(id["Plains"], 0) // for landfall
				if c.card == "Muldrotha, the Gravetide" {
					sc.grave(id["Dwynen's Elite"], 0, 1)
				}
				sc.s.perms[sc.slot(sc.perm(id[c.card], 0))].flags &^= pfTapped | pfSick
			}
			before := new(State)
			before.CopyFrom(sc.s)
			if got := keepRead(sc, c.card); got != c.want {
				t.Errorf("read  %s\nwant %s", got, c.want)
			}
			if !reflect.DeepEqual(before, sc.s) {
				t.Error("reading the plays changed the game")
			}
		})
	}
}

// TestKeepPlaysReduced reads Tolarian Terror with three instants in the graveyard, which take {3} off it.
func TestKeepPlaysReduced(t *testing.T) {
	sc, id := keepScen(t, "fdn", "Tolarian Terror", "Essence Scatter")
	sc.hand(id["Tolarian Terror"], 0)
	sc.grave(id["Essence Scatter"], 0, 3)
	if got, want := keepRead(sc, "Tolarian Terror"), "q3: {3}{U}/w9"; got != want {
		t.Errorf("read %s, want %s", got, want)
	}
}

// TestKeepWard pays ward {2} for a Stab on Cackling Prowler, with Fleeting Distraction {U} in hand: the Island must stay.
func TestKeepWard(t *testing.T) {
	for _, on := range []uint8{0, 1} {
		sc, id := keepScen(t, "fdn", "Stab", "Cackling Prowler", "Fleeting Distraction", "Island", "Swamp")
		sc.s.pl[0].landsPlayed = 1
		sc.s.keepM = on << 4
		for m := sc.s.ctrlM[0]; m.any(); m = m.rest() { // the Plains must come after the Island
			sc.s.perms[m.first()].flags |= pfTapped
		}
		sc.perm(id["Swamp"], 0)
		island := sc.perm(id["Island"], 0)
		sc.perm(id["Plains"], 0)
		sc.perm(id["Plains"], 0)
		prowler := sc.perm(id["Cackling Prowler"], 1)
		stab := sc.hand(id["Stab"], 0)
		sc.hand(id["Fleeting Distraction"], 0)
		sc.do(t, AkCast, TCode(stab), scAny)
		for d := sc.s.Step(); d.Sub != ChWardPay; d = sc.s.Step() {
			if d.Kind == DkPriority {
				sc.do(t, AkPass, scAny, scAny)
			} else {
				sc.do(t, AkTarget, scAny, TCode(prowler))
			}
		}
		d := sc.s.Step()
		sc.s.Apply(d.Options[slices.IndexFunc(d.Options[:d.N], func(a Action) bool { return a.Mode() == 1 })])
		if sc.s.Step(); sc.s.sp != 1 {
			t.Fatal("Stab was countered: the ward cost was not paid")
		}
		if up := sc.s.perms[sc.slot(island)].flags&pfTapped == 0; up != (on == 1) {
			t.Errorf("KeepBest %d: Island untapped %v", on, up)
		}
	}
}

// TestKeepTapCost activates Revelsong Horn ({1}, {T}, tap a creature) with Llanowar Elves and two Swamps, and two cards of {B}{B} in hand
// that want the Swamps left: the Elves can't both make the {1} and be the creature tapped.
func TestKeepTapCost(t *testing.T) {
	sc, id, objs := ksacScen(t, Config{NoElide: true, KeepBest: 1}, "Revelsong Horn", "Llanowar Elves", "Swamp", "Swamp")
	sc.hand(id["Basal Thrull"], 0)
	sc.hand(id["Basal Thrull"], 0)
	tapped := func() (n int) {
		for _, o := range objs {
			if sc.s.perms[sc.slot(o)].flags&pfTapped != 0 {
				n++
			}
		}
		return n
	}
	sc.do(t, AkActivate, TCode(objs[0]), scAny)
	for d := sc.s.Step(); d.Kind != DkPriority; d = sc.s.Step() {
		sc.s.Apply(d.Options[0])
	}
	if n := tapped(); sc.s.sp != 1 || n != 3 {
		t.Errorf("%d abilities on the stack, %d permanents tapped, want 1 and 3", sc.s.sp, n)
	}
}
