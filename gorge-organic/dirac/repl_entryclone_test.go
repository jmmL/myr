package dirac

import (
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// cloneEntryFix is a table with a Shape-like creature that may enter as a
// copy of an artifact or creature you control, two Velocipede-like artifacts
// (each other creature you control enters with a +1/+1 counter), a Bear and a
// Rock (an artifact that is no creature, so no Velocipede matches a copy of it).
type cloneEntryFix struct {
	sc         *scen
	v1, v2     Obj
	bear, rock Obj
	sp         Obj
	shape      CardID
}

func newCloneEntryFix(t *testing.T) *cloneEntryFix {
	t.Helper()
	deck := []cardset.Entry{{Name: "Plains", Count: 20}}
	set := cardsettest.Set(t, "fdn")
	tbl, _, _, err := set.Matchup(deck, deck)
	if err != nil {
		t.Fatal(err)
	}
	var pl CardID = 255
	for i := range tbl.Cards {
		if tbl.Cards[i].Name == "Plains" {
			pl = CardID(i)
		}
	}
	tbl.Filters = append(tbl.Filters,
		kop.Filter{Types: kop.TCreature, Ctrl: kop.CtrlYou, Flags: kop.FOther, Zone: kop.ZoneBattlefield},
		kop.Filter{Types: kop.TArtifact | kop.TCreature, Ctrl: kop.CtrlYou, Flags: kop.FOther, Zone: kop.ZoneBattlefield})
	creatureF := kop.FilterID(len(tbl.Filters) - 2)
	copyF := kop.FilterID(len(tbl.Filters) - 1)
	base := CardID(len(tbl.Cards))
	shapeCost := kop.ManaCost{Generic: 3}
	shapeCost.Pips[kop.U] = 1
	tbl.Cards = append(tbl.Cards,
		kop.CardDef{Name: "Shape", Types: kop.TCreature, Cost: shapeCost, Abilities: []kop.Ability{
			{Kind: kop.AbReplacement, Repl: kop.Repl{Kind: kop.ReplEntersProgram}, Prog: []kop.Instr{
				{Op: kop.OpBecomeCopy, Obj: kop.RefReplaced, C: 1, F: copyF}}}}},
		kop.CardDef{Name: "Counter Source", Types: kop.TArtifact, Abilities: []kop.Ability{
			{Kind: kop.AbReplacement, Repl: kop.Repl{Kind: kop.ReplOthersEnterProgram, Filter: creatureF}, Prog: []kop.Instr{
				{Op: kop.OpEnterWithCounters, Obj: kop.RefReplaced, A: kop.Const(1), C: int16(kop.CtrP1P1)}}}}},
		kop.CardDef{Name: "Bear", Types: kop.TCreature, Power: 2, Toughness: 2},
		kop.CardDef{Name: "Rock", Types: kop.TArtifact},
	)
	sc := newScenTableLib(t, tbl, pl, Config{NoElide: true})
	if sc.k.gen == nil {
		t.Fatal("the fixture table has no generated tables")
	}
	sc.s.g.on = true
	f := &cloneEntryFix{sc: sc, shape: base}
	f.v1 = sc.perm(base+1, 0)
	f.v2 = sc.perm(base+1, 0)
	f.bear = sc.perm(base+2, 0)
	f.rock = sc.perm(base+3, 0)
	f.sp = sc.hand(base, 0)
	sc.s.pl[0].pool[kop.U] = 4
	return f
}

// elect casts the Shape and answers its copy election with target.
func (f *cloneEntryFix) elect(t *testing.T, target Obj) {
	t.Helper()
	sc, s := f.sc, f.sc.s
	sc.castCard(t, f.sp)
	for i := 0; i < 40; i++ {
		d := s.Step()
		switch {
		case d.Kind == DkChoose && d.Sub == ChGenClone:
			for j := 0; j < int(d.N); j++ {
				if Obj(d.Options[j].Source()) == target && d.Options[j].Mode() == 0 {
					s.Apply(d.Options[j])
					return
				}
			}
			t.Fatalf("%d is not among the clone options %v", target, d.Options[:d.N])
		case d.Kind == DkPriority:
			s.Apply(MakeAction(AkPass, 0, 0, 0))
		default:
			t.Fatalf("decision kind %d sub %d before the clone election", d.Kind, d.Sub)
		}
	}
	t.Fatal("no clone election")
}

// TestCloneEntryCopyIsAppliedFirst: CR 616.1c applies the copy before the two
// counter sources, which commute, so nothing is asked and the permanent spell
// enters as it resolves. They are matched against it as the copy (CR 616.1f):
// a copy of an artifact that is no creature gets no counter.
func TestCloneEntryCopyIsAppliedFirst(t *testing.T) {
	for name, want := range map[string]int{"bear": 2, "rock": 0} {
		f := newCloneEntryFix(t)
		sc := f.sc
		target := f.bear
		if name == "rock" {
			target = f.rock
		}
		f.elect(t, target)
		if !sc.onBF(f.sp) || sc.s.ctl != ctlPriority {
			t.Fatalf("%s: on battlefield %v ctl %d, want entered with no order asked", name, sc.onBF(f.sp), sc.s.ctl)
		}
		sl := sc.slot(f.sp)
		if sc.s.perms[sl].ovr.flags&ovCopy == 0 {
			t.Fatalf("%s: the permanent is not a copy", name)
		}
		if n := sc.s.perms[sl].ctrN(sc.s, int(kop.CtrP1P1)); int(n) != want {
			t.Fatalf("%s: %d counters, want %d", name, n, want)
		}
	}
}

// TestCloneEntryOrderNineCandidatesStall: gorge asks whatever the number of
// competing sources (measured up to 17 options), and the kernel holds eight, so
// a ninth candidate is a declared capacity stall, never a silent no-ask.
func TestCloneEntryOrderNineCandidatesStall(t *testing.T) {
	f := newCloneEntryFix(t)
	sc := f.sc
	for i := 0; i < 6; i++ {
		sc.perm(f.shape+1, 0) // eight counter sources and the Shape's own line: nine
	}
	f.elect(t, f.bear)
	if sc.s.g.stalled != StallReplCands || !sc.s.over {
		t.Fatalf("stalled %d over %v, want StallReplCands and the game stopped", sc.s.g.stalled, sc.s.over)
	}
	if sc.onBF(f.sp) {
		t.Fatal("the permanent entered under a competition the kernel cannot ask")
	}
}
