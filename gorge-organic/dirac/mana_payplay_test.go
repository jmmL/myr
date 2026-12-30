package dirac

import (
	"fmt"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// untapOwn untaps seat 0's permanents, all but the named ones, which it taps.
func untapOwn(s *State, tapped ...string) {
	k := s.k()
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		sl := m.first()
		s.perms[sl].flags &^= pfTapped | pfSick
		if slices.Contains(tapped, k.t.Cards[s.cardAt(sl)].Name) {
			s.perms[sl].flags |= pfTapped
		}
	}
}

// castThrough plays a, answering each ask with its first option, and reports the
// spell on the stack or resolved: false when the cast was taken back.
func castThrough(s *State, a Action) bool {
	w := new(State)
	w.CopyFrom(s)
	return finishPlay(w, a)
}

// TestSpawnTapsThenIsSacrificed: Eviscerator's Insight ({1}{B}, flashback {4}{B},
// "As an additional cost, sacrifice an artifact or creature") where the only one is
// an Eldrazi Spawn, whose mana the cast needs. Under Path of Annihilation the Spawn
// is tapped for it and then sacrificed (CR 601.2g before 601.2h); sacrificed for
// {C} it would be gone.
func TestSpawnTapsThenIsSacrificed(t *testing.T) {
	const insight = "Eviscerator's Insight"
	for _, tc := range []struct {
		name  string
		board []string
		zone  string
		off   bool
		want  bool
	}{
		{"flashback", []string{"Swamp", "Mountain", "Forest", "Plains", ccPath, offerSpawn}, "grave", false, true},
		{"from hand", []string{"Swamp", ccPath, offerSpawn}, "hand", false, true},
		{"the Spawn makes the black", []string{"Forest", ccPath, offerSpawn}, "hand", false, true},
		{"no Path", []string{"Swamp", offerSpawn}, "hand", false, false},
		{"no Path, two Spawns", []string{"Swamp", offerSpawn, offerSpawn}, "hand", false, true},
		{"one land short", []string{"Swamp", "Mountain", "Forest", ccPath, offerSpawn}, "grave", false, false},
		{"mutation", []string{"Swamp", ccPath, offerSpawn}, "hand", true, false},
	} {
		for i, cfg := range []Config{PlayAllConfig(), PlayConfig(), LockstepConfig(SurfaceFull)} {
			if notSolver(cfg, tc.off) {
				continue
			}
			DebugSpellSacUntapped = tc.off
			sc, _, o := aeScen(t, cfg, tc.board, tc.zone, insight)
			untapOwn(sc.s)
			a, ok := playAt(sc.s, sc.s.objs[o].card, AkCast)
			if got := ok && castThrough(sc.s, a); got != tc.want {
				t.Errorf("%s (config %d): offered %v and cast %v, want %v", tc.name, i, ok, got, tc.want)
			}
			if ok && !tc.want && !tc.off {
				t.Errorf("%s (config %d): offered", tc.name, i)
			}
			DebugSpellSacUntapped = false
		}
	}
}

