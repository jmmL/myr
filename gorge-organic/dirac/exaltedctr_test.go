package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// TestExaltedCounterFiresPerCounter: each exalted counter is its own instance
// of exalted (CR 122.1b, 113.2c), so a lone attacker triggers once per counter
// on its controller's permanents. The counters of a kind share the newest
// one's timestamp (CR 613.7c): a loss of all abilities newer than it takes
// them all, and one more counter brings them all back.
func TestExaltedCounterFiresPerCounter(t *testing.T) {
	sc, id := newSetScenTweak(t, "fdnblbmh3", []cardset.Entry{
		{Name: "Emissary of Soulfire", Count: 2}, {Name: "Savannah Lions", Count: 4}, {Name: "Utter Insignificance", Count: 1}, {Name: "Plains", Count: 8},
	}, nil)
	lion, lion2 := sc.perm(id["Savannah Lions"], 0), sc.perm(id["Savannah Lions"], 0)
	put := func(o Obj, n int) { sc.s.perms[sc.slot(o)].addCtrN(sc.s, int(kop.CtrExalted), n) }
	want := func(what string, n int, objs ...Obj) {
		t.Helper()
		for _, o := range []Obj{lion, lion2} {
			sc.s.perms[sc.slot(o)].flags &^= pfAttacking
		}
		for _, o := range objs {
			p := &sc.s.perms[sc.slot(o)]
			p.flags |= pfAttacking
			p.atk = TCode(PlayerTarget1)
		}
		sc.s.nAttackers = uint8(len(objs))
		sc.s.npend = 0
		sc.s.fireAttacksGen(sc.k)
		if got := int(sc.s.npend); got != n {
			t.Fatalf("%s: %d exalted triggers, want %d", what, got, n)
		}
	}
	want("no counter", 0, lion)
	put(lion, 1)
	want("one counter", 1, lion)
	put(lion, 1)
	want("two counters", 2, lion)
	want("two counters, two attackers", 0, lion, lion2)
	put(lion2, 1)
	want("a third counter on a creature staying home", 3, lion)

	aura := sc.perm(id["Utter Insignificance"], 1)
	sc.s.perms[sc.slot(aura)].attached = sc.slot(lion)
	want("the attacker lost its abilities", 1, lion)
	put(lion, 1)
	want("a counter after the loss", 4, lion)
}

// TestExaltedCounterListedBeforeGrantedMentor: a creature whose own face has
// no attack trigger lists an exalted counter's trigger before a granted
// mentor, gorge's order (its keyword walks: Melee, exalted, then the other
// attack keywords). The rules let the controller order the two (CR 603.3b);
// the engines must only number them alike, or an answer picks a different one.
func TestExaltedCounterListedBeforeGrantedMentor(t *testing.T) {
	sc, id := newSetScenTweak(t, "fdnblbmh3", []cardset.Entry{
		{Name: "Emissary of Soulfire", Count: 2}, {Name: "Savannah Lions", Count: 4}, {Name: "Nyxborn Unicorn", Count: 1}, {Name: "Plains", Count: 8},
	}, nil)
	lion := sc.perm(id["Savannah Lions"], 0)
	aura := sc.perm(id["Nyxborn Unicorn"], 0)
	sc.s.perms[sc.slot(aura)].attached = sc.slot(lion)
	p := &sc.s.perms[sc.slot(lion)]
	p.addCtrN(sc.s, int(kop.CtrExalted), 1)
	var got []string
	sc.s.slotTriggers(sc.k, sc.slot(lion), func(a *kop.Ability) bool {
		return a.Trig.Event == kop.TrigAttacks || a.ExaltedTrig
	}, func(l trigListener, a *kop.Ability) { got = append(got, sc.k.t.Cards[l.card].Name) })
	if len(got) != 2 || got[0] != "Emissary of Soulfire" || got[1] != "Nyxborn Unicorn" {
		t.Fatalf("listed %q, want the exalted counter's trigger, then mentor", got)
	}
}
