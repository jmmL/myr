package rules

import (
	"testing"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

func TestWardManaWindowPopulatesOwedAndOrdersOwedColourFirst(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	crag, ok := reg.Lookup("Wind-Scarred Crag")
	if !ok {
		t.Fatal("Wind-Scarred Crag not in corpus")
	}
	e, _ := colourIdentityGame(t, 84, FormatConstructed, nil, nil, crag)
	id := moveToBattlefieldByName(t, e, 0, "Wind-Scarred Crag")
	e.G.Obj(id).Tapped = false

	red := e.parseCost("R")
	wm := &wardManaPayment{payer: 0, cost: red, prompt: "Pay ward {R}"}
	d := wardManaDecision(e, wm)
	if d.ManaPayment == nil {
		t.Fatal("wardManaDecision did not populate ManaPayment")
	}
	if d.ManaPayment.Owed.Mana[3] != 1 {
		t.Fatalf("wardManaDecision Owed.Mana = %v, want 1 red (index 3)", d.ManaPayment.Owed.Mana)
	}

	e.wardMana = wm
	defer func() { e.wardMana = nil }()
	e.activateManaPayment(0, id, false)
	ask := e.Pending()
	if ask == nil || ask.Kind != decision.KChoose || len(ask.Options) < 2 {
		t.Fatalf("expected colour choice for Wind-Scarred Crag, got %+v", ask)
	}
	if ask.ManaPayment == nil || ask.ManaPayment.Owed.Mana[3] != 1 {
		t.Fatalf("colour ask ManaPayment = %+v, want Owed R=1 (index 3)", ask.ManaPayment)
	}
	if ask.Options[0].ManaSymbol != "R" {
		t.Fatalf("first colour option = %q (%q), want R ahead of W", ask.Options[0].ManaSymbol, ask.Options[0].Label)
	}
}

// TestWardManaWindowAbilityAskCarriesFee: a source with several mana abilities
// asks which to use, and inside a ward or "unless you pay" window that ask names
// the fee, as the colour ask does. Without it an automatic payer took Fetid
// Heath's first symbol, {W}{W}, for a {B}{B} fee.
func TestWardManaWindowAbilityAskCarriesFee(t *testing.T) {
	t.Parallel()
	reg := testutil.CorpusRegistry(t)
	heath, ok := reg.Lookup("Fetid Heath")
	if !ok {
		t.Skip("Fetid Heath not in corpus")
	}
	e, _ := colourIdentityGame(t, 84, FormatConstructed, nil, nil, heath)
	id := moveToBattlefieldByName(t, e, 0, "Fetid Heath")
	e.G.Obj(id).Tapped = false
	e.G.Players[0].Pool[2] = 1 // {B}, which pays the filter's own {W/B}

	e.wardMana = &wardManaPayment{payer: 0, cost: e.parseCost("B B"), prompt: "Pay {B}{B}"}
	defer func() { e.wardMana = nil }()
	e.activateManaPayment(0, id, false)
	ask := e.Pending()
	if ask == nil || ask.Kind != decision.KChoose || len(ask.Options) < 2 {
		t.Fatalf("expected Fetid Heath's ability choice, got %+v", ask)
	}
	if ask.ManaPayment == nil || ask.ManaPayment.Owed.Mana[2] != 1 {
		t.Fatalf("ability ask ManaPayment = %+v, want one {B} still owed", ask.ManaPayment)
	}
}
