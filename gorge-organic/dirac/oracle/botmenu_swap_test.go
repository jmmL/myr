package oracle

import (
	"slices"
	"testing"
)

// TestSacsSwapped: two creatures sacrificed to one play, to emerge and to Phyrexian Tower, are tried on gorge in both orders.
func TestSacsSwapped(t *testing.T) {
	sac, _ := chooseCode("sacrifice")
	pick := func(src Ref) Canon { return Pack(ActChoose+CanonKind(sac), src, RefNone, 0) }
	tgt := Pack(ActTarget, RefNone, 3, 0)
	ln := &kernelLine{answers: []Canon{pick(12), tgt, pick(13)}}
	if got, want := ln.sacsSwapped().answers, []Canon{pick(13), tgt, pick(12)}; !slices.Equal(got, want) {
		t.Errorf("swapped %v, want %v", got, want)
	}
	if ln.answers[0] != pick(12) {
		t.Error("the line itself changed")
	}
	if (&kernelLine{answers: []Canon{pick(12), tgt}}).sacsSwapped() != nil {
		t.Error("one sacrifice has no other order")
	}
}
