package adapter

import (
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestSeenNameHidesAFaceDownCardFromTheSeatAsked: an option's label goes to the
// seat being asked, so it names a face-down object only to a seat that may
// look at it (CR 708.5).
func TestSeenNameHidesAFaceDownCardFromTheSeatAsked(t *testing.T) {
	g := startGame(t)
	o := g.RefOf(toBattlefield(t, g, 0).ID)
	po := &g.kp.Objs[o]
	name := g.cardName(o)
	for _, tc := range []struct {
		zone     kop.Zone
		down     bool
		asked    uint8
		wantName bool
	}{
		{kop.ZoneBattlefield, false, 1, true},
		{kop.ZoneBattlefield, true, 1, false},
		{kop.ZoneBattlefield, true, 0, true},
		{kop.ZoneStack, true, 1, false},
		{kop.ZoneStack, true, 0, true},
		{kop.ZoneExile, true, 1, false},
	} {
		po.Zone, po.Owner, po.Ctrl, po.Flags = tc.zone, 0, 0, po.Flags&^dirac.ProjFaceDown
		if tc.down {
			po.Flags |= dirac.ProjFaceDown
		}
		g.d.Player = tc.asked
		if got := g.seenName(o); (got == name) != tc.wantName || !tc.wantName && !strings.HasPrefix(got, "Face-down ") {
			t.Errorf("zone %d, face down %v, seat %d asked: %q", tc.zone, tc.down, tc.asked, got)
		}
	}
	// the options built from it: attacking, blocking and target labels
	po.Zone, po.Flags, g.d.Player = kop.ZoneBattlefield, po.Flags|dirac.ProjFaceDown, 1
	c := canon.Pack(canon.ActTarget, 0, o, 0)
	if opt, _, _ := g.askOption(0, c, 0); strings.Contains(opt.Label, name) || opt.Obj == 0 {
		t.Errorf("target option %+v names the face-down card %q", opt, name)
	}
}
