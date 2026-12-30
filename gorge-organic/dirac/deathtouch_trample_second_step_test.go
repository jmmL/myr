package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
	v "github.com/adams-shaun/gorge/dirac/vanilla"
)

// A double-striking deathtouch trampler blocked by an indestructible creature:
// the blocker survives its first strike, and in the second damage step it has to
// be assigned 1 again, since only a nonzero amount of deathtouch damage is lethal
// (CR 702.2c, 702.19b).
func TestDeathtouchSecondStrikeAssignsOneAgain(t *testing.T) {
	sc := newScen(t, Config{NoElide: true})
	dm := sc.perm(v.ColossalDreadmaw, 0) // 6/6 trample
	sc.s.perms[sc.slot(dm)].eotKw |= kop.KwDoubleStrike | kop.KwDeathtouch
	giant := sc.perm(v.HillGiant, 1) // 3/3
	sc.s.perms[sc.slot(giant)].eotKw |= kop.KwIndestructible
	sc.combat(t, []Obj{dm}, [][2]Obj{{giant, dm}})
	if g := sc.s.perms[sc.slot(giant)]; sc.s.pl[1].life != 10 || g.damage != 2 {
		t.Fatalf("defender life %d, blocker damage %d, want 10 and 2 (1 to the blocker and 5 over, twice)", sc.s.pl[1].life, g.damage)
	}
}

// The mark counts for one state-based check (CR 704.5h): an indestructible
// creature that loses the keyword afterwards stays, with its 1 damage.
func TestDeathtouchMarkIsSpentByTheCheck(t *testing.T) {
	for _, keeps := range []bool{true, false} {
		sc := newScen(t, Config{NoElide: true})
		giant := sc.perm(v.HillGiant, 1) // 3/3
		sl := sc.slot(giant)
		if keeps {
			sc.s.perms[sl].eotKw |= kop.KwIndestructible
		}
		sc.s.perms[sl].damage = 1
		sc.s.perms[sl].markDT(1)
		sc.s.touchSl(sl)
		sc.s.sba(sc.k)
		if keeps != sc.onBF(giant) {
			t.Fatalf("after the check: on the battlefield %v, want %v", sc.onBF(giant), keeps)
		}
		if !keeps {
			continue
		}
		sc.s.perms[sl].eotKw &^= kop.KwIndestructible
		sc.s.touchSl(sl)
		sc.s.sba(sc.k)
		if !sc.onBF(giant) || sc.s.perms[sl].damage != 1 {
			t.Fatal("the giant died of damage dealt before the last check")
		}
	}
}