// TestOwnSacrificeFreesTheTarget: Strength of the Harvest (an Aura for {2}{G/W}) with
// an Eldrazi Spawn, the only creature, wearing a bestowed Springheart Nantuko.
// Sacrificed for {C} before the cast, the Spawn leaves the Nantuko a creature to
// enchant (CR 702.103f, 605.3a, 601.2c).
func TestOwnSacrificeFreesTheTarget(t *testing.T) {
	// (the cast on the Spawn that then pays, which enchants nothing, is TestOnlyTargetOfAnAuraPays)
	defer func() { DebugPlainTapsFirst, DebugPlainTargetKept = false, false }()
	const nantuko, aura = "Springheart Nantuko", "Strength of the Harvest"
	for _, tc := range []struct {
		name  string
		lands int
		off   *bool
		want  bool
	}{
		{"two lands", 2, new(bool), true},
		{"one land", 1, new(bool), false},
		{"mutation", 2, &DebugOwnSacFreesNone, false},
	} {
		for i, cfg := range []Config{PlayAllConfig(), PlayConfig(), LockstepConfig(SurfaceFull)} {
			if DebugSolver && i == 0 {
				continue // (its menu lists the cast on the Spawn; TestSolverSoloSacrifice)
			}
			board := []string{offerSpawn, nantuko}
			for range tc.lands {
				board = append(board, "Forest")
			}
			*tc.off = true
			DebugPlainTargetKept = tc.off == &DebugOwnSacFreesNone
			sc, id, o := aeScen(t, cfg, board, "hand", aura)
			s := sc.s
			untapOwn(s)
			spawn, worn := s.slotOfCard(id[offerSpawn]), s.slotOfCard(id[nantuko])
			s.perms[worn].attached = spawn
			s.touchSl(worn)
			s.touchSl(spawn)
			s.refreshTy(s.k())
			a, ok := playAt(s, id[aura], AkCast)
			if ok != tc.want {
				t.Errorf("%s (config %d): offered %v, want %v", tc.name, i, ok, tc.want)
			}
			if ok {
				w := new(State)
				w.CopyFrom(s)
				host := w.perms[worn].obj
				if !finishPlay(w, a) || w.objs[o].slot == NoSlot || w.perms[w.objs[o].slot].attached != w.objs[host].slot {
					t.Errorf("%s (config %d): the Aura does not enchant the Nantuko", tc.name, i)
				}
				DebugTargetFreedLate, DebugPlainTapsFirst = true, true
				if late := castThrough(s, a); tc.lands == 2 && late != (i != 0) {
					t.Errorf("%s (config %d): cast %v with the Spawn left to the payment", tc.name, i, late)
				}
				DebugTargetFreedLate, DebugPlainTapsFirst = false, false
			}
			*tc.off = false
		}
	}
}

// slotOfCard is seat 0's first permanent of card c.
func (s *State) slotOfCard(c CardID) Slot {
	for m := s.ctrlM[0]; m.any(); m = m.rest() {
		if s.cardAt(m.first()) == c {
			return m.first()
		}
	}
	return NoSlot
}

// TestDualLeavesTheOtherColour: Abstruse Appropriation ({2}{W}{B}) under Archway of
// Innovation's improvise with no artifact to tap: the {W}/{B} land pays {B}, though
// it comes first and three Plains make {W} too (CR 601.2g-h).
func TestDualLeavesTheOtherColour(t *testing.T) {
	const spell, archway = "Abstruse Appropriation", "Archway of Innovation"
	lands := []string{"Island", archway, "Scoured Barrens", "Plains", "Plains", "Plains", "Solar Transformer"}
	for _, off := range []bool{false, true} {
		for i, cfg := range []Config{PlayAllConfig(), PlayConfig(), LockstepConfig(SurfaceFull)} {
			sc, id, o := aeScen(t, cfg, lands, "hand", spell)
			s := sc.s
			untapOwn(s, "Solar Transformer")
			a, ok := playAt(s, id[archway], AkActivate)
			if !ok || !finishPlay(s, a) {
				t.Fatalf("config %d: the Archway is not activated", i)
			}
			DebugWindowOneOrder = off
			a, ok = playAt(s, s.objs[o].card, AkCast)
			if got := ok && castThrough(s, a); got != (!off || i != 2) { // (the bots' payment plans the lands)
				t.Errorf("config %d, mutation %v: cast %v", i, off, got)
			}
			DebugWindowOneOrder = false
		}
	}
}

