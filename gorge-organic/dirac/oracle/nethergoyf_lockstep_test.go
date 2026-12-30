package oracle

import (
	"encoding/json"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kgen"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/rules"
)

func nethergoyfCorpus(t *testing.T) (*Corpus, cardset.Set) {
	t.Helper()
	cardsDir := corpusDirOrSkip(t)
	c, err := OpenCorpus(cardsDir, "")
	if err != nil {
		t.Fatal(err)
	}
	names := []string{"Nethergoyf", "Ornithopter", "Island", "Swamp", "Lightning Bolt", "Grizzly Bears", "Divination"}
	d, err := kgen.SynthUnionTable(names, cardsDir, "nethergoyf_test")
	if err != nil {
		t.Fatal(err)
	}
	return c, cardset.AllowUnverified(cardset.NewDataSet(d))
}

func nethergoyfCase(name string, raw string) *BridgeCase {
	var parsed struct {
		Setup struct {
			P0 struct {
				Graveyard []string `json:"graveyard"`
			} `json:"p0"`
		} `json:"setup"`
	}
	_ = json.Unmarshal([]byte(raw), &parsed)
	return &BridgeCase{
		File:  "nethergoyf_lockstep_test.json",
		Card:  "Nethergoyf",
		Name:  name,
		Raw:   []byte(raw),
		names: parsed.Setup.P0.Graveyard,
	}
}

func TestNethergoyfLockstep(t *testing.T) {
	c, set := nethergoyfCorpus(t)
	table := func(names []string) (cardset.Set, error) { return set, nil }
	cfg := BridgeConfig{Seed: 1, Autopay: true}

	cases := []struct {
		name string
		raw  string
	}{
		{
			name: "escape-four-types-three-cards-lands-0-1",
			raw: `{
				"name": "escape-four-types-three-cards-lands-0-1",
				"setup": {"p0": {"graveyard": ["Nethergoyf", "Ornithopter", "Island", "Lightning Bolt"]}},
				"steps": [
					{"op": "cast", "seat": 0, "card": "p0:Nethergoyf", "mana": "BBB", "cast_mode": "escape"},
					{"op": "resolve"}
				],
				"expect": [
					{"card": "p0:Nethergoyf", "zone": "battlefield", "pt": "0/1"},
					{"count": {"seat": 0, "zone": "exile", "name": ""}, "eq": 3}
				]
			}`,
		},
		{
			name: "three-types-not-escapable",
			raw: `{
				"name": "three-types-not-escapable",
				"setup": {"p0": {"graveyard": ["Nethergoyf", "Grizzly Bears", "Island", "Lightning Bolt"]}},
				"steps": [{"op": "mana", "seat": 0, "mana": "BBB"}],
				"expect": [{"offered": {"seat": 0, "kind": "cast", "card": "p0:Nethergoyf"}, "want": false}]
			}`,
		},
		{
			name: "four-creatures-one-type-rejected",
			raw: `{
				"name": "four-creatures-one-type-rejected",
				"setup": {"p0": {"graveyard": ["Nethergoyf", "Grizzly Bears", "Grizzly Bears", "Grizzly Bears", "Grizzly Bears"]}},
				"steps": [{"op": "mana", "seat": 0, "mana": "BBB"}],
				"expect": [{"offered": {"seat": 0, "kind": "cast", "card": "p0:Nethergoyf"}, "want": false}]
			}`,
		},
		{
			name: "self-excluded-from-type-union",
			raw: `{
				"name": "self-excluded-from-type-union",
				"setup": {"p0": {"graveyard": ["Nethergoyf", "Divination", "Lightning Bolt", "Swamp"]}},
				"steps": [{"op": "mana", "seat": 0, "mana": "BBB"}],
				"expect": [{"offered": {"seat": 0, "kind": "cast", "card": "p0:Nethergoyf"}, "want": false}]
			}`,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			res := c.RunBridge(nethergoyfCase(tc.name, tc.raw), table, cfg)
			if !res.DiracPasses() {
				t.Fatalf("verdict=%s gorge_fails=%v detail=%s", res.Verdict, res.GorgeFails, res.Detail)
			}
		})
	}

	// Verify gorge's Decision.Validate explicitly rejects 4 Creatures (1 type)
	// when a groupExileAsk decision with SetPropMinUnion is constructed.
	d := &decision.Decision{
		Kind:        decision.KChoose,
		Min:         0,
		Max:         4,
		MinSum:      4,
		SetPropMode: decision.SetPropMinUnion,
		Options: []decision.Option{
			{Index: 0, Kind: "exilecost", Label: "Grizzly Bears", SetProps: []string{"Creature"}},
			{Index: 1, Kind: "exilecost", Label: "Grizzly Bears", SetProps: []string{"Creature"}},
			{Index: 2, Kind: "exilecost", Label: "Grizzly Bears", SetProps: []string{"Creature"}},
			{Index: 3, Kind: "exilecost", Label: "Grizzly Bears", SetProps: []string{"Creature"}},
		},
	}
	if err := d.Validate(decision.Intent{Choices: []int{0, 1, 2, 3}}); err == nil {
		t.Fatal("Decision.Validate accepted 4 Creatures for SetPropMinUnion MinSum 4")
	}
}

