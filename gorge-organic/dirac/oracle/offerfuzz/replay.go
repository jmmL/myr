package offerfuzz

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"math/rand/v2"
	"os"
	"path/filepath"
	"runtime/debug"
	"slices"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
)

// corpus is what the card scripts say that the harness needs, by front-face name.
type corpus struct{ land, hurts, extra map[string]bool }

var scanned = map[string]*corpus{}

func scan(cardsDir string) *corpus {
	if c := scanned[cardsDir]; c != nil {
		return c
	}
	c := &corpus{land: map[string]bool{}, hurts: map[string]bool{}, extra: map[string]bool{}}
	filepath.WalkDir(filepath.Join(cardsDir, "cardsfolder"), func(p string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return nil
		}
		h, err := os.Open(p)
		if err != nil {
			return nil
		}
		defer h.Close()
		sc := bufio.NewScanner(h)
		name := ""
		for sc.Scan() {
			l := sc.Text()
			if n, ok := strings.CutPrefix(l, "Name:"); ok && name == "" {
				name = n
			}
			if ty, ok := strings.CutPrefix(l, "Types:"); ok && !c.land[name] {
				c.land[name] = strings.Contains(ty, "Land")
			}
			// casting it takes more than its printed cost
			if strings.HasPrefix(l, "A:SP$ PermanentCreature") && strings.Contains(l, "Cost$") {
				c.extra[name] = true
			}
			if strings.HasPrefix(l, "SVar:DBPain") && strings.Contains(l, "DealDamage") {
				c.hurts[name] = true
			}
		}
		return nil
	})
	scanned[cardsDir] = c
	return c
}

// again plays f's board along its path and tries its option. It says whether
// the same thing went wrong, and returns the failure as it happened this time.
func again(t *table, f Fail) (hit bool, got Fail) {
	got = f
	var g *game
	var path []Step
	want := f.Class + ": " + strings.TrimPrefix(f.Sig, "game: ")
	defer func() {
		if x := recover(); x != nil {
			sig, detail := panicFail(x, debug.Stack())
			hit = f.Class+": "+f.Sig == "panic: game: "+sig
			got.Detail, got.Path = detail, path
		}
		if g != nil {
			dirac.ReleaseTable(g.tb)
		}
	}()
	g, err := t.start(f.Board)
	if err != nil {
		return false, f
	}
	for i := 0; ; i++ {
		g.s.StepInto(g.d)
		if x := g.s.StallReason(); x != 0 {
			return f.Class == "stall" && strings.Contains(f.Sig, dirac.StallName(x)) && len(f.Try) == 0, got
		}
		if g.d.Kind == dirac.DkNone {
			return false, f
		}
		if i == len(f.Path) {
			break
		}
		if f.Class == "reask" || strings.HasPrefix(f.Sig, "asked again") {
			g.reask()
		}
		a, ok := match(g.d, g, g.s, f.Path[i])
		if !ok {
			return false, f
		}
		path = append(path, g.step(g.s, a))
		g.note(a)
		g.s.Apply(a)
	}
	got.Path = path
	if len(f.Try) == 0 {
		switch f.Class {
		case "broken":
			why := g.broken(g.s)
			got.Detail = why
			return why != "" && f.Sig == "broken: "+ruleSig(why)+lastPlay(path), got
		case "illegal":
			sig, detail := g.illegal()
			got.Detail = detail
			return sig != "" && f.Sig == sig+lastPlay(path), got
		case "missing":
			return f.Sig == "not offered: "+g.missing(), got
		}
	}
	if len(f.Try) == 0 {
		c, sig, detail := g.reask()
		got.Detail = detail
		if c != "" {
			sig += lastPlay(path)
		}
		return c+": "+sig == want, got
	}
	a, ok := match(g.d, g, g.s, f.Try[0])
	if !ok {
		return false, f
	}
	// the recorded follow-ups first, then others
	for n := range 40 {
		rng := rand.New(rand.NewPCG(uint64(n), 9))
		next := 1
		pick := func(s *dirac.State, d *dirac.Decision) (dirac.Action, bool) {
			if n == 0 && next < len(f.Try) {
				if b, ok := match(d, g, s, f.Try[next]); ok {
					next++
					return b, true
				}
			}
			return random(rng)(s, d)
		}
		c, sig, detail, did, _ := g.try(a, pick)
		if c+": "+sig == want {
			got.Try, got.Detail = did, detail
			return true, got
		}
	}
	return false, f
}