// TestPrototypePricedPastItsTreasure: Frogmyr Enforcer's prototype cost {3}{R}, with
// affinity for artifacts, where a Treasure is the only red source. The comparison
// menu floats the mana before the cast, which costs one more once the Treasure is
// gone, so it takes one more land.
func TestPrototypePricedPastItsTreasure(t *testing.T) {
	for _, tc := range []struct {
		treasures, lands int
		off, want        bool
	}{
		{3, 1, false, true},  // {R}, and {1}{R} once one is gone
		{3, 0, false, false}, // (each more Treasure sacrificed costs another {1})
		{1, 3, false, true},
		{1, 2, false, false}, // (a legal cast those menus leave out, as gorge does)
		{3, 1, true, false},
	} {
		var board []string
		for range tc.lands {
			board = append(board, "Island")
		}
		for range tc.treasures {
			board = append(board, offerTreasure)
		}
		for i, cfg := range []Config{PlayAllConfig(), PlayConfig(), LockstepConfig(SurfaceFull)} {
			DebugFaceNotRepriced = tc.off
			sc, _, o := aeScen(t, cfg, board, "hand", "Frogmyr Enforcer")
			untapOwn(sc.s)
			var d Decision
			sc.s.StepInto(&d)
			got := false
			for _, a := range d.Options[:d.N] {
				if a.Kind() == AkCast && a.Source() == TCode(o) && a.Mode() == castFace {
					got = true
					if !castThrough(sc.s, a) {
						t.Errorf("%+v (config %d): the cast is taken back", tc, i)
					}
				}
			}
			if want := tc.want || i == 0; got != want {
				t.Errorf("%+v (config %d): offered %v, want %v", tc, i, got, want)
			}
			DebugFaceNotRepriced = false
		}
	}
}

// TestEmergeLeavesTheTapsSomething: Nyxborn Hydra ({X}{G}) with Herigast's emerge and
// the Archway's improvise. Two artifacts tapped for it each pay {1}, so the
// sacrificed creature has to leave two generic mana: X is at least 4 beside Basking
// Broodscale (mana value 2) and Herigast (9) may be sacrificed from X = 11 on (CR 601.2f,
// 702.119a, 702.126a).
func TestEmergeLeavesTheTapsSomething(t *testing.T) {
	const hydra, archway = "Nyxborn Hydra", "Archway of Innovation"
	board := []string{"Island", archway, ccHerigast, "Basking Broodscale", "Goldvein Pick", "Goldvein Pick"}
	for range 6 {
		board = append(board, "Forest")
	}
	for _, off := range []bool{false, true} {
		for i, cfg := range []Config{PlayAllConfig(), PlayConfig(), LockstepConfig(SurfaceFull)} {
			sc, id, o := aeScen(t, cfg, board, "hand", hydra)
			s := sc.s
			untapOwn(s)
			a, ok := playAt(s, id[archway], AkActivate)
			if !ok || !finishPlay(s, a) {
				t.Fatalf("config %d: the Archway is not activated", i)
			}
			DebugEmergeTapsWasted = off
			a, ok = playAt(s, s.objs[o].card, AkMayFlash)
			if !ok {
				t.Fatalf("config %d: no emerge cast", i)
			}
			var d Decision
			for s.Apply(a); ; s.Apply(a) {
				if s.StepInto(&d); d.Sub == ChX || d.Kind == DkPriority {
					break
				}
				a = d.Options[d.N-1] // tap an artifact while one is offered
			}
			if d.Sub != ChX || s.convokePickCount() != 2 {
				t.Fatalf("config %d: X is not asked with two artifacts tapped", i)
			}
			sacs := map[int]string{}
			for _, x := range d.Options[:d.N] {
				w := new(State)
				w.CopyFrom(s)
				w.Apply(x)
				var e Decision
				w.StepInto(&e)
				for _, v := range e.Options[:e.N] {
					sacs[int(x.Mode())] += fmt.Sprint(w.k().t.Cards[w.objs[Obj(v.Source())].card].Cost.MV(), " ")
				}
			}
			low := int(d.Options[0].Mode())
			if off {
				if low == 4 && sacs[4] == "2 " {
					t.Errorf("config %d: the mutation changes nothing", i)
				}
			} else if low != 4 || sacs[4] != "2 " || sacs[10] != "" && sacs[10] != "2 " || sacs[11] == "" {
				t.Errorf("config %d: the lowest X is %d, sacrifices by X %v", i, low, sacs)
			}
			DebugEmergeTapsWasted = false
		}
	}
}

