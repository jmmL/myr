package main

import (
	"encoding/json"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/engine/rules"
)

func TestKernelStartFromSpec(t *testing.T) {
	life := int32(12)
	sp := &rules.StartSpec{
		Seats: []rules.StartSeat{
			{
				Hand:        []int{0},
				Battlefield: []int{1, 2},
				Counters:    []rules.StartCounter{{Card: 1, Kind: "P1P1", N: 2}},
				Attach:      []rules.StartAttach{{Card: 2, ToSeat: 0, To: 1}},
				Life:        &life,
			},
			{},
		},
	}
	st, err := kernelStartFromSpec(sp)
	if err != nil {
		t.Fatal(err)
	}
	if len(st.Seats[0].Battlefield) != 1 || st.Seats[0].Battlefield[0] != 1 {
		t.Fatalf("attached aura was not stripped from Battlefield: %v", st.Seats[0].Battlefield)
	}
	wantKind, ok := lookupCounterKind("P1P1")
	if !ok {
		t.Fatal("missing P1P1 counter kind")
	}
	if len(st.Seats[0].Counters) != 1 || st.Seats[0].Counters[0].Kind != wantKind {
		t.Fatalf("unexpected counters: %+v", st.Seats[0].Counters)
	}
	if len(st.Seats[0].Attach) != 1 || st.Seats[0].Attach[0].Card != 2 {
		t.Fatalf("unexpected attach: %+v", st.Seats[0].Attach)
	}
	if st.Seats[0].Life == nil || *st.Seats[0].Life != 12 {
		t.Fatalf("life mismatch: %v", st.Seats[0].Life)
	}
}

func TestIsIndistinguishable(t *testing.T) {
	if !isIndistinguishable([]float64{0, 0, 0, 0, 0, 0, 0, 0}) {
		t.Fatal("exact ties should be indistinguishable")
	}
	if !isIndistinguishable([]float64{1, -1, 0, 0, 1, -1, 0, 0}) {
		t.Fatal("balanced differences should be indistinguishable")
	}
	if isIndistinguishable([]float64{1, 1, 1, 1, 1, 1, 1, 1, 0, 1}) {
		t.Fatal("lopsided CRN advantage should be distinguishable")
	}
}

func TestScenarioMatchupAndCRNRedealSymmetry(t *testing.T) {
	cdir, err := cardset.CorpusDir()
	if err != nil {
		t.Skip(err)
	}
	set, err := cardset.ByName("fdn")
	if err != nil {
		t.Fatal(err)
	}
	corp, err := oracle.OpenKernelCorpus(cdir, "", set.Names())
	if err != nil {
		t.Fatal(err)
	}
	ctx := &envContext{set: set, corp: corp, decks: map[string][]cardset.Entry{}}

	const scJSON = `{
		"format": "gorge-start-1",
		"focus": "Savannah Lions",
		"players": 2,
		"opponent": "passive",
		"active": 0,
		"setup": {
			"p0": {"battlefield": ["Savannah Lions", "Savannah Lions", "Plains"], "hand": ["Giant Growth"], "life": 20},
			"p1": {"battlefield": ["Plains"], "hand": ["Plains", "Mountain"], "life": 4}
		}
	}`
	sc, tbl, decks, st, err := scenarioToMatchup(ctx, json.RawMessage(scJSON))
	if err != nil {
		t.Fatal(err)
	}
	defer dirac.ReleaseTable(tbl)

	cfg := dirac.LockstepConfig(dirac.SurfaceAutopay)
	cfg.Mulligans = 0
	var sA, sB dirac.State
	seed := sc.GameSeed(1)
	sA.InitNStart(tbl, [dirac.MaxSeats][]kop.CardID{decks[0], decks[1]}, 2, seed, cfg, st)
	sB.CopyFrom(&sA)

	crnRedeal(&sA, 0, 99991)
	crnRedeal(&sB, 0, 99991)

	var pA0, pB0, pA1, pB1 [dirac.MaxDeck + 8]kop.CardID
	nA0 := sA.HiddenCards(0, pA0[:])
	nB0 := sB.HiddenCards(0, pB0[:])
	nA1 := sA.HiddenCards(1, pA1[:])
	nB1 := sB.HiddenCards(1, pB1[:])
	if !slices.Equal(pA0[:nA0], pB0[:nB0]) || !slices.Equal(pA1[:nA1], pB1[:nB1]) {
		t.Fatal("CRN redeals produced mismatched hidden zones")
	}

	po := evalScenarioPuzzle(ctx, puzzleItem{
		ID:         "test_lethal",
		Category:   "lethal",
		Source:     "gorge-start-1",
		Type:       "scenario",
		Seat:       0,
		Scenario:   json.RawMessage(scJSON),
		MinWinRate: 0.9,
		MaxTurns:   2,
	}, nil, 30, 3, 0.5)
	if po.Error != "" || !po.Passed {
		t.Fatalf("expected lethal scenario to pass, got %+v", po)
	}
}
