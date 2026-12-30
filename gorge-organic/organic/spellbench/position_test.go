package spellbench

import (
	"reflect"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/server/spellbench/protocol"
)

type supportedSet struct{ cardset.Set }

func (supportedSet) InertID(kop.CardID) bool { return false }

func TestNeutralPositionMasksOpponentHand(t *testing.T) {
	mine, theirs, plains, island := "p0", "p1", "Plains", "Island"
	dayNight := "none"
	own := protocol.ObjectRef{ObjectID: "own-land", CardName: &plains, OwnerSeat: mine, ControllerSeat: mine, Zone: "hand"}
	hidden := protocol.ObjectRef{ObjectID: "opponent-land", CardName: &island, OwnerSeat: theirs, ControllerSeat: theirs, Zone: "hand"}
	b := Bot{seatName: mine, set: supportedSet{}, table: &kop.Table{Cards: make([]kop.CardDef, 2)},
		cards: map[string]kop.CardID{plains: 0, island: 1}}
	decision := protocol.SeatDecision{
		ActingSeat: mine,
		Observation: protocol.Observation{Viewer: mine, ActiveSeat: &mine, PrioritySeat: &mine, Turn: 1, PhaseStep: "precombat_main", DayNight: &dayNight,
			Players: [2]protocol.PlayerObs{{Seat: mine, HandCount: 1, Hand: []protocol.ObjectRecord{{ObjectRef: own}}},
				{Seat: theirs, HandCount: 1}}},
		Candidates: []protocol.Candidate{{CandidateID: 31, Semantic: protocol.Pass()},
			{CandidateID: 12, Semantic: protocol.PlayLand(own, 0)}},
	}
	baseline, err := b.position(&decision)
	if err != nil {
		t.Fatal(err)
	}
	if !baseline.exact {
		t.Fatal("the host reporting neither day nor night must allow search")
	}
	decision.Observation.Players[1].Hand = []protocol.ObjectRecord{{ObjectRef: hidden}}
	decision.Observation.Known = []protocol.Known{{OwnerSeat: theirs, Zone: "library", CardName: island}}
	decision.Extensions = protocol.ExtensionMap{"private": []byte(`{"hand":["Island"]}`)}
	injected, err := b.position(&decision)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(baseline, injected) {
		t.Fatal("private opponent fields changed the policy input")
	}
	if a := baseline.decision.Options[1]; a.Kind() != dirac.AkPlayLand || a.Source() != baseline.ids[own.ObjectID] {
		t.Fatalf("land candidate was not mapped to the visible hand card: %v", a)
	}
}
