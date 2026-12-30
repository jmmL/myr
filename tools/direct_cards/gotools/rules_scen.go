package rules

// Laid over the engine by tools/direct_cards (private top/main): what a runner outside this package needs to read a card test
// the way the oracle runner does. It shares how a test's words are read (references, labels, cast modes) and nothing that
// decides a rule: the shell engine below holds a board to look names up on and never plays.

import (
	"slices"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/state"
)

type (
	ScenCase   = oracleScenario
	ScenSeat   = oracleSeat
	ScenStep   = oracleStep
	ScenAnswer = oracleAnswer
	ScenExpect = oracleExpect
	ScenTarget = oracleAttackTarget
)

func ScenDecode(raw []byte) (ScenCase, error) { return decodeOracleScenario(raw) }

// ScenNames reads a test's references on a board.
type ScenNames struct{ r oracleRun }

func NewScenNames(g *state.Game) *ScenNames {
	return &ScenNames{oracleRun{e: &Engine{G: g}, refs: map[string]state.ObjID{}}}
}

// Bind names the cards a seat's setup placed, in the runner's own order (buildBridge).
func (n *ScenNames) Bind(p int, s ScenSeat) error {
	g, bound, counts := n.r.e.G, map[state.ObjID]bool{}, map[string]int{}
	for _, z := range []struct {
		names []string
		zone  state.Zone
	}{{s.Battlefield, state.ZBattlefield}, {s.Hand, state.ZHand}, {s.Graveyard, state.ZGraveyard},
		{s.Library, state.ZLibrary}, {s.Exile, state.ZExile}, {s.LibraryTop, state.ZLibrary}} {
		for _, name := range z.names {
			want := cards.NormalizeName(name)
			i := slices.IndexFunc(g.Zone(z.zone, state.PlayerID(p)), func(id state.ObjID) bool {
				o := g.Obj(id)
				return !bound[id] && (cards.NormalizeName(n.r.objName(o)) == want || o.FaceIdx == 1 && slices.Contains(s.BackFace, name) &&
					cards.NormalizeName(o.Card.Faces[0].Name) == cards.NormalizeName(strings.Split(name, " // ")[0]))
			})
			if i < 0 {
				return harnessf("setup: p%d's %q is not in its zone after the start", p, name)
			}
			id := g.Zone(z.zone, state.PlayerID(p))[i]
			bound[id] = true
			counts[name]++
			n.r.refs[scenRef(p, name, counts[name])] = id
		}
	}
	return nil
}

func scenRef(p int, name string, k int) string {
	ref := oracleSeatRef(p, name)
	if k > 1 {
		ref += "#" + strconv.Itoa(k)
	}
	return ref
}

func (n *ScenNames) Resolve(ref string) (state.ObjID, error) { return n.r.resolve(ref) }
func (n *ScenNames) Match(d *decision.Decision, pick string, used map[int]bool, groups map[string]bool) (int, error) {
	return n.r.matchPickGrouped(d, pick, used, groups)
}
func (n *ScenNames) ObjName(o *state.Object) string { return n.r.objName(o) }
func (n *ScenNames) Defenders(st ScenStep) ([]ScenTarget, error) {
	return oracleAttackDefenders(&n.r, st)
}
func (n *ScenNames) Attack(d *decision.Decision, attackers []string, defs []ScenTarget) ([]int, error) {
	return oracleAttackChoices(&n.r, d, attackers, defs)
}

func ScenCastMode(st ScenStep, o *state.Object) string        { return oracleCastWantMode(st, o) }
func ScenCastModeMatches(o decision.Option, want string) bool { return oracleCastModeMatches(o, want) }
func ScenActivateKind(k string) bool                          { return oracleActivateKind(k) }
func ScenLabel(label, want string) bool                       { return oracleLabelMatches(label, want) }
func ScenYesNo(pick string) bool                              { return abstractYesNo(pick) }
func ScenSeatRef(s string) (state.PlayerID, bool)             { return parseSeatRef(s) }
func ScenSumFit(d *decision.Decision, c []int) ([]int, bool)  { return oracleSumFitChoices(d, c) }
func ScenZone(name string) (state.Zone, bool)                 { z, ok := oracleZones[name]; return z, ok }
func ScenCounter(k string) string                             { return normCounter(k) }
func ScenColours(s string) string                             { return oracleColourSet(s) }
func ScenPool(m state.Mana) string                            { return poolString(m) }
func ScenPoolWant(s string) string                            { return normPool(s) }
func ScenOptions(d *decision.Decision) string                 { return optionDump(d) }
func ScenKindAlias(k string) string                           { return oracleOfferedKindAlias[k] }
func ScenObserve(d *decision.Decision, st ScenStep) []string {
	return oracleObserveMismatches(d, *st.Observe)
}
func ScenReadsAttackers(x ScenExpect) bool { return oracleExpectReadsPendingAttackers(x) }
func ScenCanAttack(d *decision.Decision, id, def state.ObjID, x ScenExpect, want bool) []string {
	return canAttackFails(d, id, def, x.CanAttack.Attacker, want, x.CanAttack.MaxAttackers)
}