// TestEmergeTapsForNothing: Kappa Cannoneer ({5}{U}, improvise) with the emerge Herigast
// grants. Herigast (mana value 9), sacrificed, leaves {U}, so no artifact can be tapped for
// the cast (CR 601.2f, 702.126a). The bots' menu doesn't offer the tap; the comparison's does,
// as gorge's, and then asks for the sacrifice: a copy of the position must ask it too.
func TestEmergeTapsForNothing(t *testing.T) {
	const kappa, bauble = "Kappa Cannoneer", "Vexing Bauble"
	defer func() { DebugEmergeAskedOnce, DebugEmergeTapsWasted = false, false }()
	for i, cfg := range []Config{PlayAllConfig(), PlayConfig(), LockstepConfig(SurfaceFull)} {
		for _, tc := range []struct {
			name         string
			board        []string
			wasted, once bool
			tap, again   bool // the tap is offered; the sacrifice after it is asked again
		}{
			{"Herigast alone", []string{ccHerigast, bauble, "Island"}, false, false, i != 0, true},
			{"mutation: the tap is offered to bots", []string{ccHerigast, bauble, "Island"}, true, false, true, true},
			{"mutation: the question is lost", []string{ccHerigast, bauble, "Island"}, i == 0, true, true, i == 0},
			{"a Broodscale leaves the tap {1}", []string{ccHerigast, bauble, "Basking Broodscale", "Island", "Island", "Island"}, false, false, true, true},
		} {
			sc, _, o := aeScen(t, cfg, tc.board, "hand", kappa)
			s := sc.s
			untapOwn(s)
			if i != 0 {
				s.pl[0].pool[1] = 4 // the comparison's menus offer the cast once the mana floats
			}
			DebugEmergeTapsWasted, DebugEmergeAskedOnce = tc.wasted, tc.once
			a, ok := playAt(s, s.objs[o].card, AkMayFlash)
			if !ok {
				t.Errorf("%s (config %d): no emerge cast", tc.name, i)
				continue
			}
			s.Apply(a)
			var d Decision
			s.StepInto(&d)
			tap := d.Sub == ChGenConvoke && d.N > 1
			if tap != tc.tap {
				t.Errorf("%s (config %d): the tap is offered: %v", tc.name, i, tap)
			}
			if !tap {
				if !castThrough(s, d.Options[0]) {
					t.Errorf("%s (config %d): the cast is taken back", tc.name, i)
				}
				continue
			}
			s.Apply(d.Options[d.N-1])
			for s.StepInto(&d); d.Sub == ChGenConvoke; s.StepInto(&d) {
				s.Apply(d.Options[0])
			}
			var e Decision
			w := new(State)
			w.CopyFrom(s)
			w.StepInto(&e)
			if again := d.Sub == ChCostSacrifice && e.Sub == d.Sub && slices.Equal(e.Options[:e.N], d.Options[:d.N]); again != tc.again {
				t.Errorf("%s (config %d): sub %d with %d options, then sub %d with %d", tc.name, i, d.Sub, d.N, e.Sub, e.N)
			}
			if tc.again && !castThrough(s, d.Options[0]) {
				t.Errorf("%s (config %d): the cast is taken back", tc.name, i)
			}
		}
	}
}

