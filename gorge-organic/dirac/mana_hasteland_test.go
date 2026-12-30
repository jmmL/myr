package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestArenaOfGloryHaste: "{R}, {T}, Exert this land: Add {R}{R}. If any of that
// mana is spent on a creature spell, it gains haste until end of turn." The
// exert keeps the land tapped (CR 701.43a), its plain {T} ability gives no
// haste, its {R}{R} is spent ahead of plain {R} floating beside it (gorge
// pay.emitRestrictedManaSpend), and a unit spent on another mana ability's fee
// grants nothing (CR 106.6).
func TestArenaOfGloryHaste(t *testing.T) {
	deck := []cardset.Entry{{Name: "Arena of Glory", Count: 1}, {Name: "Ashling, Flame Dancer", Count: 1},
		{Name: "Galvanic Discharge", Count: 1}, {Name: "Mountain", Count: 37}}
	tbl, da, _, err := cardsettest.Set(t, "fdnblbmh3").Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	id := map[string]CardID{}
	for _, c := range da {
		id[tbl.Cards[c].Name] = c
	}
	for _, tc := range []struct {
		name, card string
		exert, fee bool
		left       uint8 // rider units still floating after one {R} is spent
		want       bool
	}{
		{"a creature spell", "Ashling, Flame Dancer", true, false, 1, true},
		{"an instant", "Galvanic Discharge", true, false, 1, false},
		{"the plain ability", "Ashling, Flame Dancer", false, false, 0, false},
		{"spent on a mana ability's fee", "Ashling, Flame Dancer", true, true, 1, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := new(State)
			s.Init(tbl, da, da, 1, Config{NoElide: true})
			s.turn, s.active, s.step, s.prio, s.passes, s.ctl = 2, 0, kop.StepMain1, 0, 0, ctlPriority
			sc := &scen{s: s, k: s.k()}
			k := sc.k
			sl := sc.slot(sc.perm(id["Arena of Glory"], 0))
			s.pl[0].pool[kop.R] = 1
			if tc.exert {
				s.filtDo(k, 0, filtStep{sl: sl, ans: 1 + kop.R, gap: true})
				if s.perms[sl].flags&(pfTapped|pfSkipUntap) != pfTapped|pfSkipUntap {
					t.Fatal("not tapped and exerted")
				}
				if got := s.pl[0].pool[kop.R]; got != 2 {
					t.Fatalf("pool {R} %d, want 2", got)
				}
			} else {
				s.pl[0].pool[kop.R]++
				s.artTag(k, 0, sl, kop.R)
			}
			s.pl[0].pool[kop.R]++ // plain {R} floats beside it

			c := id[tc.card]
			o := sc.obj(c, 0)
			s.objs[o].zone = kop.ZoneStack
			e := stackEntry{kind: seSpell, obj: o, card: c, ab: 255, ctrl: 0}
			s.push(e)
			b := s.bld()
			b.bfl, b.e, s.ctl = bflPushed, e, ctlBuild
			cost := kop.ManaCost{Pips: [kop.NumManaKinds]uint8{kop.R: 1}}
			if tc.fee {
				dc, dn := s.deferSnap(0)
				s.pl[0].pool[kop.R]--
				s.deferSync(0, dc, dn)
				s.pl[0].pool[kop.R]++
				if h := &coldHaste.of(s)[0]; h.n[kop.R] != 1 {
					t.Fatalf("rider units %d after the fee, want 1", h.n[kop.R])
				}
			} else {
				s.payFromPool(0, &cost, 0)
			}
			if h := &coldHaste.of(s)[0]; h.n[kop.R] != tc.left || h.open {
				t.Fatalf("rider units left %d (open %v), want %d", h.n[kop.R], h.open, tc.left)
			}
			s.manaHasteRider(k)
			if got := s.stack[s.sp-1].remVer&spellManaHaste != 0; got != tc.want {
				t.Fatalf("haste stamp %v, want %v", got, tc.want)
			}
			if tc.want { // the order is what is tested: with plain mana first none of the rider's is spent
				DebugHasteLandLast = true
				defer func() { DebugHasteLandLast = false }()
				coldHaste.of(s)[0].n[kop.R], s.pl[0].pool[kop.R] = 2, 3
				s.payFromPool(0, &cost, 0)
				if h := &coldHaste.of(s)[0]; h.n[kop.R] != 2 {
					t.Fatalf("rider units %d with the order reversed, want both left", h.n[kop.R])
				}
			}
		})
	}
}
