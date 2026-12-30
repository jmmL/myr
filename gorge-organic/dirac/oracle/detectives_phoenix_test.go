package oracle

import (
	"encoding/json"
	"path/filepath"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kgen"
	"github.com/adams-shaun/gorge/dirac/kop"
)

type phoenixMutSet struct {
	cardset.Set
	mut func(*kop.Table)
}

func (m phoenixMutSet) Matchup(a, b []cardset.Entry) (*kop.Table, []kop.CardID, []kop.CardID, error) {
	tbl, da, db, err := m.Set.Matchup(a, b)
	if err == nil && m.mut != nil {
		m.mut(tbl)
	}
	return tbl, da, db, err
}

func phoenixTable(t *testing.T, cardsDir string, mut func(*kop.Table)) BridgeTable {
	t.Helper()
	return func(names []string) (cardset.Set, error) {
		d, err := kgen.SynthUnionTable(names, cardsDir, "detectives-phoenix-test")
		if err != nil {
			return nil, err
		}
		var s cardset.Set = cardset.AllowUnverified(cardset.NewDataSet(d))
		if mut != nil {
			s = phoenixMutSet{Set: s, mut: mut}
		}
		return s, nil
	}
}

func phoenixBridgeCase(t *testing.T, file, name string, raw map[string]any, names []string) *BridgeCase {
	t.Helper()
	b, err := json.Marshal(raw)
	if err != nil {
		t.Fatalf("marshal %s: %v", name, err)
	}
	return &BridgeCase{File: file, Card: "Detective's Phoenix", Name: name, Raw: b, names: names}
}

func TestDetectivesPhoenixLockstep(t *testing.T) {
	if isolate(t) {
		return
	}
	cardsDir := corpusDirOrSkip(t)
	corp, err := OpenCorpus(cardsDir, "")
	if err != nil {
		t.Fatalf("OpenCorpus: %v", err)
	}
	tbl := phoenixTable(t, cardsDir, nil)
	bcfg := BridgeConfig{Seed: 1}

	var cases []BridgeCase
	for _, rel := range []string{
		"testdata/scenbridge/scenarios/mh3-port/detectives-phoenix.json",
		"testdata/scenbridge/scenarios/mh3-argentum/detectives-phoenix.json",
	} {
		loaded, err := LoadBridgeFile(filepath.Join(rel), false)
		if err != nil {
			t.Fatalf("LoadBridgeFile(%s): %v", rel, err)
		}
		cases = append(cases, loaded...)
	}
	// Positive with MV 7 evidence (Serra Angel 5 + Grizzly Bears 2) asserting both cards exile.
	cases = append(cases, *phoenixBridgeCase(t, "inline", "bestow-from-graveyard-mv7", map[string]any{
		"name": "bestow-from-graveyard-mv7",
		"setup": map[string]any{
			"p0": map[string]any{
				"battlefield": []string{"Memnite"},
				"graveyard":   []string{"Detective's Phoenix", "Serra Angel", "Grizzly Bears"},
			},
		},
		"steps": []any{
			map[string]any{
				"op":        "cast",
				"seat":      0,
				"card":      "p0:Detective's Phoenix",
				"mana":      "R",
				"cast_mode": "bestowed",
				"targets":   []string{"p0:Memnite"},
				"answers": []any{
					map[string]any{"kind": "choose", "pick": []string{"p0:Serra Angel", "p0:Grizzly Bears"}},
				},
			},
			map[string]any{"op": "resolve"},
		},
		"expect": []any{
			map[string]any{"card": "p0:Memnite", "pt": "3/3", "keywords": []string{"Flying", "Haste"}},
			map[string]any{"card": "p0:Detective's Phoenix", "zone": "battlefield", "no_types": []string{"Creature"}},
			map[string]any{"card": "p0:Serra Angel", "zone": "exile"},
			map[string]any{"card": "p0:Grizzly Bears", "zone": "exile"},
		},
	}, []string{"Memnite", "Detective's Phoenix", "Serra Angel", "Grizzly Bears"}))

	// Negative: Phoenix (MV 3) + Serra Angel (MV 5) must NOT reach Collect Evidence 6 (CR 601.2a).
	cases = append(cases, *phoenixBridgeCase(t, "inline", "phoenix-mv3-plus-mv5-not-castable", map[string]any{
		"name": "phoenix-mv3-plus-mv5-not-castable",
		"setup": map[string]any{
			"p0": map[string]any{
				"battlefield": []string{"Memnite"},
				"graveyard":   []string{"Detective's Phoenix", "Serra Angel"},
			},
		},
		"steps": []any{
			map[string]any{"op": "mana", "seat": 0, "mana": "RRR"},
		},
		"expect": []any{
			map[string]any{"offered": map[string]any{"seat": 0, "kind": "cast", "card": "p0:Detective's Phoenix"}, "want": false},
		},
	}, []string{"Memnite", "Detective's Phoenix", "Serra Angel"}))

	// TrigCollectEvidence fires when bestowed Phoenix exiles evidence from the graveyard.
	cases = append(cases, *phoenixBridgeCase(t, "inline", "bestow-from-graveyard-fires-collect-evidence", map[string]any{
		"name": "bestow-from-graveyard-fires-collect-evidence",
		"setup": map[string]any{
			"p0": map[string]any{
				"battlefield": []string{"Memnite", "Surveillance Monitor"},
				"graveyard":   []string{"Detective's Phoenix", "Serra Angel", "Grizzly Bears"},
			},
		},
		"steps": []any{
			map[string]any{
				"op":        "cast",
				"seat":      0,
				"card":      "p0:Detective's Phoenix",
				"mana":      "R",
				"cast_mode": "bestowed",
				"targets":   []string{"p0:Memnite"},
				"answers": []any{
					map[string]any{"kind": "choose", "pick": []string{"p0:Serra Angel", "p0:Grizzly Bears"}},
				},
			},
			map[string]any{"op": "resolve"},
			map[string]any{"op": "resolve"},
		},
		"expect": []any{
			map[string]any{"card": "p0:Memnite", "pt": "3/3", "keywords": []string{"Flying", "Haste"}},
			map[string]any{"card": "p0:Detective's Phoenix", "zone": "battlefield", "no_types": []string{"Creature"}},
			map[string]any{"card": "p0:Serra Angel", "zone": "exile"},
			map[string]any{"card": "p0:Grizzly Bears", "zone": "exile"},
		},
	}, []string{"Memnite", "Surveillance Monitor", "Detective's Phoenix", "Serra Angel", "Grizzly Bears"}))

	for i := range cases {
		bc := &cases[i]
		t.Run(bc.ID(), func(t *testing.T) {
			res := corp.RunBridge(bc, tbl, bcfg)
			if res.Verdict != BridgeAgree {
				t.Fatalf("verdict=%s detail=%s gorgeFails=%v", res.Verdict, res.Detail, res.GorgeFails)
			}
			if len(res.GorgeFails) > 0 {
				t.Fatalf("gorge scenario failed: %v", res.GorgeFails)
			}
		})
	}
}

