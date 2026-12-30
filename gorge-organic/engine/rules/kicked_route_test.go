package rules

import (
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/engine/state"
)

// playKickAmounts begins the free cast an effect makes of a Wastescape
// Battlemage in exile, with lands on the caster's battlefield, and returns the
// kicker answers it offers (nil: no kicker question).
func playKickAmounts(t *testing.T, lands ...string) (*Engine, []int) {
	t.Helper()
	return playKickAmountsOf(t, "Wastescape Battlemage", 0, lands...)
}

// playKickAmountsOf is playKickAmounts for another card; with energy, the caster
// has that much and the cast costs its mana value in it (Amped Raptor).
func playKickAmountsOf(t *testing.T, card string, energy int32, board ...string) (*Engine, []int) {
	t.Helper()
	e := handEngine(t)
	for _, l := range board {
		putOnBattlefield(t, e, 0, corpusCard(t, l))
	}
	free, playCost := true, ""
	if energy > 0 {
		e.emit(events.Event{Kind: events.PlayerCounterChange, Player: 0, Counter: "ENERGY", Amount: energy})
		free, playCost = false, "PayEnergy<ConvertedManaCost>"
	}
	o := e.G.AddObject(corpusCard(t, card), 0)
	o.Zone = state.ZExile
	e.G.SetZone(state.ZExile, 0, append(slices.Clone(e.G.Zone(state.ZExile, 0)), o.ID))
	e.pending = nil
	e.beginPlay(0, o.ID, free, playCost, false, false, "")
	if !e.PlayKickerAsk() {
		return e, nil
	}
	var got []int
	for _, opt := range e.Pending().Options {
		got = append(got, opt.Amount)
	}
	return e, got
}

// TestPlayKickAskOffersWhatCanBePaid: a cast an effect makes asks for the
// kicker, and lists only the kicked versions the caster's lands pay (CR 118.9d,
// 601.2b, 702.33b).
func TestPlayKickAskOffersWhatCanBePaid(t *testing.T) {
	t.Parallel()
	for _, c := range []struct {
		lands []string
		want  []int
	}{
		{nil, nil},
		{[]string{"Island"}, nil},
		{[]string{"Forest"}, []int{0, 1}},
		{[]string{"Island", "Wastes"}, []int{0, 2}},
		{[]string{"Forest", "Island"}, []int{0, 1, 2}},
		{[]string{"Forest", "Island", "Wastes"}, []int{0, 1, 2, 3}},
	} {
		if _, got := playKickAmounts(t, c.lands...); !slices.Equal(got, c.want) {
			t.Errorf("lands %v: kicker answers %v, want %v", c.lands, got, c.want)
		}
	}
}

// TestPlayKickAnswer: the answer sets the pending cast's kicker and its cost.
func TestPlayKickAnswer(t *testing.T) {
	t.Parallel()
	for n, want := range map[int]struct {
		kick string
		mana int32
	}{0: {"", 0}, 1: {"kicked1", 1}, 2: {"kicked2", 2}, 3: {"kickedboth", 3}} {
		e, _ := playKickAmounts(t, "Forest", "Island", "Wastes")
		answerPlayKick(e, e.cast, n)
		c := e.cast.cost
		got := c.Generic
		for _, m := range c.Colored {
			got += m
		}
		if e.cast.kick != want.kick || got != want.mana {
			t.Errorf("answer %d: kick %q for %d mana, want %q for %d", n, e.cast.kick, got, want.kick, want.mana)
		}
	}
}

