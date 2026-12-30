package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestAtEOTSelfSacrificeSkipsReturnedObject: gorge's AtEOT$ Sacrifice names the
// permanent it was registered over, like a generated delayed program: the
// trigger still goes on the stack, but a card that left and returned is a new
// object and is not sacrificed (CR 603.7c, 400.7), whether the affected object
// registered it on itself or another object did (Emperor of Bones, a
// reanimation spell, a sweep). One another player controls by then stays too
// (CR 701.21a), except under "its controller sacrifices it" (Celestial Sword).
func TestAtEOTSelfSacrificeSkipsReturnedObject(t *testing.T) {
	for _, tc := range []struct {
		name         string
		otherCreator bool
		blink, taken bool
		anyCtrl      bool // AtEOT$ SacrificeCtrl
		wantSac      bool
	}{
		{"self registration skips the returned incarnation", false, true, false, false, false},
		{"creator-sourced registration skips it too", true, true, false, false, false},
		{"the same permanent is sacrificed", true, false, false, false, true},
		{"not while another player controls it", true, false, true, false, false},
		{"its controller sacrifices it", true, false, true, true, true},
		{"its controller, but not the returned incarnation", true, true, false, true, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			deck := []cardset.Entry{{Name: "Plains", Count: 20}}
			set := cardsettest.Set(t, "fdn")
			tbl, _, _, err := set.Matchup(deck, deck)
			if err != nil {
				t.Fatal(err)
			}
			c := CardID(len(tbl.Cards))
			tbl.Cards = append(tbl.Cards, kop.CardDef{Name: "Test Bauble", Types: kop.TArtifact})
			sc := newScenTable(t, tbl, Config{NoElide: true})
			s, k := sc.s, sc.k
			o := sc.perm(c, 0)
			creator := o
			if tc.otherCreator {
				creator = sc.perm(c, 0)
			}

			s.res.e.obj = creator
			if tc.anyCtrl {
				s.atEOTAct(o, kop.AtEOTSacCtrl)
			} else {
				s.sacAtEndUntracked(o, 0)
			}
			if s.ndly != 1 || s.dly[0].obj != o || s.dly[0].when != dlyUntracked {
				t.Fatalf("delayed %d %+v, want one untracked sacrifice record on the object", s.ndly, s.dly[0])
			}
			v0 := s.objs[o].ver
			if tc.blink {
				s.leave(k, sc.slot(o), kop.ZoneExile, false)
				s.enter(k, o, 0, false, kop.ZoneExile)
				if s.objs[o].zone != kop.ZoneBattlefield {
					t.Fatalf("precondition: the object is in zone %d after the blink, want the battlefield", s.objs[o].zone)
				}
				if s.objs[o].ver == v0 {
					t.Fatalf("precondition: ver = %d before and after the blink, want a new incarnation", v0)
				}
			}
			if tc.taken {
				s.ctrlMove(sc.slot(o), 1)
			}
			s.npend = 0
			s.fireDelayed(k)
			if s.npend != 1 {
				t.Fatalf("%d pending after the fire, want the one stale trigger", s.npend)
			}
			pt := s.pend[0]
			if pt.obj != creator || pt.trigObj != o || pt.srcVer != v0 {
				t.Fatalf("pending obj %d trigObj %d srcVer %d, want source %d, referent %d and the registration version %d",
					pt.obj, pt.trigObj, pt.srcVer, creator, o, v0)
			}
			s.npend = 0
			s.resolveDelayed(k, &stackEntry{kind: seTrigger, obj: pt.obj, trigObj: pt.trigObj, srcVer: pt.srcVer,
				card: pt.card, ab: pt.ab, ctrl: pt.ctrl, trigAmt: pt.trigAmt})
			if got := s.objs[o].zone == kop.ZoneBattlefield; got != !tc.wantSac {
				t.Fatalf("on battlefield after the resolution = %v, want %v (zone %d)", got, !tc.wantSac, s.objs[o].zone)
			}
		})
	}
}
