package oracle

import (
	"errors"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/engine/cards"
)

// customPlay plays r's two lists (Kernel "custom": a table of exactly their
// cards) in lockstep under pol.
func customPlay(t *testing.T, reg *cards.Registry, r *Repro, pol func(*Matchup) Policy, check func(*GorgeSide, Side) *Divergence) Result {
	t.Helper()
	m, err := r.Matchup(reg)
	if err != nil {
		t.Fatal(err)
	}
	set := reproSet(t, "custom", r)
	tbl, _, _, err := set.Matchup(landGrantEntries(r.Cards[0]), landGrantEntries(r.Cards[1]))
	if err != nil {
		t.Fatal(err)
	}
	rc := r.RunConfig()
	rc.MaxDecisions, rc.Check = 2000, check
	k, err := SetSide(set, tbl, rc.Config)(m, r.Seed)
	if err != nil {
		t.Fatal(err)
	}
	defer CloseSide(k)
	return Lockstep(m, r.Seed, k, pol(m), rc)
}

// mh3MissingCase is a pair of forty-card decks stuffed with cards of the second
// half of MH3's missing list. off, when set, is the switch of a rule those
// cards brought: with it thrown some game must leave gorge.
type mh3MissingCase struct {
	name string
	deck [2][]string
	off  *bool
}

// fourOf is a deck: four of each name, then lands (basic names) to forty.
func fourOf(lands []string, names ...string) []string {
	var d []string
	for _, n := range names {
		d = append(d, n, n, n, n)
	}
	for i := 0; len(d) < 40; i++ {
		d = append(d, lands[i%len(lands)])
	}
	return d
}

