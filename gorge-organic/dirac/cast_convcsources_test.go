package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestAbstruseCardPaidByColorlessSources: "you may cast that card for as long
// as it remains exiled, and you may spend colorless mana as though it were mana
// of any color to cast that spell." Untapped colourless sources therefore pay
// the card's coloured pips; a bot can't float mana first.
func TestAbstruseCardPaidByColorlessSources(t *testing.T) {
	for _, tc := range []struct {
		name  string
		board []string
		conv  mayWord
		want  bool
	}{
		{"five Passages", []string{"Rogue's Passage", "Rogue's Passage", "Rogue's Passage", "Rogue's Passage", "Rogue's Passage"}, mayTurnConvC, true},
		{"one Plains and four Passages", []string{"Plains", "Rogue's Passage", "Rogue's Passage", "Rogue's Passage", "Rogue's Passage"}, mayTurnConvC, true},
		{"four Passages are one short", []string{"Rogue's Passage", "Rogue's Passage", "Rogue's Passage", "Rogue's Passage"}, mayTurnConvC, false},
		{"Mountains give no {C}", []string{"Mountain", "Mountain", "Mountain", "Mountain", "Mountain"}, mayTurnConvC, false},
		{"no conversion", []string{"Rogue's Passage", "Rogue's Passage", "Rogue's Passage", "Rogue's Passage", "Rogue's Passage"}, 0, false},
	} {
		for _, cfg := range []Config{PlayConfig(), PlayAllConfig()} {
			// Appropriation in hand arms the table's conversion
			sc, id := offerScen(t, cfg, tc.board, []string{"Abstruse Appropriation"}, []string{"Serra Angel"})
			s := sc.s
			o := sc.obj(id["Serra Angel"], 1)
			s.place(o, kop.ZoneExile, false)
			*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0,
				turn: mayWord(s.turn) | tc.conv}
			s.g.nmay++
			a, got := playAt(s, id["Serra Angel"], AkCast)
			if got != tc.want {
				t.Errorf("%s (offerAll %d): offered %v, want %v", tc.name, cfg.OfferAll, got, tc.want)
			}
			if !got || !tc.want {
				continue
			}
			var d Decision
			for s.Apply(a); ; s.Apply(a) {
				s.StepInto(&d)
				if d.Kind == DkNone || d.Kind == DkPriority && s.sp == 0 {
					break
				}
				if d.Kind == DkPriority {
					a = MakeAction(AkPass, 0, 0, 0)
				}
			}
			if s.objs[o].zone != kop.ZoneBattlefield {
				t.Errorf("%s (offerAll %d): Serra Angel ended in zone %v", tc.name, cfg.OfferAll, s.objs[o].zone)
			}
		}
	}
}
