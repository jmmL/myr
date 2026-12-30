// Keyword expansion split out of keywords.go so that tickets touching
// different keywords stop colliding on one file. Each expander is
// registered by head; a duplicate head panics (registerKeyword).

package cards

import "strconv"

func kwFabricate(f *Face, i int, k, head, param string, has func(kind, line string) bool) {
	// CR 702.123a: "When this permanent enters, you may put N +1/+1
	// counters on it. If you don't, create N 1/1 colorless Servo artifact
	// creature tokens." The election is made as the ability RESOLVES (CR
	// 608.2d): it is no modal ability, so no mode is announced as the trigger
	// goes on the stack (CR 603.3c). The body is therefore a GenericChoice,
	// whose ask effCharm poses at resolution, and never a Charm.
	//
	// The param is a bare literal count on every corpus line (measured:
	// 16 files, values 1/2/3, no trailing fields), so it is spliced in
	// verbatim as CounterNum$/TokenAmount$. The SVar names are
	// minted from i so two Fabricate lines on one face cannot collide,
	// and addKeywordTrigger guards idempotency via the KeywordLine tag,
	// so a second Link() of a cached face adds nothing.
	n := param
	if n == "" {
		n = "1"
	}
	sv := "__kwFabricate" + strconv.Itoa(i)
	pv, tv, gv := sv+"Counter", sv+"Token", sv+"Gone"
	counters, servos, gone := fabricateBodies(n, gv)
	f.setSVar(pv, counters)
	f.setSVar(tv, servos)
	f.setSVar(gv, gone)
	f.addKeywordTrigger(head, k, "Mode$ ChangesZone | Origin$ Any | Destination$ Battlefield | ValidCard$ Card.Self | TriggerDescription$ Fabricate",
		"DB$ GenericChoice | Choices$ "+pv+","+tv, has)
}

// fabricateBodies is fabricate n's two choices, and the tail of the first
// (named gone): a permanent that has left takes no counters, so "if you don't"
// holds and the Servos are made whichever way the player answered.
func fabricateBodies(n, goneName string) (counters, servos, gone string) {
	servos = "DB$ Token | TokenScript$ c_1_1_a_servo | TokenAmount$ " + n +
		" | SpellDescription$ Create " + n + " 1/1 colorless Servo artifact creature tokens."
	return "DB$ PutCounter | Defined$ Self | CounterType$ P1P1 | CounterNum$ " + n +
			" | SubAbility$ " + goneName + " | SpellDescription$ Put " + n + " +1/+1 counters on CARDNAME.",
		servos,
		"DB$ Token | TokenScript$ c_1_1_a_servo | TokenAmount$ " + n +
			" | ConditionPresent$ Card.Self | ConditionCompare$ EQ0"
}

// GrantedFabricateBody is the body of a granted Fabricate N (Cayth, Famed
// Mechanist's "Other nontoken creatures you control have fabricate 1"): the
// printed expansion's choice. A granted keyword is on no face, so svars is the
// table its two modes resolve against. nil for a count that is not a positive
// decimal literal.
func GrantedFabricateBody(n string) (sa *SA, svars map[string]string) {
	if v, err := strconv.Atoi(n); err != nil || v < 1 || strconv.Itoa(v) != n {
		return nil, nil
	}
	counters, servos, gone := fabricateBodies(n, "__kwFabricateGrantedGone")
	svars = map[string]string{
		"__kwFabricateGranted":        "DB$ GenericChoice | Choices$ __kwFabricateGrantedCounter,__kwFabricateGrantedToken",
		"__kwFabricateGrantedCounter": counters,
		"__kwFabricateGrantedToken":   servos,
		"__kwFabricateGrantedGone":    gone,
	}
	return ResolveSVar(svars, "__kwFabricateGranted"), svars
}

func init() { registerKeyword(kwFabricate, "Fabricate") }