func TestDetectivesPhoenixMutation(t *testing.T) {
	if isolate(t) {
		return
	}
	cardsDir := corpusDirOrSkip(t)
	corp, err := OpenCorpus(cardsDir, "")
	if err != nil {
		t.Fatalf("OpenCorpus: %v", err)
	}
	bcfg := BridgeConfig{Seed: 1}

	negCase := phoenixBridgeCase(t, "inline", "phoenix-mv3-plus-mv5-not-castable", map[string]any{
		"name": "phoenix-mv3-plus-mv5-not-castable",
		"setup": map[string]any{
			"p0": map[string]any{
				"battlefield": []string{"Memnite"},
				"graveyard":   []string{"Detective's Phoenix", "Serra Angel"},
			},
		},
		"steps": []any{
			map[string]any{"op": "mana", "seat": 0, "mana": "RRR"},
		},
		"expect": []any{
			map[string]any{"offered": map[string]any{"seat": 0, "kind": "cast", "card": "p0:Detective's Phoenix"}, "want": false},
		},
	}, []string{"Memnite", "Detective's Phoenix", "Serra Angel"})

	posCase := phoenixBridgeCase(t, "inline", "bestow-from-graveyard-mv7", map[string]any{
		"name": "bestow-from-graveyard-mv7",
		"setup": map[string]any{
			"p0": map[string]any{
				"battlefield": []string{"Memnite"},
				"graveyard":   []string{"Detective's Phoenix", "Serra Angel", "Grizzly Bears"},
			},
		},
		"steps": []any{
			map[string]any{
				"op":        "cast",
				"seat":      0,
				"card":      "p0:Detective's Phoenix",
				"mana":      "R",
				"cast_mode": "bestowed",
				"targets":   []string{"p0:Memnite"},
				"answers": []any{
					map[string]any{"kind": "choose", "pick": []string{"p0:Serra Angel", "p0:Grizzly Bears"}},
				},
			},
			map[string]any{"op": "resolve"},
		},
		"expect": []any{
			map[string]any{"card": "p0:Memnite", "pt": "3/3", "keywords": []string{"Flying", "Haste"}},
		},
	}, []string{"Memnite", "Detective's Phoenix", "Serra Angel", "Grizzly Bears"})

	for _, tc := range []struct {
		name string
		bc   *BridgeCase
		mut  func(*kop.Table)
	}{
		{
			name: "BestowEvidence=0",
			bc:   negCase,
			mut: func(tbl *kop.Table) {
				for i := range tbl.Cards {
					if tbl.Cards[i].BestowEvidence != 0 {
						tbl.Cards[i].BestowEvidence = 0
					}
				}
			},
		},
		{
			name: "BestowEvidence=5",
			bc:   negCase,
			mut: func(tbl *kop.Table) {
				for i := range tbl.Cards {
					if tbl.Cards[i].BestowEvidence == 6 {
						tbl.Cards[i].BestowEvidence = 5
					}
				}
			},
		},
		{
			name: "BestowGrave=false",
			bc:   posCase,
			mut: func(tbl *kop.Table) {
				for i := range tbl.Cards {
					if tbl.Cards[i].BestowGrave {
						tbl.Cards[i].BestowGrave = false
					}
				}
			},
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			res := corp.RunBridge(tc.bc, phoenixTable(t, cardsDir, tc.mut), bcfg)
			if res.Verdict != BridgeDiverges {
				t.Fatalf("mutation %s did not diverge: verdict=%s detail=%s", tc.name, res.Verdict, res.Detail)
			}
		})
	}
}
