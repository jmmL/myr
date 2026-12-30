package game

import "github.com/adams-shaun/gorge/engine/cards"

// Format is a game's construction format.
type Format int

const (
	FormatConstructed Format = iota
	FormatCommander
)

// Config builds a game. A replay must be given the values the live game had;
// only the guard fields and ExpectedEvents may differ.
type Config struct {
	Seed uint64
	// Names is each seat's deck identity, which reaches event text.
	// PlayerNames is the display name, falling back to Names.
	Names, PlayerNames []string
	Decks, Sideboards  [][]*cards.Card
	Archetypes         []string
	Tokens             map[string]*cards.Card
	NameUniverse       *cards.Universe
	// NameUniverseNames pins a persisted game's offered names; a live game
	// leaves it nil and derives them from NameUniverse.
	NameUniverseNames []string
	Mulligans         int
	// KeepBest is the seats (one bit each) whose automatic payments keep their
	// most valuable plays open (dirac.Config.KeepBest). It decides which lands
	// a cast taps, so a recording replays only under the value it was played with.
	KeepBest uint8
	// OfferAll is the seats (one bit each) also offered the plays the usual menu leaves out (dirac.Config.OfferAll), and
	// KeepHand the seats whose payments keep as many cards of the hand castable as they can (dirac.Config.KeepHand). A bot
	// that learned with them asks for both (bots.Info). They change asks and payments, so a recording replays only under
	// the values it was played with. Read by dirac alone.
	OfferAll, KeepHand uint8
	// HandSmoother enables an Arena Bo1-style opening-hand smoother for opening
	// deals and London mulligan redraws (dirac.Config.HandSmoother: 0 off, 2..5
	// candidate shuffles). A recording replays only under the value it was
	// played with.
	HandSmoother uint8
	// OpenDivide is the seats (one bit each) asked to divide combat damage that
	// has too many splits to list (dirac.Config.OpenDivide). It adds asks, so a
	// recording replays only under the value it was played with.
	OpenDivide uint8
	// HandTap is the seats (one bit each) offered their own mana taps: at priority, and in a payment window opened by
	// Intent.Announce (dirac/adapter/handtap.go). It adds options to those seats' decisions, so a recording replays only under the
	// value it was played with. Read by dirac alone; the rules engine always offers them.
	HandTap uint8
	// AutoTrample has the rules assign trample damage among two or more
	// blockers, or one, and any division with too many splits to list, for every
	// seat OpenDivide does not name (dirac.Config.AutoTrample).
	// It removes asks, so a recording replays only under the value it was played with.
	AutoTrample bool
	// OldTrample does not ask a trampler's controller to divide against a sole
	// blocker (rules.Config.OldTrample, dirac.Config.OldTrample): games
	// recorded before it was asked replay with it. Nor does it ask for a
	// division with too many splits to list.
	OldTrample        bool
	WindowDiagnostics bool
	// DisablePaidManaCensus narrows the mana census to free-to-tap sources.
	DisablePaidManaCensus bool
	Format                Format
	StartingLife          int32 // 0 is the default for the format
	Commanders            [][]int
	// DraftPartners seats a Commander-draft pair (two commanders that each have
	// partner or may be treated as having it); false keeps CR 903.13 exactly.
	DraftPartners bool
	StartChooser  *int // the seat posed CR 103.1's choice instead of the toss winner
	// GuardDisabled means the host's per-turn guard is off, so the engine's
	// livelock watcher is too.
	GuardDisabled bool
	// NoObjectCap leaves the engine's watcher at its defaults with no bound on
	// the board's size, for rebuilding a recording that may have grown past it.
	NoObjectCap bool
	// ExpectedEvents is a log capacity hint.
	ExpectedEvents int
	// Key is an engine-specific replay key the host records beside the log.
	Key string
}
