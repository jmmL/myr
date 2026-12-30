package rules

import "testing"

// TestEndUnpaid: a clone the unpaid probe has used is an ordinary engine again, with every mark of the probe off.
func TestEndUnpaid(t *testing.T) {
	e := &Engine{unpaidProbe: true, unpaidProposal: true, unpaidWindow: true}
	e.EndUnpaid()
	if e.unpaidProbe || e.unpaidProposal || e.unpaidWindow {
		t.Errorf("left: probe %v, proposal %v, window %v", e.unpaidProbe, e.unpaidProposal, e.unpaidWindow)
	}
}
