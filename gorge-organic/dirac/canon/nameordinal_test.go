package canon

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac"
)

// TestNameOrdinalFollowsNames: Ajani, Nacatl Avenger and Kappa Cannoneer have
// the same NameValue. gorge lists the names sorted, so the first is Ajani's
// back face and the second Kappa Cannoneer, although a back face's CardID comes
// after the front's. Counting by CardID swapped the two, and a Disruptor Flute
// naming the one named the other in the kernel (CR 201.4).
func TestNameOrdinalFollowsNames(t *testing.T) {
	names := []string{"Kappa Cannoneer", "Plains", "Ajani, Nacatl Avenger"}
	if NameValue(names[0]) != NameValue(names[2]) {
		t.Fatal("precondition: the two names no longer share a value")
	}
	var d dirac.Decision
	for i := range names {
		d.Options[i] = dirac.MakeAction(dirac.AkChoose, 0, 0, uint8(i))
	}
	d.N = uint16(len(names))
	r := &Translator{GName: names, D: &d}
	for mode, want := range []uint8{1, 0, 0} {
		v := NameValue(names[mode])
		if got := NameOrdinal(v, r.nameEarlier(uint8(mode))); got != want {
			t.Errorf("%s: ordinal %d, want %d", names[mode], got, want)
		}
	}
}
