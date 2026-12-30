package offerfuzz

import (
	"bufio"
	"encoding/json"
	"os"
	"regexp"
	"slices"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestSavedFaultsStayFixed replays every saved board whose line in
// testdata/known.txt is gone: its fault is fixed and must not come back.
func TestSavedFaultsStayFixed(t *testing.T) {
	cards, err := cardset.CorpusDir()
	if err != nil {
		t.Skip(err)
	}
	var open []*regexp.Regexp
	b, err := os.ReadFile("testdata/known.txt")
	if err != nil {
		t.Fatal(err)
	}
	for _, l := range strings.Split(string(b), "\n") {
		if _, re, ok := strings.Cut(l, "\t"); ok && !strings.HasPrefix(l, "#") {
			open = append(open, regexp.MustCompile(re))
		}
	}
	h, err := os.Open("testdata/faults.jsonl")
	if err != nil {
		t.Fatal(err)
	}
	defer h.Close()
	sc := bufio.NewScanner(h)
	sc.Buffer(nil, 1<<22)
	for sc.Scan() {
		var f Fail
		if err := json.Unmarshal(sc.Bytes(), &f); err != nil {
			t.Fatal(err)
		}
		key := f.Class + ": " + strings.TrimPrefix(f.Sig, "game: ")
		if slices.ContainsFunc(open, func(re *regexp.Regexp) bool { return re.MatchString(key) }) {
			continue
		}
		tb, err := lower(append(slices.Concat(f.Board.Decks[0], f.Board.Decks[1]), basics...), cards)
		if err != nil {
			t.Fatal(err)
		}
		if hit, _ := again(tb, f); hit {
			t.Errorf("back again: %s\n%s", key, describe(f))
		}
	}
	if err := sc.Err(); err != nil {
		t.Fatal(err)
	}
}
