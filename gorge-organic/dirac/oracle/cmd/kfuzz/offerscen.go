package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/engine/cards"
)

// -gen-offer-scenarios (exp 281, design C): write one scripted start per
// supported card of the -synth (or -set) pool into the -scenario directory,
// built so that every option the card's script owes is offered on the first
// turn: the card in its controller's hand, on the battlefield when it is a
// permanent, and in the graveyard, beside untapped lands of every colour and
// {C}, a creature of each side, a noncreature artifact and enchantment on the
// opponent's side to target, and seven cards of the card types in each
// graveyard (threshold, delirium, graveyard targets). The run itself is the
// ordinary -scenario run with -offers: a key the summary still lists as never
// offered after these starts is a suspect for both engines. Rarely reachable
// conditions (energy, a basic to search for, the opponent's life lost) are
// per-card overrides, not generated.
var genOfferScenarios = flag.Bool("gen-offer-scenarios", false, "with -scenario <dir> and -synth/-set: write one forced-position start per supported pool card into <dir> (exp 281 offer coverage; -gen-cards limits the cards) and exit")

var genCards = flag.String("gen-cards", "", "with -gen-offer-scenarios: a file of card names, one a line, to write starts for (default: every supported card of the pool)")

// offerScenLands is the land base each seat starts with: two of each basic
// and two Wastes (or Snow-Covered Wastes: {C}) when the pool plays them, untapped, enough for most of
// a set's costs.
func offerScenLands(set cardset.Set) []string {
	ls := []string{"Plains", "Plains", "Island", "Island", "Swamp", "Swamp", "Mountain", "Mountain", "Forest", "Forest"}
	for _, w := range []string{"Wastes", "Snow-Covered Wastes"} {
		if _, ok := set.Lookup(w); ok {
			return append(ls, w, w)
		}
	}
	return ls
}

// offerScenFixtures are the pool's plainest cards of each role, chosen once.
type offerScenFixtures struct {
	creature, artifact, enchantment string
	grave                           []string
}

// plainness is how much a fixture card does: fewer abilities and triggers
// first, so a target or a graveyard card adds as few options as possible.
func plainness(c *cards.Card) int {
	n := 0
	for _, f := range c.Faces {
		if f != nil {
			n += len(f.Abilities) + len(f.Triggers) + len(f.Statics) + len(f.Keywords)
		}
	}
	return n*10 + len(c.Faces)
}

func pickFixtures(reg *cards.Registry, names []string) offerScenFixtures {
	best := map[string]string{}
	score := map[string]int{}
	consider := func(role, n string, c *cards.Card) {
		if p := plainness(c); best[role] == "" || p < score[role] || (p == score[role] && n < best[role]) {
			best[role], score[role] = n, p
		}
	}
	for _, n := range names {
		c, ok := reg.Lookup(n)
		if !ok || len(c.Faces) != 1 || c.Faces[0] == nil {
			continue
		}
		f := c.Faces[0]
		if strings.Contains(f.ManaCost, "X") || isLegendary(f) {
			continue
		}
		switch {
		case f.IsLand():
		case f.HasTypeWord("Creature") && !f.HasTypeWord("Artifact"):
			consider("creature", n, c)
		case f.HasTypeWord("Artifact") && !f.HasTypeWord("Creature"):
			consider("artifact", n, c)
		case f.HasTypeWord("Enchantment") && !f.HasTypeWord("Creature") && !f.HasTypeWord("Aura"):
			consider("enchantment", n, c)
		case f.HasTypeWord("Instant"):
			consider("instant", n, c)
		case f.HasTypeWord("Sorcery"):
			consider("sorcery", n, c)
		}
	}
	fx := offerScenFixtures{creature: best["creature"], artifact: best["artifact"], enchantment: best["enchantment"]}
	for _, r := range []string{"creature", "instant", "sorcery", "artifact", "enchantment"} {
		if best[r] != "" {
			fx.grave = append(fx.grave, best[r])
		}
	}
	for len(fx.grave) < 6 {
		fx.grave = append(fx.grave, "Island")
	}
	fx.grave = append(fx.grave, "Forest") // a land: delirium's fifth type
	return fx
}

func isLegendary(f *cards.Face) bool { return f.IsLegendary() }

// graveyardReplacement reports a replacement of a move to a graveyard
// (Necrodominance, Rest in Peace).
func graveyardReplacement(f *cards.Face) bool {
	for _, r := range f.Repls {
		if r.Event == "Moved" && strings.Contains(r.Params["Destination"], "Graveyard") {
			return true
		}
	}
	return false
}

// selfEntryReplacement reports a replacement of the card's own move to the
// battlefield (an "as it enters" choice or copy).
func selfEntryReplacement(f *cards.Face) bool {
	for _, r := range f.Repls {
		if r.Event == "Moved" && strings.Contains(r.Params["ValidCard"], "Card.Self") && strings.Contains(r.Params["Destination"], "Battlefield") {
			return true
		}
	}
	return false
}

