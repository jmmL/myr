//go:build mistake122

package organic

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

func TestMistake122OptionReferences(t *testing.T) {
	no := dirac.NoTarget
	player := dirac.PlayerTarget0 + 1
	tests := []struct {
		name       string
		kind       dirac.ActionKind
		sub        dirac.ChoiceKind
		source     dirac.TCode
		target     dirac.TCode
		mode       uint8
		wantSource dirac.TCode
		wantTarget dirac.TCode
	}{
		{"pass placeholders", dirac.AkPass, dirac.ChNone, 0, 0, 0, no, no},
		{"land with object zero", dirac.AkPlayLand, dirac.ChNone, 0, 0, 0, 0, no},
		{"cast with alternate face ordinal", dirac.AkCast, dirac.ChNone, 3, 1, 4, 3, no},
		{"ordinary activation", dirac.AkActivate, dirac.ChNone, 8, 0, 2, 8, no},
		{"attack with object zero", dirac.AkAttack, dirac.ChNone, 0, player, 0, 0, player},
		{"block object zero", dirac.AkBlock, dirac.ChNone, 7, 0, 0, 7, 0},
		{"target object zero", dirac.AkTarget, dirac.ChNone, 0, 0, 0, no, 0},
		{"scry can show object zero", dirac.AkChoose, dirac.ChScry, 0, 0, 1, 0, no},
		{"hybrid pip is scalar", dirac.AkChoose, dirac.ChGenPip, 0, 0, 2, no, no},
		{"type ordinal aliases object two", dirac.AkChoose, dirac.ChGenType, 0, 2, 19, no, no},
		{"trigger ordinal aliases object zero", dirac.AkOrder, dirac.ChNone, 3, 0, 0, 3, no},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			d := &dirac.Decision{Sub: tt.sub}
			a := dirac.MakeAction(tt.kind, tt.source, tt.target, tt.mode)
			s, q := mistake122OptionRefs(d, a)
			if s != tt.wantSource || q != tt.wantTarget {
				t.Fatalf("references (%d, %d), want (%d, %d)", s, q, tt.wantSource, tt.wantTarget)
			}
		})
	}
}

func TestMistake122OfferIsShown(t *testing.T) {
	a := dirac.MakeAction(dirac.AkChoose, 0, 0, 0)
	d := &dirac.Decision{Kind: dirac.DkChoose, Sub: dirac.ChScry}
	obj := &dirac.ProjObj{Zone: kop.ZoneLibrary}
	if !mistake122OfferIsShown(d, a, obj) {
		t.Fatal("scry choice lost the shown library card")
	}
	d.Sub = dirac.ChGenPip
	if mistake122OfferIsShown(d, a, obj) {
		t.Fatal("hybrid payment exposed an unrelated library card")
	}
	d.Sub, obj.Owner, obj.Zone = dirac.ChDiscard, 1, kop.ZoneHand
	if !mistake122OfferIsShown(d, a, obj) {
		t.Fatal("explicit discard choice lost the shown hand card")
	}
	d.Sub, obj.Zone = dirac.ChGenSearch, kop.ZoneExile
	if mistake122OfferIsShown(d, a, obj) {
		t.Fatal("face-down exile exposed an opponent's card")
	}
}