// shrink takes cards off the board, and answers off the path, while the same
// thing still goes wrong.
func shrink(t *table, f Fail) Fail {
	clone := func(f Fail) Fail {
		b, _ := json.Marshal(f)
		var c Fail
		json.Unmarshal(b, &c)
		return c
	}
	for changed := true; changed; {
		changed = false
		for i := len(f.Path) - 1; i >= 0; i-- {
			if i >= len(f.Path) {
				continue
			}
			c := clone(f)
			c.Path = slices.Delete(c.Path, i, i+1)
			if ok, got := again(t, c); ok {
				f, changed = got, true
			}
		}
		for p := range 2 {
			for z := range 4 {
				zone := func(s *dirac.StartSeat) *[]int {
					return []*[]int{&s.Battlefield, &s.Graveyard, &s.Exile, &s.Hand}[z]
				}
				for i := len(*zone(&f.Board.Seats[p])) - 1; i >= 0; i-- {
					if i >= len(*zone(&f.Board.Seats[p])) {
						continue
					}
					c := clone(f)
					s := &c.Board.Seats[p]
					card := (*zone(s))[i]
					*zone(s) = slices.Delete(*zone(s), i, i+1)
					s.Tapped = slices.DeleteFunc(s.Tapped, func(x int) bool { return x == card })
					s.Counters = slices.DeleteFunc(s.Counters, func(x dirac.StartCounter) bool { return x.Card == card })
					if ok, got := again(t, c); ok {
						f, changed = got, true
					}
				}
			}
			if f.Board.Seats[p].Life != nil && *f.Board.Seats[p].Life != 20 {
				c := clone(f)
				*c.Board.Seats[p].Life = 20
				if ok, got := again(t, c); ok {
					f, changed = got, true
				}
			}
		}
	}
	return f
}

// describe is the board in words.
func describe(f Fail) string {
	var w strings.Builder
	fmt.Fprintf(&w, "%s: %s\n  settings %s, seed %d\n", f.Class, f.Sig, f.Board.Cfg, f.Board.Seed)
	for p, s := range f.Board.Seats {
		names := func(l []int) string {
			var out []string
			for _, i := range l {
				n := f.Board.Decks[p][i]
				if slices.Contains(s.Tapped, i) {
					n += " (tapped)"
				}
				for _, c := range s.Counters {
					if c.Card == i {
						n += fmt.Sprintf(" (%d counters of kind %d)", c.N, c.Kind)
					}
				}
				out = append(out, n)
			}
			return strings.Join(out, ", ")
		}
		for _, a := range s.Attach {
			fmt.Fprintf(&w, "  p%d's %s is attached to %s\n", p, f.Board.Decks[p][a.Card], f.Board.Decks[a.HostSeat][a.HostCard])
		}
		life := int32(20)
		if s.Life != nil {
			life = *s.Life
		}
		fmt.Fprintf(&w, "  p%d life %d\n    battlefield: %s\n    hand: %s\n    graveyard: %s\n    exile: %s\n", p, life, names(s.Battlefield), names(s.Hand), names(s.Graveyard), names(s.Exile))
	}
	for _, x := range f.Path {
		fmt.Fprintf(&w, "  then %v\n", x)
	}
	for _, x := range f.Try {
		fmt.Fprintf(&w, "  FAILING %v\n", x)
	}
	first, _, _ := strings.Cut(f.Detail, "\n")
	fmt.Fprintf(&w, "  %s\n", first)
	return w.String()
}

func readFails(path string) (out []Fail, err error) {
	h, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer h.Close()
	return decodeFails(h)
}

func decodeFails(h io.Reader) (out []Fail, err error) {
	d := json.NewDecoder(h)
	for d.More() {
		var f Fail
		if err := d.Decode(&f); err != nil {
			return nil, err
		}
		out = append(out, f)
	}
	return out, nil
}

// replayFile says which of a file's failures still happen.
func replayFile(path, cardsDir, shrinkTo, only string) int {
	fails, err := readFails(path)
	if err != nil {
		fmt.Println(err)
		return 2
	}
	var out []Fail
	still := 0
	if only != "" {
		fails = slices.DeleteFunc(fails, func(f Fail) bool { return f.Name != only })
		if len(fails) == 0 {
			fmt.Println("no saved fault is named", only)
			return 2
		}
	}
	for _, f := range fails {
		t, err := lower(f.Board.Cards, cardsDir)
		if err != nil {
			fmt.Println("cannot lower:", err)
			return 2
		}
		ok, got := again(t, f)
		if !ok {
			fmt.Printf("gone: %s: %s\n", f.Class, f.Sig)
			out = append(out, f)
			continue
		}
		still++
		if shrinkTo != "" {
			got = shrink(t, got)
		}
		out = append(out, got)
		fmt.Printf("== %s\n", got.Name)
		fmt.Print(describe(got))
	}
	fmt.Printf("%d of %d still fail\n", still, len(fails))
	if shrinkTo != "" {
		h, err := os.Create(shrinkTo)
		if err != nil {
			fmt.Println(err)
			return 2
		}
		defer h.Close()
		e := json.NewEncoder(h)
		for _, f := range out {
			e.Encode(f)
		}
	}
	if still > 0 {
		return 1
	}
	return 0
}
