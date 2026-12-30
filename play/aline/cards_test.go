//go:build exp297

package main

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"battlesphere/botlist"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/organic"
)

// Numbers that are places in a list all cards of a set share: a new card moves them for old ones, and a network's own
// tables (.orgw) hold what they were (PLACES in organic/card_rows.py). In a step (InsF), by its kind (InsI's first number):
// in other steps the same numbers are amounts. fxPlace is one of FXF's, which can be an amount too.
var insPlaces = [3][]int32{{108}, {75, 111}, {62, 85, 94, 108}}

const fxPlace = 92

// readings is a line for each card of the pool, in the order the networks number them: its name, a short name
// for what a network reads about it but for places in shared lists, and one for all of it.
func readings(p *kop.Table) []string {
	c, x := organic.BuildCardTables(p), organic.BuildCardTablesX(p)
	const ab, ins, fx = organic.MaxAb, organic.MaxAb * organic.MaxIns, organic.MaxAb * organic.FSlots
	lines := make([]string, c.N)
	for i := range lines {
		h, places := sha256.New(), sha256.New()
		to := func(w io.Writer, v any) {
			if err := binary.Write(w, binary.LittleEndian, v); err != nil {
				panic(err)
			}
		}
		put := func(v any) { to(h, v) }
		put(row(c.CardF, i, organic.CardNF))
		put(row(c.AbI, i, ab*organic.AbNI))
		put(row(c.AbF, i, ab*organic.AbNF))
		kinds := row(c.InsI, i, ins*organic.InsNI)
		put(kinds)
		to(places, row(c.InsF, i, ins*organic.InsNF))
		f := slices.Clone(row(c.InsF, i, ins*organic.InsNF))
		for j := range f {
			if at := j % organic.InsNF; at < len(insPlaces) && slices.Contains(insPlaces[at], kinds[j/organic.InsNF*organic.InsNI]) {
				f[j] = 0
			}
		}
		put(f)
		put(row(x.CardXI, i, organic.CardXNI))
		put(row(x.FXI, i, fx*organic.FXNI))
		to(places, row(x.FXF, i, fx*organic.FXNF))
		f = slices.Clone(row(x.FXF, i, fx*organic.FXNF))
		for j := fxPlace; j < len(f); j += organic.FXNF {
			f[j] = 0
		}
		put(f)
		lines[i] = fmt.Sprintf("%s\t%x\t%x", p.CardName(kop.CardID(i)), h.Sum(nil)[:6], places.Sum(nil)[:6])
	}
	return lines
}

func row[T any](v []T, i, n int) []T { return v[i*n : (i+1)*n] }

// moved is what is wrong with now for networks made when the cards read as in was: cards that aren't where they were, and
// cards that say something else. New cards at the end are neither. Only they move places: without any, a place that differs is
// a changed amount.
func moved(was, now []string) (order string, changed []string) {
	for i, w := range was {
		name, _, _ := strings.Cut(w, "\t")
		if i >= len(now) {
			return fmt.Sprintf("card %d, %s, is gone", i, name), nil
		}
		if n, _, _ := strings.Cut(now[i], "\t"); n != name {
			return fmt.Sprintf("card %d is %s and was %s: new cards go to the end of ids.tsv", i, n, name), nil
		}
		rules := func(s string) string { return s[:strings.LastIndex(s, "\t")] }
		if now[i] != w && (len(was) == len(now) || rules(now[i]) != rules(w)) {
			changed = append(changed, name)
		}
	}
	return "", changed
}

// cardList is a short name for the cards and their order (card_list in battlesphere.json, by widen_bots.py).
func cardList(lines []string) string {
	h := sha256.New()
	for _, l := range lines {
		name, _, _ := strings.Cut(l, "\t")
		h.Write([]byte(name + "\n"))
	}
	return fmt.Sprintf("%x", h.Sum(nil)[:6])
}

