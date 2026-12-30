package organic

import (
	"bufio"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// Play-surface census (exp 193 C): random self-play on the sample decks, through the bot's own environment (the play
// surface, PlayConfig). At each of the deciding player's own main-phase priority decisions with an empty stack, every
// nonland card in hand that its untapped lands could pay for (mana value and each coloured pip, a land counted for
// every colour it makes) is a spot; the card is offered when an option casts it. Per card it reports spots and the
// share not offered.
//
// A spot counts only when the same menu with those lands' mana floating casts the card (dirac MenuWithPool, exp 249),
// so a card with no legal target, or an additional cost nothing pays, is no spot. The test is a ratchet: testdata/census_known.tsv lists
// each card above the bar with its measured gap and the reason (or "untriaged"). It fails when a card not listed is
// not offered in more than censusBar of at least censusMinSpots spots, or a listed card's gap grows by more than
// censusSlack. CENSUS_GAMES sets the length (default: a short run); CENSUS_OUT writes the full table.
const (
	censusBar      = 0.10
	censusMinSpots = 100
	censusSlack    = 0.10
	censusKnown    = "testdata/census_known.tsv"
)

type censusRow struct {
	name          string
	spots, offers int
}

func (r censusRow) gap() float64 { return 1 - float64(r.offers)/float64(max(r.spots, 1)) }

func TestPlaySurfaceCensus(t *testing.T) {
	steps := 3000
	if v, err := strconv.Atoi(os.Getenv("CENSUS_STEPS")); err == nil && v > 0 {
		steps = v
	}
	const B = 128
	e, b := newTestEnv(t, Config{Decks: sampleDecks(t, 80), Batch: B, Seed: 31, Mulligans: 2})
	actions := make([]int32, B)
	rows := map[string]*censusRow{}
	var rng uint64 = 41
	var spotsAll, decisions int
	var p dirac.Projection
	for step := 0; step < steps; step++ {
		for i := range actions {
			actions[i] = 0
			if b.Active[i] != 1 {
				continue
			}
			sl := e.slots[i]
			s, d := &sl.s, &sl.d
			if d.Kind == dirac.DkPriority && s.ActivePlayer() == d.Player &&
				(s.StepNow() == kop.StepMain1 || s.StepNow() == kop.StepMain2) {
				s.Project(&p)
				if p.NStack == 0 {
					decisions++
					spotsAll += censusSpots(s, d, rows)
				}
			}
			rng = splitmix(rng)
			actions[i] = int32(rng % uint64(b.NOpt[i]))
		}
		if err := e.Step(actions); err != nil {
			t.Fatal(err)
		}
	}
	all := make([]censusRow, 0, len(rows))
	for _, r := range rows {
		all = append(all, *r)
	}
	sort.Slice(all, func(i, j int) bool {
		if all[i].gap() != all[j].gap() {
			return all[i].gap() > all[j].gap()
		}
		return all[i].name < all[j].name
	})
	if out := os.Getenv("CENSUS_OUT"); out != "" {
		var sb strings.Builder
		sb.WriteString("card\tspots\toffered\tnot_offered_share\n")
		for _, r := range all {
			fmt.Fprintf(&sb, "%s\t%d\t%d\t%.4f\n", r.name, r.spots, r.offers, r.gap())
		}
		if err := os.WriteFile(out, []byte(sb.String()), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	known := readCensusKnown(t)
	t.Logf("%d main-phase decisions, %d card spots, %d cards", decisions, spotsAll, len(all))
	var bad []string
	for _, r := range all {
		if r.spots < censusMinSpots {
			continue
		}
		k, listed := known[r.name]
		if r.gap() > censusBar || listed {
			t.Logf("%-32s spots %6d offered %6d not offered %5.1f%% (known %v %s)", r.name, r.spots, r.offers,
				100*r.gap(), listed, k.reason)
		}
		switch {
		case !listed && r.gap() > censusBar:
			bad = append(bad, fmt.Sprintf("%s: not offered in %.1f%% of %d spots (unlisted)", r.name, 100*r.gap(), r.spots))
		case listed && r.gap() > k.gap+censusSlack:
			bad = append(bad, fmt.Sprintf("%s: not offered in %.1f%% of %d spots (listed at %.1f%%)", r.name, 100*r.gap(),
				r.spots, 100*k.gap))
		}
	}
	if decisions == 0 || spotsAll == 0 {
		t.Fatal("the census saw no main-phase spot")
	}
	if len(bad) > 0 {
		t.Fatalf("play-surface census: %d cards fall short (triage each, then list it in %s with the reason):\n  %s",
			len(bad), censusKnown, strings.Join(bad, "\n  "))
	}
}

var censusFork = new(dirac.State)

// censusSpots counts d.Player's affordable nonland hand cards at d and whether d offers to cast each.
func censusSpots(s *dirac.State, d *dirac.Decision, rows map[string]*censusRow) int {
	me := d.Player
	tbl := s.Table()
	// untapped mana lands: how many, and how many make each colour (W U B R G)
	var lands int
	var byCol [5]int
	pools := map[[kop.NumManaKinds]uint8]bool{{}: true} // the pools those lands can make
	for o := dirac.Obj(0); o < dirac.MaxObj; o++ {
		if s.ObjZone(o) != kop.ZoneBattlefield || s.Controller(o) != me || s.Tapped(o) {
			continue
		}
		cd := &tbl.Cards[s.ObjCard(o)]
		if cd.Types&kop.TLand == 0 {
			continue
		}
		var cols kop.ColorMask
		mana := false
		for k := range cd.Abilities {
			if ab := &cd.Abilities[k]; ab.Kind == kop.AbMana {
				mana = true
				cols |= ab.ManaColors
			}
		}
		if !mana {
			continue
		}
		lands++
		next := map[[kop.NumManaKinds]uint8]bool{}
		for pool := range pools {
			for c := 0; c < kop.NumManaKinds; c++ {
				if cols&(1<<c) != 0 || cols == 0 && c == kop.C {
					u := pool
					u[c]++
					next[u] = true
				}
			}
		}
		pools = next
		for c := 0; c < 5; c++ {
			if cols&(1<<c) != 0 {
				byCol[c]++
			}
		}
	}
	n := 0
	floated := map[dirac.Obj]bool{} // cast by some way of tapping the lands
	for pool := range pools {
		var menu dirac.Decision
		s.MenuWithPool(censusFork, me, pool, &menu)
		for _, a := range menu.Options[:menu.N] {
			if a.Kind() == dirac.AkCast {
				floated[dirac.Obj(a.Source())] = true
			}
		}
	}
	casts := func(d *dirac.Decision, o dirac.Obj) bool {
		for _, a := range d.Options[:d.N] {
			if a.Kind() == dirac.AkCast && dirac.Obj(a.Source()) == o {
				return true
			}
		}
		return false
	}
	for _, o := range s.HandObjs(me) {
		c := s.ObjCard(o)
		cd := &tbl.Cards[c]
		if cd.Types&kop.TLand != 0 || manaTotal(cd.Cost) > lands {
			continue
		}
		ok := true
		for col := 0; col < 5; col++ {
			if int(cd.Cost.Pips[col]) > byCol[col] {
				ok = false
			}
		}
		if !ok || !casts(d, o) && !floated[o] {
			continue
		}
		r := rows[cd.Name]
		if r == nil {
			r = &censusRow{name: cd.Name}
			rows[cd.Name] = r
		}
		r.spots++
		n++
		if casts(d, o) {
			r.offers++
		}
	}
	return n
}

type censusEntry struct {
	gap    float64
	reason string
}

func readCensusKnown(t *testing.T) map[string]censusEntry {
	out := map[string]censusEntry{}
	f, err := os.Open(filepath.FromSlash(censusKnown))
	if err != nil {
		return out
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		ln := sc.Text()
		if ln == "" || strings.HasPrefix(ln, "#") || strings.HasPrefix(ln, "card\t") {
			continue
		}
		parts := strings.SplitN(ln, "\t", 3)
		if len(parts) < 2 {
			t.Fatalf("%s: bad line %q", censusKnown, ln)
		}
		g, err := strconv.ParseFloat(parts[1], 64)
		if err != nil {
			t.Fatalf("%s: bad gap in %q", censusKnown, ln)
		}
		e := censusEntry{gap: g}
		if len(parts) == 3 {
			e.reason = parts[2]
		}
		out[parts[0]] = e
	}
	return out
}
