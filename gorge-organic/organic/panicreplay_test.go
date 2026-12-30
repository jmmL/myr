package organic

import (
	"bufio"
	"encoding/json"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/lab"
)

// TestPanicReplay replays one organic PANIC_REPLAY record (exp 179) by hand:
// RP_FILE (a file of the records' log lines), RP_LINE (1-based record),
// RP_MULL (the run's mulligans; the training runs use 2) and RP_ROOT (the
// folder the record's deck paths are relative to). The record's own moves
// are applied in order, so a game that panicked in its real line panics
// again here. Skipped without RP_FILE.
func TestPanicReplay(t *testing.T) {
	f := os.Getenv("RP_FILE")
	if f == "" {
		t.Skip("no RP_FILE")
	}
	want, _ := strconv.Atoi(os.Getenv("RP_LINE"))
	mull, _ := strconv.Atoi(os.Getenv("RP_MULL"))
	fh, err := os.Open(f)
	if err != nil {
		t.Fatal(err)
	}
	defer fh.Close()
	sc := bufio.NewScanner(fh)
	sc.Buffer(make([]byte, 1<<20), 1<<24)
	n := 0
	var rec struct {
		Panic       string
		Set         string
		Seed        uint64
		Decks       [2]string
		Moves       []uint32
		OfferAll    uint8 `json:"offer_all"`
		KeepHand    uint8 `json:"keep_hand"`
		Solver      uint8 `json:"solver"`
		SacMana     uint8 `json:"sac_mana"`
		SacTreasure uint8 `json:"sac_treasure"`
		OldFees     bool  `json:"old_fees"`
	}
	for sc.Scan() {
		l := sc.Text()
		i := strings.Index(l, "{")
		if i < 0 {
			continue
		}
		n++
		if n == want {
			if err := json.Unmarshal([]byte(l[i:]), &rec); err != nil {
				t.Fatal(err)
			}
			break
		}
	}
	set, err := cardset.ByName(rec.Set)
	if err != nil {
		t.Fatal(err)
	}
	var dk [2]lab.Deck
	for i := range dk {
		if dk[i], err = lab.ReadDeck(filepath.Join(os.Getenv("RP_ROOT"), rec.Decks[i])); err != nil {
			t.Fatal(err)
		}
	}
	tbl, a, b, err := set.Matchup(dk[0].Cards, dk[1].Cards)
	if err != nil {
		t.Fatal(err)
	}
	dirac.Register(tbl)
	cfg := dirac.PlayConfig()
	cfg.OfferAll = rec.OfferAll // exp 249
	cfg.KeepHand, cfg.Solver, cfg.SacMana, cfg.SacTreasure, cfg.PlanFees = rec.KeepHand, rec.Solver, rec.SacMana, rec.SacTreasure, !rec.OldFees
	cfg.Mulligans = uint8(mull)
	var decks [dirac.MaxSeats][]dirac.CardID
	decks[0], decks[1] = a, b
	var s dirac.State
	s.InitN(tbl, decks, 2, rec.Seed, cfg)
	defer func() {
		if r := recover(); r != nil {
			t.Logf("panic after %d moves: %v (record: %s)", n, r, rec.Panic)
			panic(r)
		}
	}()
	var d dirac.Decision
	for n = 0; n < len(rec.Moves); n++ {
		s.StepInto(&d)
		mv := dirac.Action(rec.Moves[n])
		ok := false
		for j := 0; j < int(d.N); j++ {
			if d.Options[j] == mv {
				ok = true
			}
		}
		if n == len(rec.Moves)-1 {
			t.Logf("last move %v (kind %v src %d tgt %d mode %d) of decision kind %v options %v", mv, mv.Kind(), mv.Source(), mv.Target(), mv.Mode(), d.Kind, d.Options[:d.N])
		}
		if !ok {
			t.Fatalf("move %d %v not offered (desync); %d options, kind %v", n, mv, d.N, d.Kind)
		}
		s.Apply(mv)
	}
	s.StepInto(&d)
	t.Logf("replayed %d moves without a panic; next decision kind %v with %d options", n, d.Kind, d.N)
}