// offerScenario is the forced-position start of card n.
func offerScenario(reg *cards.Registry, lands []string, n string, fx offerScenFixtures) (oracle.Scenario, bool) {
	c, ok := reg.Lookup(n)
	if !ok || len(c.Faces) == 0 || c.Faces[0] == nil {
		return oracle.Scenario{}, false
	}
	f := c.Faces[0]
	p0 := oracle.ScenarioSeat{Hand: []string{n}, Battlefield: append([]string(nil), lands...), Graveyard: append([]string{n}, fx.grave...)}
	p1 := oracle.ScenarioSeat{Battlefield: append([]string(nil), lands...), Graveyard: append([]string(nil), fx.grave...)}
	if fx.creature != "" {
		p0.Battlefield = append(p0.Battlefield, fx.creature)
		p1.Battlefield = append(p1.Battlefield, fx.creature)
	}
	for _, x := range []string{fx.artifact, fx.enchantment} {
		if x != "" {
			p1.Battlefield = append(p1.Battlefield, x)
		}
	}
	// a permanent's battlefield abilities need it in play (a legend too:
	// the copy in hand is Grandeur's "another card named"); an Aura is left to
	// its cast, and so is a card whose own replacement makes an as-enters
	// choice, which placement cannot answer and the loader does not refuse
	// (Corrupted Shapeshifter: placed, gorge applies a choice the kernel does not)
	if !f.HasTypeWord("Instant") && !f.HasTypeWord("Sorcery") && !f.HasTypeWord("Aura") && !selfEntryReplacement(f) {
		p0.Battlefield = append(p0.Battlefield, n)
		if graveyardReplacement(f) {
			// placed beside it, the graveyard cards meet its replacement:
			// the kernel's setup applies it and gorge's does not
			// (Necrodominance), so the start leaves the graveyards to play
			p0.Graveyard, p1.Graveyard = nil, nil
		}
	}
	var keys []string
	for _, k := range oracle.CoverageKeys(c) {
		if strings.Contains(k, "/a") {
			keys = append(keys, k)
		}
	}
	return oracle.Scenario{Format: "gorge-start-1", Focus: n, Keys: keys, Players: 2, Active: 0, MaxTurns: 4,
		Filler: "basics", Opponent: "passive", Seats: map[string]oracle.ScenarioSeat{"p0": p0, "p1": p1}}, true
}

// loadable is sc's JSON when the run's loader accepts it.
func loadable(c *oracle.Corpus, set cardset.Set, sc oracle.Scenario) ([]byte, error) {
	b, err := json.Marshal(sc)
	if err != nil {
		return nil, err
	}
	for _, p := range sc.Seats {
		for _, zone := range [][]string{p.Hand, p.Battlefield, p.Graveyard} {
			for _, x := range zone {
				if _, ok := set.Lookup(x); !ok {
					return nil, fmt.Errorf("card %q is not in the pool", x)
				}
			}
		}
	}
	parsed, err := oracle.ParseScenario(b)
	if err == nil {
		_, err = c.ScenarioMatchup(parsed, 0)
	}
	return b, err
}

// slug is a scenario file's stem: the card name lower-cased, non-alphanumerics
// to '-'.
func slug(n string) string {
	var b strings.Builder
	dash := false
	for _, r := range strings.ToLower(n) {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') {
			b.WriteRune(r)
			dash = false
		} else if !dash && b.Len() > 0 {
			b.WriteByte('-')
			dash = true
		}
	}
	return strings.TrimSuffix(b.String(), "-")
}

// writeOfferScenarios writes the starts into dir, each validated by loading it
// as the run would (ScenarioMatchup); a start the loader refuses is reported
// and left out. It returns the exit code.
func writeOfferScenarios(c *oracle.Corpus, set cardset.Set, dir string) int {
	names := set.Names()[:set.NumCards()]
	var supported []string
	for i, n := range names {
		if set.Status(i) == cardset.StatusSupported {
			supported = append(supported, n)
		}
	}
	want := supported
	if *genCards != "" {
		list, err := readNames(*genCards)
		if err != nil {
			fmt.Fprintln(os.Stderr, "kfuzz:", err)
			return 2
		}
		want = slices.DeleteFunc(slices.Clone(supported), func(n string) bool { return !list[n] })
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		fmt.Fprintln(os.Stderr, "kfuzz:", err)
		return 1
	}
	fx := pickFixtures(c.Reg, supported)
	fmt.Printf("offer starts: fixtures creature %q, artifact %q, enchantment %q, graveyard %v\n", fx.creature, fx.artifact, fx.enchantment, fx.grave)
	wrote, refused := 0, 0
	for _, n := range want {
		sc, ok := offerScenario(c.Reg, offerScenLands(set), n, fx)
		if !ok {
			continue
		}
		b, err := loadable(c, set, sc)
		if err != nil && strings.Contains(err.Error(), "battlefield "+n) {
			// a placement the loader cannot make (an as-enters choice): the
			// card is cast from the hand instead
			p0 := sc.Seats["p0"]
			p0.Battlefield = slices.DeleteFunc(slices.Clone(p0.Battlefield), func(x string) bool { return x == n })
			sc.Seats["p0"] = p0
			b, err = loadable(c, set, sc)
		}
		if err != nil {
			refused++
			fmt.Printf("offer start refused\t%s\t%v\n", n, err)
			continue
		}
		if err := os.WriteFile(filepath.Join(dir, slug(n)+".281.json"), append(b, '\n'), 0o644); err != nil {
			fmt.Fprintln(os.Stderr, "kfuzz:", err)
			return 1
		}
		wrote++
		if len(sc.Keys) > 0 {
			// the focus policy picks a wanted activation before anything
			// else, so a card that also casts (Decree of Justice: cycling
			// or its {X} cast) gets a second start with no wanted key, where
			// the cast and what follows it (X, modes) are reached too
			sc.Keys = nil
			if b, err = loadable(c, set, sc); err == nil {
				if err := os.WriteFile(filepath.Join(dir, slug(n)+".281b.json"), append(b, '\n'), 0o644); err != nil {
					fmt.Fprintln(os.Stderr, "kfuzz:", err)
					return 1
				}
			}
		}
	}
	fmt.Printf("offer starts: wrote %d of %d cards into %s (%d refused by the loader)\n", wrote, len(want), dir, refused)
	return 0
}