// TestEmergeTapsFitTheCreature: Herigast's emerge ({6}{R}{R}) with the Archway's improvise.
// Healer's Hawk (mana value 1) leaves {5}{R}{R}, so five of the artifacts are tapped, no more
// (CR 601.2f, 702.119a, 702.126a). Cast for the emerge another Herigast grants ({9}), the Hawk
// leaves {8}.
func TestEmergeTapsFitTheCreature(t *testing.T) {
	const archway, hawk, bauble, elf = "Archway of Innovation", "Healer's Hawk", "Vexing Bauble", "Llanowar Elves"
	defer func() { DebugNoEmergeFit = false }()
	for _, tc := range []struct {
		name    string
		board   []string
		baubles int
		off     bool
		taps    int // the most taps before the Hawk or Elf is sacrificed; -1: the cast isn't offered
	}{
		{"six artifacts, five taps", []string{hawk, "Mountain", "Mountain"}, 6, false, 5},
		{"mutation", []string{hawk, "Mountain", "Mountain"}, 6, true, -1},
		{"eight artifacts", []string{hawk, "Mountain", "Mountain"}, 8, false, 5},
		{"one artifact short", []string{hawk, "Mountain", "Mountain"}, 4, false, -1},
		{"the Elf taps for mana first", []string{elf, "Mountain", "Mountain"}, 4, false, 4},
		{"the granted emerge", []string{hawk, ccHerigast}, 9, false, 8},
		{"the granted emerge, one short", []string{hawk, ccHerigast}, 7, false, 0},
	} {
		if notSolver(PlayAllConfig(), tc.off) {
			continue
		}
		board := append([]string{archway, "Island"}, tc.board...)
		for range tc.baubles {
			board = append(board, bauble)
		}
		sc, id, o := aeScen(t, PlayAllConfig(), board, "hand", ccHerigast)
		s := sc.s
		untapOwn(s)
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatal("the Archway is not activated")
		}
		DebugNoEmergeFit = tc.off
		a, ok := playAt(s, s.objs[o].card, AkMayFlash)
		if ok != (tc.taps >= 0) {
			t.Errorf("%s: offered %v", tc.name, ok)
		}
		if !ok || tc.taps < 0 {
			continue
		}
		// tap while a tap is offered, then sacrifice the one with the least mana value
		var d Decision
		taps, undos := 0, s.undos
		for s.Apply(a); ; s.Apply(a) {
			if s.StepInto(&d); d.Kind != DkChoose || s.undos != undos {
				break
			}
			a = d.Options[0]
			if x := d.Options[d.N-1]; d.Sub == ChGenConvoke && x.Kind() != AkDone {
				a = x
				taps++
			}
		}
		if s.undos != undos || taps != tc.taps {
			t.Errorf("%s: %d taps in a row, taken back %d times", tc.name, taps, s.undos-undos)
		}
	}
}

// TestEmergeBesideTowerAndPath: Herigast's emerge ({6}{R}{R}) with the Archway's improvise.
// Glyph Elemental (mana value 2) leaves {4}{R}{R}: Island, Swamp and Phyrexian Tower make three,
// Idol of False Gods {R} through Path of Annihilation, and an Eldrazi Spawn taps for {R} and is
// then sacrificed for {C} (CR 605.3a).
func TestEmergeBesideTowerAndPath(t *testing.T) {
	const archway, tower, idol, glyph = "Archway of Innovation", "Phyrexian Tower", "Idol of False Gods", "Glyph Elemental"
	for _, tc := range []struct {
		name  string
		board []string
		want  bool
	}{
		{"exactly enough", []string{glyph, offerSpawn, "Swamp", ccPath, idol, tower}, true},
		{"no Swamp", []string{glyph, offerSpawn, ccPath, idol, tower}, false},
		{"no Path", []string{glyph, offerSpawn, "Swamp", "Mountain", idol, tower}, false},
	} {
		sc, id, o := aeScen(t, PlayAllConfig(), append([]string{archway, "Island"}, tc.board...), "hand", ccHerigast)
		s := sc.s
		untapOwn(s)
		if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
			t.Fatal("the Archway is not activated")
		}
		untapOwn(s, archway)
		a, ok := playAt(s, s.objs[o].card, AkMayFlash)
		if ok != tc.want {
			t.Errorf("%s: offered %v", tc.name, ok)
		}
		if ok && !castThrough(s, a) {
			t.Errorf("%s: taken back", tc.name)
		}
	}
}