func mh3MissingCases() []mh3MissingCase {
	gu := []string{"Forest", "Island"}
	bg := []string{"Swamp", "Forest"}
	rw := []string{"Mountain", "Plains"}
	ub := []string{"Island", "Swamp"}
	return []mh3MissingCase{
		{"nadu twice each turn", [2][]string{
			fourOf(gu, "Nadu, Winged Wisdom", "Giant Growth", "Llanowar Elves", "Grizzly Bears", "Unsummon"),
			fourOf(gu, "Nadu, Winged Wisdom", "Giant Growth", "Llanowar Elves", "Elvish Mystic", "Unsummon")}, &dirac.DebugTwiceIsOnce},
		{"grist entering from the graveyard", [2][]string{
			fourOf(bg, "Grist, Voracious Larva", "Reanimate", "Raise Dead", "Llanowar Elves", "Persist"),
			fourOf(bg, "Grist, Voracious Larva", "Reanimate", "Disfigure", "Elvish Mystic", "Persist")}, &dirac.DebugETBFromAny},
		{"ugin's binding exiles itself", [2][]string{
			fourOf(gu, "Ugin's Binding", "Devourer of Destiny", "Mind Stone", "Llanowar Elves", "Ulamog's Crusher"),
			fourOf(gu, "Ugin's Binding", "Devourer of Destiny", "Mind Stone", "Elvish Mystic", "Ulamog's Crusher")}, &dirac.DebugGraveExileSelfAny},
		{"devourer in the opening hand", [2][]string{
			fourOf(ub, "Devourer of Destiny", "Mind Stone", "Opt"),
			fourOf(ub, "Devourer of Destiny", "Mind Stone", "Disfigure")}, &dirac.DebugOpeningRevealNoRegister},
		{"primal prayers at instant speed", [2][]string{
			fourOf(gu, "Primal Prayers", "Grizzly Bears", "Llanowar Elves", "Attune with Aether"),
			fourOf(gu, "Primal Prayers", "Centaur Courser", "Elvish Mystic", "Attune with Aether")}, &dirac.DebugAltFlashOff},
		{"winter moon and a second untap step", [2][]string{
			fourOf([]string{"Island", "Bountiful Landscape", "Bloodfell Caves"}, "Winter Moon", "Shadow of the Second Sun", "Mind Stone"),
			fourOf([]string{"Island", "Bountiful Landscape", "Tranquil Cove"}, "Winter Moon", "Shadow of the Second Sun", "Mind Stone")}, nil},
		{"laelia, ajani, satya, aether revolt", [2][]string{
			fourOf(rw, "Laelia, the Blade Reforged", "Ajani, Nacatl Pariah", "Aether Revolt", "Shock", "Harnessed Lightning"),
			fourOf([]string{"Mountain", "Plains", "Island"}, "Satya, Aetherflux Genius", "Aether Revolt", "Ajani, Nacatl Pariah", "Shock")}, nil},
		{"omo and lands that already choose between two colours", [2][]string{
			fourOf([]string{"Forest", "Island", "Swamp"}, "Omo, Queen of Vesuva", "Revitalizing Repast", "Eviscerator's Insight", "Boggart Trawler", "Waterlogged Teachings"),
			fourOf([]string{"Forest", "Island", "Mountain"}, "Omo, Queen of Vesuva", "Rush of Inspiration", "Bridgeworks Battle", "Drowner of Truth", "Shock")}, &dirac.DebugGrantDuplicated},
		{"flare of fortitude and orim's chant", [2][]string{
			fourOf([]string{"Plains"}, "Flare of Fortitude", "Orim's Chant", "Savannah Lions", "Healer's Hawk", "Dismember"),
			fourOf(rw, "Flare of Fortitude", "Orim's Chant", "Savannah Lions", "Shock", "Lightning Helix")}, nil},
		{"laelia and costs that exile several cards", [2][]string{
			fourOf(rw, "Laelia, the Blade Reforged", "Sentinel's Eyes", "Shock", "Faithless Looting", "Lightning Helix"),
			fourOf([]string{"Swamp", "Mountain"}, "Tormod, the Desecrator", "Gurmag Angler", "Shock", "Faithless Looting", "Disfigure")}, nil},
		{"nadu leaving and returning", [2][]string{
			fourOf([]string{"Forest", "Island", "Plains"}, "Nadu, Winged Wisdom", "Cloudshift", "Shuko", "Llanowar Elves"),
			fourOf([]string{"Forest", "Island", "Plains"}, "Nadu, Winged Wisdom", "Ephemerate", "Shuko", "Elvish Mystic")}, &dirac.DebugLimitHostNoVer},
		{"winter moon beside static orb", [2][]string{
			fourOf([]string{"Island", "Bountiful Landscape", "Bloodfell Caves"}, "Winter Moon", "Static Orb", "Mind Stone", "Opt"),
			fourOf([]string{"Island", "Bountiful Landscape", "Tranquil Cove"}, "Winter Moon", "Static Orb", "Mind Stone", "Opt")}, &dirac.DebugUntapOneCap},
		{"flare of fortitude and lands that cost life", [2][]string{
			fourOf([]string{"Plains", "Mana Confluence", "Horizon Canopy"}, "Flare of Fortitude", "Savannah Lions", "Healer's Hawk", "Shock"),
			fourOf([]string{"Plains", "Mana Confluence", "Horizon Canopy"}, "Flare of Fortitude", "Savannah Lions", "Shock", "Lightning Helix")}, &dirac.DebugCantChangeLifeNoPayBan},
		{"deep analysis's life beside barbarian ring's damage", [2][]string{ // CR 119.4, 601.2g-h
			fourOf([]string{"Island", "Barbarian Ring"}, "Deep Analysis", "Faithless Looting", "Lightning Bolt", "Shock"),
			fourOf([]string{"Island", "Barbarian Ring"}, "Deep Analysis", "Faithless Looting", "Lightning Bolt", "Shock")}, &dirac.DebugLifeSpentTwice},
		{"ral, powerbalance, ripples, vault, disa", [2][]string{
			fourOf([]string{"Island", "Mountain"}, "Ral, Monsoon Mage", "Powerbalance", "Shock", "Opt"),
			fourOf([]string{"Swamp", "Forest", "Mountain", "Spymaster's Vault"}, "Disa the Restless", "Ripples of Undeath", "Tarmogoyf", "Shock", "Llanowar Elves")}, nil},
	}
}

// mh3MissingRun plays c's seeds on both surfaces in turn and returns how many
// left gorge or stopped.
func mh3MissingRun(t *testing.T, c mh3MissingCase, seeds uint64, report bool) (bad int) {
	t.Helper()
	reg := synthReg(t)
	for seed := uint64(1); seed <= seeds; seed++ {
		r := &Repro{Format: reproFormat, Decks: [2]string{"a", "b"}, Cards: [2][]string{slices.Clone(c.deck[0]), slices.Clone(c.deck[1])},
			Seed: seed, PassElision: true, Surface: []string{"autopay", "full"}[seed%2], Kernel: "custom", MaxTurns: 30}
		pol := func(*Matchup) Policy {
			if seed%4 < 2 {
				return RandomPolicy(seed)
			}
			return combatPolicy(seed, nil)
		}
		res := customPlay(t, reg, r, pol, nil)
		if res.Div == nil && !res.StallUnmodelled {
			continue
		}
		bad++
		if report {
			t.Errorf("seed %d (%s): %+v stall %q", seed, r.Surface, res.Div, res.Stall)
		}
	}
	return bad
}

