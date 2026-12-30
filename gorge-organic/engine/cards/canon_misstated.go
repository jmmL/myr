package cards

import "bytes"

var leavesClearsImprint = []byteRewrite{{from: []byte("Execute$ DBCleanup2"), line: true}}

// Upstream scripts that misstate the printed card. The engines read the
// script, so a wrong one is a wrong card everywhere. A script can't be
// committed here, so each entry corrects the few words that are wrong, by
// card name; an upstream fix makes the entry a no-op (its from text is gone).
var misstatedScripts = map[string][]byteRewrite{
	// Neither card has a leaves-the-battlefield ability: the line clears the
	// script's own bookkeeping, on the stack. The engines tie the permission
	// to the permanent instead (rules resolvingHost).
	"Unstable Amulet": leavesClearsImprint,
	"Furious Rise":    leavesClearsImprint,
	// "you may cast that card", which gives no land (CR 305.9). The first
	// script has no description of its permission, the second says "play".
	"Ice Cauldron": rewrites(
		"SVar:STPlay:Mode$ Continuous |",
		"SVar:STPlay:Mode$ Continuous | Description$ You may cast that card. |"),
	"Kayla's Kindling": rewrites("you may play that card.", "you may cast that card."),
	// "if it entered from your graveyard": Origin$ Graveyard alone is any
	// player's graveyard, and a card is only ever in its owner's (CR 404.2).
	// "if a black card was milled this way" is one or more, not exactly one.
	"Grist, Voracious Larva": rewrites(
		"Origin$ Graveyard | Destination$ Battlefield | ValidCard$ Card.Self,Creature.YouCtrl |",
		"Origin$ Graveyard | Destination$ Battlefield | ValidCard$ Card.Self+YouOwn,Creature.YouCtrl+YouOwn |",
		"ConditionPresent$ Card.Black | ConditionCompare$ EQ1",
		"ConditionPresent$ Card.Black | ConditionCompare$ GE1",
	),
	// "may search ... then shuffle": the player may decline, and then doesn't
	// shuffle. The scripts leave out the words their siblings carry (Ghost
	// Quarter, Path to Exile).
	"White Orchid Phantom": rewrites(
		"| DefinedPlayer$ TargetedController | ChangeType$ Land.Basic |",
		"| DefinedPlayer$ TargetedController | Optional$ True | ShuffleNonMandatory$ True | ChangeType$ Land.Basic |",
	),
	// "If you do, put a card ... into your hand": only the payment is optional
	// (CR 608.2c).
	"Ripples of Undeath": rewrites(
		"| Hidden$ True | Origin$ Graveyard,Exile |",
		"| Hidden$ True | Mandatory$ True | Origin$ Graveyard,Exile |",
	),
	// With two cards in the library the second goes to the bottom and none is
	// exiled (ruling, CR 609.3); the script exiled the card it had just put
	// there. With three or more, two are left before the exile.
	"Expressive Iteration": rewrites(
		"DB$ Dig | DigNum$ 1 | ChangeNum$ All |",
		"DB$ Dig | ConditionCheckSVar$ LibraryLeft | ConditionSVarCompare$ GE2 | DigNum$ 1 | ChangeNum$ All |",
		"SVar:DBCleanup:",
		"SVar:LibraryLeft:Count$ValidLibrary Card.YouOwn\nSVar:DBCleanup:",
	),
	// "tap all creatures your opponents control, then put a stun counter on
	// each of those creatures": each of them, not only the ones tapped this
	// way, which is what RememberTapped$ holds.
	"Monstrosity of the Lake": append(rewrites(
		"| RememberTapped$ True | SubAbility$ DBStun",
		"| SubAbility$ DBStun",
		"DB$ PutCounter | CounterType$ STUN | CounterNum$ 1 | Defined$ Remembered | SubAbility$ DBCleanup",
		"DB$ PutCounterAll | ValidCards$ Creature.OppCtrl | CounterType$ STUN | CounterNum$ 1",
	), byteRewrite{from: []byte("SVar:DBCleanup:"), line: true}),
	"Charitable Levy": rewrites(
		"| Destination$ Battlefield | ChangeType$ Plains |",
		"| Destination$ Battlefield | Optional$ True | ShuffleNonMandatory$ True | ChangeType$ Plains |",
	),
}

var nameKey = []byte("Name:")

// correctScript applies the corrections of the script's first face's name.
func correctScript(src []byte) []byte {
	i := bytes.Index(src, nameKey)
	if i < 0 {
		return src
	}
	line, _, _ := bytes.Cut(src[i+len(nameKey):], newline)
	fixes, ok := misstatedScripts[string(bytes.TrimSpace(line))]
	if !ok {
		return src
	}
	return applyRewrites(src, fixes)
}
