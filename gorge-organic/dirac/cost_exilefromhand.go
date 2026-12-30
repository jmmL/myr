package dirac

// A printed trigger's own ExileFromHand<N/Card> cost (The Wrath of Khan's
// chapter II "you may exile a card from your hand. If you do, draw a card";
// gorge cumulative.go's triggered-cost window: the trigger_cost pay/decline,
// then one "exile_cost" pick over the payer's hand, unasked with exactly N
// cards). It rides PayExileGrave with B.N kop.PayBSubExileHand (Instr.C's
// nibble is full) and execPay widens it to payKindExileHand. The pick and the
// move are the graveyard exile's (exileFromGrave detaches from any zone: a
// cost exile is no discard, so no discard trigger or madness reads it).

// payKindExileHand is the pay kind (execPay's kind, pickZ) of a trigger's own
// ExileFromHand<N/Card> cost.
const payKindExileHand = 19

// payKindExileHandAll is the pay kind of a trigger's own ExileFromHand<N/All>
// cost ("you may exile your hand. If you do, ..."; Herigast, Erupting
// Nullkite): every card of the payer's hand, unasked, payable only while the
// hand holds N cards (gorge cumulative.go isWholeZoneExileSpec).
const payKindExileHandAll = 29

// payExileHandAll exiles p's whole hand.
func (s *State) payExileHandAll(p uint8) {
	pl := &s.pl[SeatIx(p)]
	n := int(pl.handN)
	var picks [MaxHand]Obj
	copy(picks[:n], pl.hand[:n])
	for _, o := range picks[:n] {
		s.exileFromGrave(o)
	}
}

// handExileOptions poses the pick (ChGenPayExile): every card in p's hand.
//
//go:noinline
func (s *State) handExileOptions(d *Decision, p uint8) {
	d.Sub = ChGenPayExile
	pl := &s.pl[SeatIx(p)]
	for i := 0; i < int(pl.handN); i++ {
		d.add(MakeAction(AkChoose, TCode(pl.hand[i]), 0, 0))
	}
}