// TestConvokeFromExileBesideTower: Overrun ({2}{G}{G}{G}) in exile, with Party Thrasher's convoke
// and Phyrexian Tower. An Eldrazi Spawn wears a bestowed Springheart Nantuko; sacrificed for {C}
// it leaves a green creature that convokes for {G} beside two Forests (CR 702.51a, 702.103f).
func TestConvokeFromExileBesideTower(t *testing.T) {
	const overrun, nantuko = "Overrun", "Springheart Nantuko"
	defer func() { DebugNoTapCastFinish = false }()
	for _, tc := range []struct {
		name  string
		lands []string
		off   bool
		want  bool
	}{
		{"two Forests", []string{"Forest", "Forest", "Island"}, false, true},
		{"mutation", []string{"Forest", "Forest", "Island"}, true, false},
		{"one Forest", []string{"Forest", "Island", "Island"}, false, false},
	} {
		if notSolver(PlayAllConfig(), tc.off) {
			continue
		}
		sc, id, o := aeScen(t, PlayAllConfig(), append([]string{"Party Thrasher", offerSpawn, nantuko, "Phyrexian Tower"}, tc.lands...), "exile", overrun)
		s := sc.s
		s.attachTo(s.k(), s.slotOfCard(id[nantuko]), s.slotOfCard(id[offerSpawn]))
		s.refreshTy(s.k())
		*s.mayAt(int(s.g.nmay)) = mayPlay{obj: o, ver: mayVerAt(s, o, kop.ZoneExile, false), ctrl: 0, turn: mayWord(s.turn)}
		s.g.nmay++
		untapOwn(s)
		DebugNoTapCastFinish = tc.off
		a, ok := playAt(s, id[overrun], AkCast)
		if ok != tc.want {
			t.Errorf("%s: offered %v", tc.name, ok)
		}
		if ok && !castThrough(s, a) {
			t.Errorf("%s: taken back", tc.name)
		}
	}
}

// TestSpawnPaysAndATargetStays: the ways to pay for a spell whose only target is an
// Eldrazi Spawn, on the bots' menu. want is the card the spell's Aura or effect ends on.
func TestSpawnPaysAndATargetStays(t *testing.T) {
	const nantuko, harvest, pick, archway = "Springheart Nantuko", "Strength of the Harvest", "Goldvein Pick", "Archway of Innovation"
	for _, tc := range []struct {
		name  string
		board []string
		worn  bool
		spell string
		kind  ActionKind
		off   *bool
		want  string // "" when the cast fails
	}{
		{"improvise pays, the Spawn is enchanted", []string{"Forest", "Forest", pick, pick, archway, "Island"}, true, harvest, AkCast, new(bool), offerSpawn},
		{"mutation: the credit left out", []string{"Forest", "Forest", pick, pick, archway, "Island"}, true, harvest, AkCast, &DebugTargetFreedCredit, nantuko},
		{"the Spawn taps through Path", []string{"Forest", ccPath, offerTreasure}, false, harvest, AkCast, new(bool), offerSpawn},
		{"the same, worn", []string{"Forest", ccPath, offerTreasure}, true, harvest, AkCast, new(bool), offerSpawn},
		{"mutation: the Spawn sacrificed", []string{"Forest", ccPath, offerTreasure}, false, harvest, AkCast, &DebugTargetSacUntapped, ""},
		{"bestowed on the freed Nantuko", []string{"Forest"}, true, "Trickster's Elk", AkBestow, new(bool), nantuko},
		{"bestowed for four", []string{"Plains", "Plains", "Plains"}, true, "Nyxborn Unicorn", AkBestow, new(bool), nantuko},
		{"bestowed, one land short", []string{"Plains", "Plains"}, true, "Nyxborn Unicorn", AkBestow, new(bool), ""},
		{"the Tower takes the Spawn, not the freed Nantuko", []string{"Forest", "Forest", "Forest", "Phyrexian Tower"}, true, "Glasswing Grace", AkCast, new(bool), nantuko},
	} {
		if DebugSolver && (tc.want == nantuko || strings.HasPrefix(tc.name, "mutation")) {
			continue // (its menu lists the cast on the Spawn that pays; TestSolverSoloSacrifice)
		}
		*tc.off = true
		board := append([]string{offerSpawn}, tc.board...)
		if tc.worn {
			board = append(board, nantuko)
		}
		sc, id, o := aeScen(t, PlayAllConfig(), board, "hand", tc.spell)
		s := sc.s
		untapOwn(s)
		spawn := s.slotOfCard(id[offerSpawn])
		on := map[string]Obj{offerSpawn: s.perms[spawn].obj}
		if tc.worn {
			worn := s.slotOfCard(id[nantuko])
			on[nantuko] = s.perms[worn].obj
			s.perms[worn].attached = spawn
			s.touchSl(worn)
			s.touchSl(spawn)
			s.refreshTy(s.k())
		}
		if slices.Contains(tc.board, archway) {
			if a, ok := playAt(s, id[archway], AkActivate); !ok || !finishPlay(s, a) {
				t.Fatalf("%s: the Archway is not activated", tc.name)
			}
		}
		a, ok := playAt(s, id[tc.spell], tc.kind)
		got := ""
		if ok && slices.Contains(tc.board, archway) { // tap both artifacts
			var d Decision
			for s.Apply(a); ; s.Apply(a) {
				s.StepInto(&d)
				if s.convokePickCount() == 2 {
					break
				}
				a = d.Options[d.N-1]
			}
			a = d.Options[0]
		}
		if ok && finishPlay(s, a) && s.objs[o].slot != NoSlot {
			for name, h := range on {
				if sl := s.perms[s.objs[o].slot].attached; sl != NoSlot && s.perms[sl].obj == h {
					got = name
				}
			}
		}
		if got != tc.want || ok && got == "" && !*tc.off {
			t.Errorf("%s: offered %v, ends on %q, want %q", tc.name, ok, got, tc.want)
		}
		*tc.off = false
	}
}

