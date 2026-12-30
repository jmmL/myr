package main

import (
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/engine/rules"
)

// The two dirac/gorge divergences the 21 Dec MH3 coverage run (17,664
// lockstep games over std-mh3 and fx-mh3) found, each pinned as a recorded
// game: the recording's own decks, seed and actions, so a re-deal of the
// synthetic pool cannot move the scenario away. Each test replays past the
// recorded divergence in lockstep, asserts the scenario's events in gorge's
// log, and flips its fix's mutation switch to show the recording still
// catches the bug.

// mh3Replay replays a pinned recording against std-mh3 and returns kfuzz's
// exit code and output. A clean run must clear every recorded action.
func mh3Replay(t *testing.T, path string) (int, string) {
	t.Helper()
	corpus, err := cardset.CorpusDir()
	if err != nil {
		t.Skipf("gorge corpus: %v", err)
	}
	if _, err := os.Stat(filepath.Join(corpus, "cardsfolder")); err != nil {
		t.Skipf("gorge corpus has no cardsfolder: %v", err)
	}
	cardsettest.Synth(t, "std-mh3")
	code, stdout, stderr := runKFuzz(t, "-synth", "std-mh3", "-repro", path, "-events", "100000")
	if code > 1 {
		t.Fatalf("exit %d, stderr %q", code, stderr)
	}
	return code, stdout
}

// mh3ReplayClean is mh3Replay that fails unless the replay is clean past the
// whole recording.
func mh3ReplayClean(t *testing.T, path string) string {
	t.Helper()
	rep, err := oracle.ReadRepro(path)
	if err != nil {
		t.Fatal(err)
	}
	code, out := mh3Replay(t, path)
	m := regexp.MustCompile(`repro: no divergence in (\d+) decisions`).FindStringSubmatch(out)
	if code != 0 || m == nil {
		t.Fatalf("exit %d, want a clean replay:\n%s", code, tail(out))
	}
	if n, _ := strconv.Atoi(m[1]); n < len(rep.Actions) {
		t.Fatalf("clean in %d decisions, fewer than the %d recorded", n, len(rep.Actions))
	}
	return out
}

func tail(s string) string { return s[max(0, len(s)-4000):] }

// TestFuzzImprovisePickKeepsTheLifeXCap replays std-mh3 pair 890: Toxic
// Deluge ("as an additional cost, pay X life") cast at 17 life with an
// improvise pick (Archway of Innovation's grant, an untapped Drossclaw).
// The pick pays one generic of mana, never life, so X is still at most the
// payer's life (CR 119.4, 601.2b; gorge xAsk caps by life after the convoke
// credit). dirac's convoke ceiling used to lift the menu to X = 18.
func TestFuzzImprovisePickKeepsTheLifeXCap(t *testing.T) {
	const repro = "testdata/improvise_pick_keeps_life_x_cap.repro.json"
	out := mh3ReplayClean(t, repro)
	_, rest := eventAfter(t, out, `stack_push (p\d) obj=Toxic Deluge#\d+ zone 1>5`)
	eventAfter(t, rest, `decision_ask p0 "choose"`)
	dirac.DebugXPickLifeUncapped = true
	defer func() { dirac.DebugXPickLifeUncapped = false }()
	if code, out := mh3Replay(t, repro); code != 1 || !regexp.MustCompile(`choose:x\(-,-,18\)`).MatchString(out) {
		t.Fatalf("uncapped ceiling: exit %d, want 1 with X = 18 offered by the kernel:\n%s", code, tail(out))
	}
}

// TestFuzzDelayedAttacksTriggerSkipsABlinkedAttacker replays fx-mh3 pair
// 1365: Emissary of Soulfire attacks a player whose Tamiyo Meets the Story
// Circle effect gives each attacker -2/-0, and Distinguished Conjurer blinks
// the Emissary before the triggers resolve. The returned Emissary is a new
// object (CR 400.7), so the trigger's TriggeredAttackerLKICopy no longer names
// it and it keeps its printed power. gorge's event-matched delayed Attacks
// copy used to carry no fire-time stamp for its attacker and pumped the new
// object to -1 power.
func TestFuzzDelayedAttacksTriggerSkipsABlinkedAttacker(t *testing.T) {
	const repro = "testdata/delayed_attacks_trigger_skips_blinked_attacker.repro.json"
	out := mh3ReplayClean(t, repro)
	m, rest := eventAfter(t, out, `delayed_push p\d obj=Tamiyo Meets the Story Circle#\d+ n=2 ctr=TamiyoPump "delayed trigger" Emissary of Soulfire#(\d+)`)
	id := m[1]
	_, rest = eventAfter(t, rest, `move_zone p\d obj=Emissary of Soulfire#`+id+` zone 2>4`)
	_, rest = eventAfter(t, rest, `move_zone p\d obj=Emissary of Soulfire#`+id+` zone 4>2`)
	_, _ = eventAfter(t, rest, `trigger_push p\d obj=Emissary of Soulfire#`+id+` "triggered ability"`)
	rules.DebugDelayedAttackerUnstamped = true
	defer func() { rules.DebugDelayedAttackerUnstamped = false }()
	if code, out := mh3Replay(t, repro); code != 1 || !regexp.MustCompile(`Power: ref=-1 kernel=1`).MatchString(out) {
		t.Fatalf("unstamped attacker: exit %d, want 1 with the blinked Emissary at -1 power in gorge:\n%s", code, tail(out))
	}
}