func TestCardsMoved(t *testing.T) {
	was := []string{"A\t1\t1", "B\t2\t1"}
	for _, c := range []struct {
		now     []string
		order   bool
		changed int
	}{{was, false, 0}, {append(slices.Clone(was), "C\t3\t1"), false, 0}, {[]string{"A\t1\t1", "B\t9\t1"}, false, 1},
		{[]string{"A\t1\t1", "B\t2\t9"}, false, 1}, {[]string{"A\t1\t1", "B\t2\t9", "C\t3\t1"}, false, 0}, {[]string{"A\t1\t1", "B\t9\t1", "C\t3\t1"}, false, 1},
		{[]string{"C\t3\t1", "A\t1\t1", "B\t2\t1"}, true, 0}, {was[:1], true, 0}} {
		if order, changed := moved(was, c.now); (order != "") != c.order || len(changed) != c.changed {
			t.Errorf("%q: %q, %q", c.now, order, changed)
		}
	}
}

// TestCardsAsTrained: each bot in use has a row for every card of its set in this engine, and the cards it knows are where
// they were and say what they said (play/cards-read). play/battlesphere.sh cards puts it right. DATA is the folder with the
// bots' files. For that command: CHANGED is a file for the names of cards that say something else, left out when cards are out
// of place; LIST=write brings play/cards-read up to date.
func TestCardsAsTrained(t *testing.T) {
	_, bots, err := botlist.Read("../battlesphere.json")
	if err != nil {
		t.Fatal(err)
	}
	data := os.Getenv("DATA")
	if data == "" {
		data = "../.."
	}
	raw, err := os.ReadFile("../battlesphere.json")
	if err != nil {
		t.Fatal(err)
	}
	var list struct {
		Bots []struct {
			CardList string `json:"card_list"`
		}
	}
	if err := json.Unmarshal(raw, &list); err != nil {
		t.Fatal(err)
	}
	names := ""
	for i, b := range bots {
		set, err := cardset.ByName(b.Set)
		if err != nil {
			t.Fatal(err)
		}
		pool, err := set.Pool()
		if err != nil {
			t.Fatal(err)
		}
		now := readings(pool)
		file := filepath.Join("../cards-read", b.Set+".tsv")
		var was []string
		if list, err := os.ReadFile(file); err == nil {
			was = strings.Split(strings.TrimSpace(string(list)), "\n")
		} else if os.Getenv("LIST") != "write" { // a set's first list
			t.Fatal(err)
		}
		order, changed := moved(was, now)
		if order != "" {
			t.Fatalf("%s: %s", b.Set, order)
		}
		if os.Getenv("LIST") == "write" {
			if err := os.WriteFile(file, []byte(strings.Join(now, "\n")+"\n"), 0o644); err != nil {
				t.Fatal(err)
			}
			was, changed = now, nil
		}
		for _, c := range changed {
			names += b.Set + "\t" + c + "\n"
		}
		if len(changed) > 0 {
			t.Errorf("%s: the engine now describes %d cards of %s's differently: %q. Look at each. If that is right (a fixed rule, a card "+
				"that couldn't be played before), accept it: ACCEPT=1 play/battlesphere.sh cards", b.Set, len(changed), b.Name, changed)
		}
		net, err := organic.LoadGoNet(filepath.Join(data, b.GoNet))
		if err != nil {
			t.Fatal(err)
		}
		if want := list.Bots[i].CardList; want != "" && (net.C-1 > len(now) || want != cardList(now[:net.C-1])) {
			t.Fatalf("%s was made for other new cards than this engine's: put back play/battlesphere.json and play/cards-read as they were before "+
				"the new cards, then run play/battlesphere.sh cards", b.Name)
		}
		if net.C != len(now)+1 { // row 0 is "no card"
			t.Errorf("%s knows %d cards, the engine's %s has %d: run play/battlesphere.sh cards", b.Name, net.C-1, b.Set, len(now))
		} else if len(was) != len(now) {
			t.Errorf("%s is not up to date: run play/battlesphere.sh cards", file)
		}
	}
	if f := os.Getenv("CHANGED"); f != "" {
		if err := os.WriteFile(f, []byte(names), 0o644); err != nil {
			t.Fatal(err)
		}
	}
}
