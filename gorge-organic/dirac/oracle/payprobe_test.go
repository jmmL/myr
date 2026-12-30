package oracle

import (
	"encoding/json"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
)

// TestProbePayments: a probe lists every line of a play with what it taps and
// loses. Lethal Throwdown costs {B} and a creature: with one Swamp and two
// creatures, each kills either of the three creatures.
func TestProbePayments(t *testing.T) {
	t.Parallel()
	c := &Corpus{Reg: synthReg(t)}
	pr := &PayProbe{Name: "throwdown", Card: "Lethal Throwdown", Setup: json.RawMessage(
		`{"p0":{"hand":["Lethal Throwdown"],"battlefield":["Swamp","Savannah Lions","Vampire Nighthawk"]},"p1":{"battlefield":["Serra Angel"]}}`)}
	res := c.ProbePayments(pr, func([]string) (cardset.Set, error) { return cardsettest.Set(t, "fdnblbmh3"), nil })
	if res.Err != "" || len(res.Plays) != 1 {
		t.Fatalf("error %q, plays %v", res.Err, res.Plays)
	}
	ref := map[string]int{}
	for _, card := range res.Position.Cards {
		ref[card.Name] = card.Ref
	}
	got := map[string]bool{}
	for _, ln := range res.Plays[0].Lines {
		if ln.Failed != "" || len(ln.Tapped) != 1 || ln.Tapped[0] != ref["Swamp"] || len(ln.Moved) != 2 || len(ln.Targets) != 1 {
			t.Errorf("line %+v", ln)
			continue
		}
		for _, n := range []string{"Savannah Lions", "Vampire Nighthawk"} {
			if ln.Moved[ref[n]] == "graveyard" {
				got[n+" for "+ln.Targets[0]] = true
			}
		}
	}
	if len(got) != 6 {
		t.Errorf("%d lines %v, want 2 sacrifices for each of 3 targets", len(got), got)
	}
}

// TestAskAgain: a question asked a second time is reported when it changed.
func TestAskAgain(t *testing.T) {
	t.Parallel()
	c := &Corpus{Reg: synthReg(t)}
	r, err := c.payPosition(&PayProbe{Card: "Lethal Throwdown", Setup: json.RawMessage(`{"p0":{"battlefield":["Swamp"]},"p1":{}}`)},
		func([]string) (cardset.Set, error) { return cardsettest.Set(t, "fdnblbmh3"), nil })
	if err != nil {
		t.Fatal(err)
	}
	r = r.fork(true)
	r.Step()
	if why := r.askAgain(); why != "" {
		t.Errorf("the same priority: %s", why)
	}
	r.d.N++
	if r.askAgain() == "" {
		t.Error("an option more was not reported")
	}
}

// TestProbePaymentsUsesTheBotSettings: Nethergoyf's escape is on the menu only
// with Config.OfferAll, and only Config.KeepHand leaves the Swamp for the
// {B} card in hand when a Forest can pay instead.
func TestProbePaymentsUsesTheBotSettings(t *testing.T) {
	t.Parallel()
	c := &Corpus{Reg: synthReg(t)}
	table := func([]string) (cardset.Set, error) { return cardsettest.Set(t, "fdnblbmh3"), nil }
	probe := func(card, p0 string) (map[string]PayPlay, map[string]int) {
		res := c.ProbePayments(&PayProbe{Card: card, Setup: json.RawMessage(`{"p0":` + p0 + `,"p1":{}}`)}, table)
		if res.Err != "" {
			t.Fatal(res.Err)
		}
		plays, refs := map[string]PayPlay{}, map[string]int{}
		for _, p := range res.Plays {
			plays[p.Name] = p
		}
		for _, x := range res.Position.Cards {
			refs[x.Name] = x.Ref
		}
		return plays, refs
	}
	plays, _ := probe("Nethergoyf", `{"battlefield":["Swamp","Swamp","Swamp"],"graveyard":["Nethergoyf","Juggernaut","Island","Boltwave"]}`)
	if _, ok := plays["Nethergoyf"]; !ok {
		t.Error("the escape is not on the menu: OfferAll is off")
	}
	plays, refs := probe("Campus Guide", `{"hand":["Campus Guide","Nethergoyf"],"battlefield":["Swamp","Forest","Island"]}`)
	p := plays["Campus Guide"]
	if len(p.Lines) != 1 || len(p.Lines[0].Tapped) != 2 || p.Lines[0].Tapped[0] == refs["Swamp"] {
		t.Errorf("the Swamp is tapped with Nethergoyf in hand: KeepHand is off: %+v", p)
	}
}
