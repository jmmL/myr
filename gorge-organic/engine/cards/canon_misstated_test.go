package cards

import (
	"strings"
	"testing"
)

// The corrections apply to the named card alone and leave a script upstream
// has since fixed as it is.
func TestCorrectScriptGrist(t *testing.T) {
	const trig = "T:Mode$ ChangesZone | Origin$ Graveyard | Destination$ Battlefield | ValidCard$ Card.Self,Creature.YouCtrl | Execute$ X\n"
	const cond = "SVar:Y:DB$ PutCounter | ConditionPresent$ Card.Black | ConditionCompare$ EQ1\n"
	got := string(correctScript([]byte("Name:Grist, Voracious Larva\r\n" + trig + cond)))
	if !strings.Contains(got, "ValidCard$ Card.Self+YouOwn,Creature.YouCtrl+YouOwn |") || !strings.Contains(got, "ConditionCompare$ GE1") {
		t.Errorf("Grist not corrected:\n%s", got)
	}
	if again := string(correctScript([]byte(got))); again != got {
		t.Errorf("a corrected script changed again:\n%s", again)
	}
	other := "Name:Some Other Card\n" + trig + cond
	if got := string(correctScript([]byte(other))); got != other {
		t.Errorf("another card changed:\n%s", got)
	}
}