func TestNethergoyfEscMinTypesMutation(t *testing.T) {
	c, set := nethergoyfCorpus(t)
	checkMut := func(name, raw string, newMin uint8) {
		t.Helper()
		bc := nethergoyfCase(name, raw)
		sc, err := BridgeScenario(bc)
		if err != nil {
			t.Fatal(err)
		}
		m, err := c.ScenarioMatchup(sc, 0)
		if err != nil {
			t.Fatal(err)
		}
		tbl, err := bridgeTable(set, c.Reg, m)
		if err != nil {
			t.Fatal(err)
		}
		mut := *tbl
		mut.Cards = append([]kop.CardDef(nil), tbl.Cards...)
		found := false
		for i := range mut.Cards {
			if mut.Cards[i].Name == "Nethergoyf" {
				if mut.Cards[i].EscMinTypes != 4 {
					t.Fatalf("Nethergoyf EscMinTypes = %d, want 4", mut.Cards[i].EscMinTypes)
				}
				mut.Cards[i].EscMinTypes = newMin
				found = true
			}
		}
		if !found {
			t.Fatal("Nethergoyf not found in table")
		}
		seed := rules.SeedForStarter(1, 2, 0)
		rcfg := m.Config(seed)
		run, err := rules.RunOracleScenarioFromStart(c.Reg, bc.Raw, rcfg, false)
		if err != nil {
			t.Fatal(err)
		}
		cfg := Config{GorgeAutopaySurface: true, ArrangeRestOrder: true, PriorityManaAsk: true}
		rc := RunConfig{Config: cfg, MaxTurns: 1 << 20, MaxDecisions: 1 << 20}
		g, err := NewGorgeSide(m, seed, cfg, nil)
		if err != nil {
			t.Fatal(err)
		}
		k, err := SetSide(set, &mut, cfg)(m, seed)
		if err != nil {
			t.Fatal(err)
		}
		defer CloseSide(k)
		rp := &bridgeReplay{rec: run.Engine.L.Intents, si: run.StandIns}
		g.PreStep = rp.preStep
		SetPreDecide(k, rp.kernelPre)
		rc.Stop = rp.stop
		out := LockstepLed(m, seed, g, k, PolicyFunc(rp.pick), rc)
		if out.Div == nil {
			t.Fatalf("%s (EscMinTypes=%d): expected lockstep divergence, got clean replay", name, newMin)
		}
		t.Logf("%s (EscMinTypes=%d): diverged as expected (%s)", name, newMin, out.Div.String())
	}

	// Lowering EscMinTypes from 4 -> 3 makes 3 types falsely escapable in dirac.
	checkMut("three-types-mut3", `{
		"name": "three-types-mut3",
		"setup": {"p0": {"graveyard": ["Nethergoyf", "Grizzly Bears", "Island", "Lightning Bolt"]}},
		"steps": [{"op": "mana", "seat": 0, "mana": "BBB"}],
		"expect": [{"offered": {"seat": 0, "kind": "cast", "card": "p0:Nethergoyf"}, "want": false}]
	}`, 3)

	// Raising EscMinTypes from 4 -> 5 makes 4 types falsely un-escapable in dirac.
	checkMut("four-types-mut5", `{
		"name": "four-types-mut5",
		"setup": {"p0": {"graveyard": ["Nethergoyf", "Ornithopter", "Island", "Lightning Bolt"]}},
		"steps": [
			{"op": "cast", "seat": 0, "card": "p0:Nethergoyf", "mana": "BBB", "cast_mode": "escape"},
			{"op": "resolve"}
		],
		"expect": [{"card": "p0:Nethergoyf", "zone": "battlefield", "pt": "0/1"}]
	}`, 5)
}