// TestPlayKickAskCountsEveryPayment: the kicker is offered when any way through
// the payment pays it: mana abilities with other costs, convoke, and energy the
// cast itself does not need (CR 601.2f-h, 702.51a, 107.14).
func TestPlayKickAskCountsEveryPayment(t *testing.T) {
	t.Parallel()
	const burst, battlemage = "Burst Lightning", "Wastescape Battlemage"
	for _, c := range []struct {
		name, card string
		energy     int32
		board      []string
		want       []int
	}{
		{"Tower's sacrifice", burst, 0, []string{"Phyrexian Tower", "Ornithopter", "Wastes", "Wastes"}, []int{0, 1}},
		{"Tower, nothing to sacrifice", burst, 0, []string{"Phyrexian Tower", "Wastes", "Wastes"}, nil},
		{"Tower taps once", burst, 0, []string{"Phyrexian Tower", "Ornithopter", "Wastes"}, nil},
		{"Goggles", burst, 0, []string{"Pyromancer's Goggles", "Wastes", "Wastes", "Wastes"}, []int{0, 1}},
		{"convoke", burst, 0, []string{"Party Thrasher", "Grizzly Bears", "Wastes", "Wastes"}, []int{0, 1}},
		{"convoke, one short", burst, 0, []string{"Party Thrasher", "Grizzly Bears", "Wastes"}, nil},
		{"convoked or sacrificed", burst, 0, []string{"Party Thrasher", "Phyrexian Tower", "Wastes"}, nil},
		{"convoked and sacrificed", burst, 0, []string{"Party Thrasher", "Grizzly Bears", "Phyrexian Tower", "Wastes"}, []int{0, 1}},
		{"energy to spare", battlemage, 3, []string{"Solar Transformer", "Wastes"}, []int{0, 1, 2}},
		{"energy the cast needs", battlemage, 2, []string{"Solar Transformer", "Wastes"}, nil},
	} {
		if _, got := playKickAmountsOf(t, c.card, c.energy, c.board...); !slices.Equal(got, c.want) {
			t.Errorf("%s: kicker answers %v, want %v", c.name, got, c.want)
		}
	}
}

// TestPlayKickPaidWithPhyrexianTower plays the kicked cast to its end on the
// Tower's {B}{B} (CR 601.2g).
func TestPlayKickPaidWithPhyrexianTower(t *testing.T) {
	t.Parallel()
	for _, sc := range []string{
		`{"name":"kicker-paid-with-phyrexian-towers-sacrifice","cr":["118.8","702.33a","118.9d","601.2b","601.2g"],"why":"Phyrexian Tower's sacrifice makes {B}{B} while the spell is cast: with two lands that pays {4}.","setup":{"p0":{"battlefield":["Phyrexian Tower","Ornithopter","Wastes","Wastes"],"hand":["Annoyed Altisaur"],"library_top":["Burst Lightning"]},"p1":{}},"steps":[{"op":"cast","seat":0,"card":"p0:Annoyed Altisaur","mana":"CCCCCGG"},{"op":"resolve","answers":[{"kind":"any","pick":["yes"]},{"kind":"any","pick":["Kicked"]},{"kind":"any","pick":["Activate Phyrexian Tower for mana"]},{"kind":"any","pick":["Sacrifice a creature: Add BB"]}],"targets":["p1"]}],"expect":[{"life":{"p1":16}},{"card":"p0:Ornithopter","zone":"graveyard"}]}`,
		`{"name":"a-mana-creature-taps-and-then-feeds-the-tower","cr":["118.8","702.33a","118.9d","601.2b","601.2g"],"why":"The Tower's {B}{B} and two lands pay {4}; a creature that is itself a mana source may tap first and be sacrificed after.","setup":{"p0":{"battlefield":["Phyrexian Tower","Llanowar Elves","Wastes"],"hand":["Annoyed Altisaur"],"library_top":["Burst Lightning"]},"p1":{}},"steps":[{"op":"cast","seat":0,"card":"p0:Annoyed Altisaur","mana":"CCCCCGG"},{"op":"resolve","answers":[{"kind":"any","pick":["yes"]},{"kind":"any","pick":["Kicked"]},{"kind":"any","pick":["Activate Llanowar Elves for mana"]},{"kind":"any","pick":["Activate Phyrexian Tower for mana"]},{"kind":"any","pick":["Sacrifice a creature: Add BB"]}],"targets":["p1"]}],"expect":[{"life":{"p1":16}},{"card":"p0:Llanowar Elves","zone":"graveyard"}]}`,
	} {
		playRuleScenario(t, sc)
	}
}