// TestTowerVictimMakesNoManaToo: Glasswing Grace (an Aura for {3}{W/B}{W/B}) with two
// Eldrazi Spawns as the only creatures. A Spawn sacrificed to Phyrexian Tower makes no {C}
// of its own, so two lands leave no creature to enchant (CR 601.2c, 601.2h). With every
// play on the menu, the cast that sacrifices its own target may be there, if it completes:
// it is legal and does nothing (CR 601.2g, 608.2b).
func TestTowerVictimMakesNoManaToo(t *testing.T) {
	const tower = "Phyrexian Tower"
	for _, tc := range []struct {
		name  string
		board []string
		off   bool
		want  bool
	}{
		{"two Swamps", []string{"Swamp", "Swamp"}, false, false},
		{"Plains and Swamp", []string{"Plains", "Swamp"}, false, false},
		{"three Swamps", []string{"Swamp", "Swamp", "Swamp"}, false, true},
		{"three Spawns", []string{"Swamp", "Swamp", offerSpawn}, false, true},
		{"another victim", []string{"Swamp", "Swamp", "Basking Broodscale"}, false, true},
		{"mutation", []string{"Swamp", "Swamp"}, true, false},
	} {
		for i, cfg := range []Config{PlayAllConfig(), PlayConfig(), LockstepConfig(SurfaceFull)} {
			DebugKeepsFodderTwice = tc.off
			sc, id, _ := aeScen(t, cfg, append([]string{offerSpawn, offerSpawn, tower}, tc.board...), "hand", "Glasswing Grace")
			untapOwn(sc.s)
			a, ok := playAt(sc.s, id["Glasswing Grace"], AkCast)
			done := ok && castThrough(sc.s, a)
			if (i == 0 || i == 1 && tc.off) && done && !tc.want { // (that cast, also under the mutation)
				DebugKeepsFodderTwice = false
				continue
			}
			if done != tc.want || ok != (tc.want || tc.off) {
				t.Errorf("%s (config %d): offered %v and cast %v, want %v", tc.name, i, ok, done, tc.want)
			}
			DebugKeepsFodderTwice = false
		}
	}
}