// TestMH3MissingLockstep: the decks play in step.
func TestMH3MissingLockstep(t *testing.T) {
	for _, c := range mh3MissingCases() {
		t.Run(c.name, func(t *testing.T) { mh3MissingRun(t, c, 24, true) })
	}
}

// TestMH3MissingMutations: with a card's rule switched off its decks leave
// gorge, so the games above do reach it.
func TestMH3MissingMutations(t *testing.T) {
	if isolate(t) {
		return
	}
	for _, c := range mh3MissingCases() {
		if c.off == nil {
			continue
		}
		t.Run(c.name, func(t *testing.T) {
			*c.off = true
			defer func() { *c.off = false }()
			if mh3MissingRun(t, c, 24, false) == 0 {
				t.Error("no game left gorge with the rule off: the decks do not reach it")
			}
		})
	}
}

// TestMH3MissingRecordings: recorded games of the evidence pool (the
// "custom" glob replays them in step) leave gorge with their rule off.
func TestMH3MissingRecordings(t *testing.T) {
	if isolate(t) {
		return
	}
	reg := synthReg(t)
	for _, c := range []struct {
		name string
		off  *bool
	}{
		{"mh3_satya_price_of_a_token_gone", &dirac.DebugDelayedPriceGone},       // CR 608.2h
		{"mh3_everything_counter_on_a_combo_land", &dirac.DebugGrantDuplicated}, // CR 305.6
		{"mh3_everything_counter_makes_an_angel", &dirac.DebugLKISubsPrinted},   // CR 608.2h
		{"mh3_two_aether_revolts_divided_damage", &dirac.DebugPlusSeqOff},       // CR 616.1
		{"mh3_ripples_life_after_a_painland", &dirac.DebugUnlessLifeUnchecked},  // CR 119.4
	} {
		t.Run(c.name, func(t *testing.T) {
			r, err := ReadRepro("testdata/repro/" + c.name + ".repro.json")
			if err != nil {
				t.Fatal(err)
			}
			play := func() (off bool) {
				res := customPlay(t, reg, r, func(m *Matchup) Policy { return &ScriptPolicy{Actions: r.Actions} }, nil)
				return res.Div != nil || res.StallUnmodelled
			}
			if play() {
				t.Fatal("the rule on leaves gorge")
			}
			*c.off = true
			defer func() { *c.off = false }()
			if !play() {
				t.Error("the rule off plays the same game")
			}
		})
	}
}

// TestLifeLockGrantRefused: life totals that can't change beside a land whose
// only mana costs life and a grant of another mana ability are refused, all
// halves but the grant named; without the grant the decks are dealt.
func TestLifeLockGrantRefused(t *testing.T) {
	deck := fourOf([]string{"Swamp", "Plains"}, "Flare of Fortitude", "Mana Confluence", "Urborg, Tomb of Yawgmoth", "Savannah Lions")
	plain := fourOf([]string{"Swamp", "Plains"}, "Flare of Fortitude", "Mana Confluence", "Savannah Lions")
	set := reproSet(t, "custom", &Repro{Cards: [2][]string{deck, plain}})
	matchup := func(d []string) error {
		_, _, _, err := set.Matchup(landGrantEntries(d), landGrantEntries(d))
		return err
	}
	if err := matchup(plain); err != nil {
		t.Fatalf("without the grant: %v", err)
	}
	var ir *cardset.InteractionRefusal
	if err := matchup(deck); !errors.As(err, &ir) || ir.Reason != "landgrant" {
		t.Fatalf("with Urborg: %v, want the landgrant refusal", err)
	}
	for _, n := range []string{"Flare of Fortitude", "Mana Confluence"} {
		if !slices.Contains(ir.Cards, n) {
			t.Errorf("the refusal names %v, not %s", ir.Cards, n)
		}
	}
}
