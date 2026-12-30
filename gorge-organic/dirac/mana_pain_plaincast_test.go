package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestPainOnlyCensusPlainCastFloats: at painOnlyScen's pose (six untapped Cabal Pits, {C}1 {B}1 floated, life 1, Caligo
// Skin-Witch -- printed {1}{B} -- in hand) the floats pay, and with the {B} float missing a pit pays: its damage is an effect,
// legal at 1 life (CR 120.3, 704.5a; engine/rules/payment_plan_paincast_test.go is gorge's side).
func TestPainOnlyCensusPlainCastFloats(t *testing.T) {
	for _, b := range []uint8{1, 0} {
		sc, caligo := painOnlyScen(t, 1)
		sc.s.pl[0].pool[kop.B] = 0
		if b == 1 {
			sc.s.pl[0].pool[kop.B] = 1
		}
		if !castModeOffered(sc, caligo, 0) {
			t.Fatalf("the plain cast is not offered at 1 life with {B}:%d floated", b)
		}
	}
}
