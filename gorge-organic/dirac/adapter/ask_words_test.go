package adapter

import (
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// askWords plays a's deck until an ask under kernel kind sub that keep accepts, and
// returns its prompt and labels.
func askWords(t *testing.T, a map[string]int, sub dirac.ChoiceKind, keep func(d *decision.Decision) bool) (string, []string) {
	t.Helper()
	var prompt string
	var labels []string
	b := map[string]int{"Forest": 24, "Eldrazi Repurposer": 16}
	mh3LabelGames(t, a, b, func(g *Game) bool {
		d := g.Pending()
		if g.d.Sub != sub || !keep(d) {
			return false
		}
		prompt = d.Prompt
		for _, o := range d.Options {
			labels = append(labels, o.Label)
		}
		return true
	})
	if labels == nil {
		t.Fatal("no game reached the ask")
	}
	return prompt, labels
}

// Riddle Gate Gargoyle's attack trigger asked "Choose" between two buttons that both
// read "Riddle Gate Gargoyle" (Battlesphere, 24 Dec 2026).
func TestTriggerCostSaysWhatIsPaid(t *testing.T) {
	deck := map[string]int{"Plains": 11, "Island": 11, "Riddle Gate Gargoyle": 18}
	prompt, labels := askWords(t, deck, dirac.ChGenPay, func(d *decision.Decision) bool { return len(d.Options) == 2 })
	if prompt != "Pay 2 energy?" || !slices.Equal(labels, []string{"Pay 2 energy", "Don't pay"}) {
		t.Errorf("payable: %q %q", prompt, labels)
	}
	prompt, labels = askWords(t, deck, dirac.ChGenPay, func(d *decision.Decision) bool { return len(d.Options) == 1 })
	if prompt != "You can't pay 2 energy" || !slices.Equal(labels, []string{"Continue"}) {
		t.Errorf("unpayable: %q %q", prompt, labels)
	}
}

// Voltstorm Angel's "when you do, ABILITY" is modal: its modes and its text on the
// stack both name them.
func TestReflexiveModesAreNamed(t *testing.T) {
	deck := map[string]int{"Plains": 24, "Voltstorm Angel": 16}
	text := ""
	mh3LabelGames(t, deck, map[string]int{"Forest": 40}, func(g *Game) bool {
		if g.d.Sub == dirac.ChGenPay {
			text = g.triggerText(g.kp.Stack[g.kp.NStack-1].Card, 0x81)
		}
		return text != ""
	})
	if strings.Contains(text, "ABILITY") || !strings.Contains(text, "gains vigilance and lifelink until end of turn; or Other creatures you control get +1/+1") {
		t.Errorf("trigger text: %q", text)
	}
	_, labels := askWords(t, deck, 0, func(d *decision.Decision) bool { return d.Kind == decision.KModes })
	want := []string{"Voltstorm Angel gains vigilance and lifelink until end of turn.", "Other creatures you control get +1/+1 until end of turn."}
	if !slices.Equal(labels, want) {
		t.Errorf("modes %q, want %q", labels, want)
	}
}

func TestEntersChoicesAreNamed(t *testing.T) {
	_, labels := askWords(t, map[string]int{"Island": 24, "Corrupted Shapeshifter": 16}, dirac.ChGenBranch, func(*decision.Decision) bool { return true })
	if len(labels) != 3 || labels[0] != "Corrupted Shapeshifter is a 3/3 creature with flying." {
		t.Errorf("Corrupted Shapeshifter: %q", labels)
	}
	prompt, labels := askWords(t, map[string]int{"Swamp": 10, "Boggart Trawler": 30}, dirac.ChGenPayMode, func(*decision.Decision) bool { return true })
	if !strings.HasPrefix(prompt, "As Boggart Bog enters, you may pay 3 life.") || !slices.Equal(labels, []string{"Pay 3 life", "Don't pay"}) {
		t.Errorf("Boggart Bog: %q %q", prompt, labels)
	}
}

// Costs other than energy: an unworded one read "Pay the cost".
func TestOtherTriggerCosts(t *testing.T) {
	for card, want := range map[string]string{"Party Thrasher": "Discard a card", "Fetid Gargantua": "Draw 2 cards", "Vampire Gourmand": "Sacrifice another creature", "Ral and the Implicit Maze": "Discard a card"} {
		_, labels := askWords(t, map[string]int{"Swamp": 9, "Mountain": 9, "Forest": 4, "Island": 4, card: 18}, dirac.ChGenPay, func(d *decision.Decision) bool { return len(d.Options) == 2 })
		if !slices.Equal(labels, []string{want, "Don't"}) {
			t.Errorf("%s: %q", card, labels)
		}
	}
}

func TestSpellAmountsAreNamed(t *testing.T) {
	deck := map[string]int{"Mountain": 22, "Galvanic Discharge": 18}
	prompt, _ := askWords(t, deck, dirac.ChGenNumber, func(*decision.Decision) bool { return true })
	if prompt != "Choose the amount of energy to pay" {
		t.Errorf("amount: %q", prompt)
	}
	_, labels := askWords(t, deck, dirac.ChGenPayMode, func(d *decision.Decision) bool { return len(d.Options) == 2 })
	if !slices.Equal(labels, []string{"Pay that much energy", "Don't pay"}) {
		t.Errorf("payment: %q", labels)
	}
}

// TestAsksAreAnswerable: no optional payment or search of a mixed game offers two options
// with the same words.
func TestAsksAreAnswerable(t *testing.T) {
	a := map[string]int{"Plains": 6, "Island": 5, "Mountain": 6, "Swamp": 5, "Riddle Gate Gargoyle": 4, "Conduit Goblin": 4, "Voltstorm Angel": 3, "Guide of Souls": 4, "Vampire Gourmand": 3}
	b := map[string]int{"Forest": 10, "Swamp": 7, "The Hunger Tide Rises": 6, "Horrid Shadowspinner": 4, "Fetid Gargantua": 5, "Basking Broodscale": 4, "Disciple of Freyalise": 4}
	n := 0
	mh3LabelGames(t, a, b, func(g *Game) bool {
		d := g.Pending()
		if g.d.Sub != dirac.ChGenPay && g.d.Sub != dirac.ChGenKczZone {
			return false
		}
		n++
		seen := map[string]bool{}
		for _, o := range d.Options {
			if seen[o.Label] {
				t.Errorf("%q offers %q twice", d.Prompt, o.Label)
			}
			seen[o.Label] = true
		}
		return t.Failed() || n == 30
	})
}

// Aether Spike asks its caster for energy and then the other player for mana. The
// second ask must not repeat the first one's cost.
func TestSecondPayersCostIsNotTheFirsts(t *testing.T) {
	mh3LabelGames(t, map[string]int{"Island": 22, "Aether Spike": 18}, map[string]int{"Forest": 22, "Nyxborn Hydra": 18}, func(g *Game) bool {
		if g.d.Sub != dirac.ChGenPayMode || g.d.Player != 1 {
			return false
		}
		for _, o := range g.Pending().Options {
			if strings.Contains(o.Label, "energy") {
				t.Errorf("the spell's controller is asked to %q", o.Label)
			}
		}
		return true
	})
}

func TestCostWords(t *testing.T) {
	for c, want := range map[string]string{
		"PayEnergy<2>":    "Pay 2 energy",
		"1 G":             "Pay {1}{G}",
		"{3}":             "Pay {3}",
		"PayLife<3>":      "Pay 3 life",
		"Discard<1/Card>": "Discard a card",
		"Discard<1/Hand>": "Discard your hand",
		"Sac<1/Permanent.nonLand/nonland permanent>": "Sacrifice a nonland permanent",
		"Sac<1/Creature.Other/another creature>":     "Sacrifice another creature",
		"Sac<1/CARDNAME>":                            "Sacrifice this permanent",
		// nothing false: a filter or a variable the words would lose
		"Discard<1/Random>":          payTheCost,
		"Discard<1/Card.nonLand>":    payTheCost,
		"ExileFromGrave<1/CARDNAME>": payTheCost,
		"N":                          payTheCost,
		"Mandatory PayEnergy<N>":     "Pay that much energy",
	} {
		if got := costWords(c); got != want {
			t.Errorf("%s: %q, want %q", c, got, want)
		}
	}
}

func TestAbilityWords(t *testing.T) {
	reg := testutil.CorpusRegistry(t)
	for name, want := range map[string]string{
		"Depth Defiler":        "When you cast this spell, choose one. If CARDNAME was kicked, choose both instead — Return target creature to its owner's hand; or Target player draws two cards, then discards a card.",
		"Genku, Future Shaper": "Whenever another nontoken permanent you control leaves the battlefield, create a creature token with one of the following characteristics — choose one — 2/2 white Fox with vigilance; or 1/2 blue Moonfolk with flying; or 1/1 black Rat with lifelink.",
	} {
		c, ok := reg.Lookup(name)
		if !ok {
			t.Fatal(name)
		}
		f := c.Faces[0]
		if got := expandAbility(f, f.Triggers[0].ParamStr(cards.PKTriggerDescription)); got != want {
			t.Errorf("%s:\n%q, want\n%q", name, got, want)
		}
	}
	// No card's text keeps script in it, or two full stops.
	n := 0
	for _, c := range reg.AllCards() {
		for _, f := range c.Faces {
			for i := range f.Triggers {
				raw := f.Triggers[i].ParamStr(cards.PKTriggerDescription)
				if !strings.Contains(raw, "ABILITY") {
					continue
				}
				n++
				got := expandAbility(f, raw)
				for _, bad := range []string{"Count$", "ABILITY", "..", ".).", "choose X", "choose Y"} {
					if strings.Contains(got, bad) {
						t.Errorf("%s: %q has %q", f.Name, got, bad)
					}
				}
			}
		}
	}
	if n < 50 {
		t.Errorf("only %d modal triggers read", n)
	}
	if got := named("NICKNAME deals 3 damage. CARDNAME stays.", "Breya, Etherium Shaper"); got != "Breya deals 3 damage. Breya, Etherium Shaper stays." {
		t.Error(got)
	}
}
