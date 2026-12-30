package dirac

import (
	"bufio"
	"errors"
	"fmt"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"
	"testing"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/cardset/cardsettest"
	"github.com/adams-shaun/gorge/dirac/kop"
)

// The offer cover: does the priority menu hold every play the player could
// make by tapping lands first? The bot environment has no "tap a land for
// mana" action, so a play the engine lists only once the mana floats is a
// play the bot never sees.
//
// At every priority decision of random games the sweep forks the state, taps
// the player's plain mana sources into the pool in every colour combination,
// and asks for the menu again. The engine's own legality answers both asks, so
// targets, additional costs and timing are checked by construction. A play in
// the second menu and not in the first is WITHHELD.
//
// It also plays out every play that PlayAllConfig adds over PlayConfig, with
// random answers, and counts the ones that end reversed or stalled, or that
// no combination of taps reaches (EXTRA).
//
// Not covered: a play both asks refuse, and mana from sacrifice, pain,
// restricted-use and X sources (so a play only those pay for goes unseen, and
// may be reported EXTRA).
//
// COVER_GAMES (per set) and COVER_WORKERS size the sweep; COVER_PLAY=1 runs it
// on PlayConfig and only prints.

const (
	coverMaxPools = 400
	coverMaxSteps = 3000
	coverKnown    = "testdata/offercover_known.tsv"
)

type coverRow struct {
	name                            string
	kind                            ActionKind
	mode                            uint8
	offered, withheld               int
	added                           int // offered by PlayAllConfig, not by PlayConfig
	extra, reversed, stalled        int // of those added
	exWithheld, exExtra, exRv, exSt string
	lost                            int // PlayConfig offered it and PlayAllConfig does not
	exLost                          string
	begun, fewer                    int // begun to compare the first question; of those, the hand-tapped line had one more answer
	exFewer                         string
}

type coverStats struct {
	rows       map[string]*coverRow
	games, dec int
	panics     []string
}

func (r *coverRow) key() string { return fmt.Sprintf("%s|%d|%d", r.name, r.kind, r.mode) }

func (cs *coverStats) row(s *State, a Action) *coverRow {
	n := coverRow{name: s.k().t.Cards[s.objs[Obj(a.Source())].card].Name, kind: a.Kind(), mode: a.Mode()}
	r := cs.rows[n.key()]
	if r == nil {
		r = &n
		cs.rows[n.key()] = r
	}
	return r
}

func (cs *coverStats) add(o *coverStats) {
	cs.games += o.games
	cs.dec += o.dec
	cs.panics = append(cs.panics, o.panics...)
	for key, r := range o.rows {
		t := cs.rows[key]
		if t == nil {
			cs.rows[key] = r
			continue
		}
		t.offered += r.offered
		t.withheld += r.withheld
		t.added += r.added
		t.extra += r.extra
		t.reversed += r.reversed
		t.stalled += r.stalled
		t.begun += r.begun
		t.lost += r.lost
		t.fewer += r.fewer
		for _, e := range [][2]*string{{&t.exWithheld, &r.exWithheld}, {&t.exExtra, &r.exExtra}, {&t.exRv, &r.exRv}, {&t.exSt, &r.exSt}, {&t.exFewer, &r.exFewer}, {&t.exLost, &r.exLost}} {
			if *e[0] == "" {
				*e[0] = *e[1]
			}
		}
	}
}

// coverPool returns a pool and the sweep's cards in it: every playable card,
// less the ones of the pool named by except.
func coverPool(tb testing.TB, name, except string) (cardset.Set, []string) {
	set := cardsettest.Set(tb, name)
	skip := map[string]bool{}
	if except != "" {
		for _, n := range cardsettest.Set(tb, except).Names() {
			skip[n] = true
		}
	}
	var names []string
	ok := set.Supported()
	for i, n := range set.Names() {
		if i < set.NumCards() && ok[i] && !skip[n] {
			names = append(names, n)
		}
	}
	return set, names
}

// coverVecs lists the distinct pools p's plain tap sources can make together,
// and taps them in w. except is left untapped.
func coverVecs(w *State, k *prep, p uint8, landsOnly bool, except Obj) [][kop.NumManaKinds]uint8 {
	vecs := [][kop.NumManaKinds]uint8{w.pl[p].pool}
	for m := w.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		if landsOnly && k.t.Cards[w.cardAt(sl)].Types&kop.TLand == 0 || w.perms[sl].obj == except {
			continue
		}
		if !w.canTapForMana(k, sl) || !w.ownManaUsable(k, sl) {
			continue
		}
		pc := w.manaPCGen(k, sl)
		if !pc.manaTap || pc.manaSac || pc.manaSacOnly || pc.painOnly || pc.manaN == 0 || pc.restrFee != 0 || pc.restrU != 0 ||
			pc.restrLife != 0 || pc.manaXv != ([kop.NumManaKinds]uint8{}) {
			continue
		}
		mask := w.srcMaskAt(pc, sl)
		if mask == 0 {
			continue
		}
		w.perms[sl].flags |= pfTapped
		w.touchSl(sl)
		seen := map[[kop.NumManaKinds]uint8]bool{}
		var next [][kop.NumManaKinds]uint8
		for _, v := range vecs {
			for c := 0; c < kop.NumManaKinds; c++ {
				if mask&(1<<c) == 0 {
					continue
				}
				u := v
				u[c] += pc.manaN
				if !seen[u] && len(next) < coverMaxPools {
					seen[u] = true
					next = append(next, u)
				}
			}
		}
		vecs = next
	}
	return vecs
}

func coverOpts(d *Decision) map[Action]bool {
	m := make(map[Action]bool, d.N)
	for _, a := range d.Options[:d.N] {
		m[a] = true
	}
	return m
}

// coverBoard describes p's side of the table for a failure message.
func coverBoard(s *State, p uint8) string {
	k := s.k()
	var bf []string
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		sl := m.first()
		nm := k.t.Cards[s.cardAt(sl)].Name
		if s.perms[sl].flags&pfTapped != 0 {
			nm += " (tapped)"
		}
		bf = append(bf, nm)
	}
	return strings.Join(bf, ", ")
}

// coverCheck compares decision d of s with the menus the player reaches by
// tapping by hand; w is scratch.
func coverCheck(s, w, tapped *State, d *Decision, cs *coverStats, r *coverRNG, tag string) {
	k := s.k()
	p := d.Player
	have := coverOpts(d)
	added := map[Action]bool{} // what PlayAllConfig adds, less what a tapped pool offers
	if !s.offerAll(p) {
		for a := range have {
			cs.row(s, a).offered++
		}
	} else {
		w.CopyFrom(s)
		w.offerM = 0
		var f Decision
		w.StepInto(&f)
		plain := coverOpts(&f)
		for _, a := range d.Options[:d.N] {
			row := cs.row(s, a)
			row.offered++
			if !plain[a] {
				row.added++
				added[a] = true
				coverFinish(s, w, p, a, r, row, tag)
			}
		}
		for _, a := range f.Options[:f.N] {
			if !have[a] {
				w.CopyFrom(s)
				w.offerM = 0
				var pr coverRow // a cast PlayConfig offers and no line completes is no loss
				tapped.CopyFrom(w)
				coverFinish(tapped, w, p, a, r, &pr, tag)
				if pr.reversed+pr.stalled > 0 {
					continue
				}
				if DebugSolver && (soloOffered(k, s, d) || !creatureSpell(k, s, a) && coverHas(s, p, "Clement, the Worrywort")) {
					continue // offered once the sacrifice is made; its Frogs' mana pays for creature spells alone
				}
				row := cs.row(s, a)
				row.lost++
				if row.exLost == "" {
					row.exLost = tag + "\n      own board: " + coverBoard(s, p)
				}
			}
		}
	}
	w.CopyFrom(s)
	for c := range w.pl[p].pool {
		w.pl[p].pool[c] = 30
	}
	var f Decision
	w.StepInto(&f)
	missing := map[Action]bool{}
	for _, a := range f.Options[:f.N] {
		if !have[a] {
			missing[a] = true
		}
	}
	passes := []struct {
		landsOnly bool
		except    Obj
	}{{true, NoObj}, {false, NoObj}}
	for _, m := range []map[Action]bool{missing, added} { // an ability whose own source must stay untapped
		for a := range m {
			if a.Kind() == AkActivate {
				passes = append(passes, struct {
					landsOnly bool
					except    Obj
				}{false, Obj(a.Source())})
			}
		}
	}
	for _, ps := range passes {
		if len(missing) == 0 && len(added) == 0 {
			return
		}
		w.CopyFrom(s)
		vecs := coverVecs(w, k, p, ps.landsOnly, ps.except)
		tapped.CopyFrom(w)
		for _, v := range vecs {
			if len(missing) == 0 && len(added) == 0 {
				return
			}
			w.CopyFrom(tapped)
			w.pl[p].pool = v
			w.StepInto(&f)
			for _, a := range f.Options[:f.N] {
				delete(added, a)
				if !missing[a] {
					continue
				}
				delete(missing, a)
				row := cs.row(s, a)
				row.withheld++
				if row.exWithheld == "" {
					row.exWithheld = fmt.Sprintf("%s turn %d step %d zone %d pool %v target %d\n      own board: %s\n      other board: %s",
						tag, s.turn, s.step, s.objs[Obj(a.Source())].zone, v, a.Target(), coverBoard(s, p), coverBoard(s, 1-p))
				}
			}
		}
	}
	for a := range added {
		if coverSacSource(s, p) {
			break // the sweep does not tap sources that sacrifice, so it cannot tell
		}
		row := cs.row(s, a)
		row.extra++
		if row.exExtra == "" {
			row.exExtra = fmt.Sprintf("%s turn %d step %d pool %v\n      own board: %s\n      other board: %s", tag, s.turn, s.step, s.pl[p].pool, coverBoard(s, p), coverBoard(s, 1-p))
		}
	}
}

// soloOffered: a sacrifice for mana is a play of its own on d.
func soloOffered(k *prep, s *State, d *Decision) bool {
	for _, a := range d.Options[:d.N] {
		if a.Kind() != AkActivate || s.objs[Obj(a.Source())].zone != kop.ZoneBattlefield {
			continue
		}
		cd := &k.t.Cards[s.cardAt(s.objs[Obj(a.Source())].slot)]
		if int(a.Mode()) < len(cd.Abilities) && cd.Abilities[a.Mode()].Kind == kop.AbMana {
			return true
		}
	}
	return false
}

func creatureSpell(k *prep, s *State, a Action) bool {
	return a.Kind() != AkActivate && k.t.Cards[s.objs[Obj(a.Source())].card].Types&kop.TCreature != 0
}

func coverHas(s *State, p uint8, name string) bool {
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		if s.k().t.Cards[s.cardAt(m.first())].Name == name {
			return true
		}
	}
	return false
}

// coverTries bounds the random plays that look for one line that completes.
const coverTries = 24

// coverSacSource reports whether p controls a source that sacrifices for mana.
func coverSacSource(s *State, p uint8) bool {
	for m := s.ctrlM[p]; m.any(); m = m.rest() {
		if pc := s.manaPCGen(s.k(), m.first()); pc.manaSac || pc.manaSacOnly {
			return true
		}
	}
	return false
}

// coverFinish plays option a of s out on w, with random answers, until the
// next priority or the end of the game. It counts a stop of the engine, and an
// option that no try completes (each one reversed). An unpayable plan panics
// in the engine.
func coverFinish(s, w *State, p uint8, a Action, r *coverRNG, row *coverRow, tag string) {
	first := ""
	for try := 0; try < coverTries; try++ {
		w.CopyFrom(s)
		for i := 0; i < int(w.nobj); i++ {
			w.objs[i].of &^= ofAbort1 | ofHeld
		}
		var d Decision
		w.StepInto(&d)
		w.Apply(a)
		trail := ""
		for i := 0; i < 80; i++ {
			w.StepInto(&d)
			if d.Kind == DkNone || d.Kind == DkPriority {
				break
			}
			b := d.Options[r.n(int(d.N))]
			trail += fmt.Sprintf(" %d/%d:%d(%d)m%d", d.Kind, d.N, b.Kind(), b.Source(), b.Mode())
			w.Apply(b)
		}
		if w.g.stalled != 0 {
			row.stalled++
			if row.exSt == "" {
				row.exSt = fmt.Sprintf("%s %d%s\n      own board: %s", tag, w.g.stalled, trail, coverBoard(s, p))
			}
			return
		}
		if w.objs[Obj(a.Source())].of&(ofAbort1|ofHeld) == 0 {
			return
		}
		if first == "" {
			first = trail
		}
	}
	row.reversed++
	if row.exRv == "" {
		row.exRv = fmt.Sprintf("%s%s\n      own board: %s", tag, first, coverBoard(s, p))
	}
}

// coverFirstAsk begins option a on s and from every hand-tapped pool that
// offers it, and compares the first question the player is asked (the value of
// X, the modes, the targets, a replicate count): an answer only a hand-tapped
// line has is FEWER.
func coverFirstAsk(s, w, tapped *State, p uint8, a Action, cs *coverStats, tag string) {
	var e, f Decision
	w.CopyFrom(s)
	w.StepInto(&e)
	w.Apply(a)
	w.StepInto(&e)
	if e.Kind == DkPriority || e.Kind == DkNone || e.Player != p || e.Kind == DkChoose && e.Sub == ChGenPip {
		return // (which colour pays a hybrid pip follows the colours tapped, not the play)
	}
	have := coverOpts(&e)
	row := cs.row(s, a)
	row.begun++
	for _, landsOnly := range []bool{true, false} {
		w.CopyFrom(s)
		vecs := coverVecs(w, s.k(), p, landsOnly, Obj(a.Source()))
		tapped.CopyFrom(w)
		for _, v := range vecs {
			w.CopyFrom(tapped)
			w.pl[p].pool = v
			w.StepInto(&f)
			if !coverOpts(&f)[a] {
				continue
			}
			w.Apply(a)
			w.StepInto(&f)
			if f.Kind != e.Kind || f.Sub != e.Sub || f.Player != p {
				continue
			}
			for _, o := range f.Options[:f.N] {
				if !have[o] {
					row.fewer++
					if row.exFewer == "" {
						row.exFewer = fmt.Sprintf("%s question %d/%d answer source %d (%s) mode %d target %d pool %v\n      own board: %s", tag, e.Kind, e.Sub, o.Source(), s.k().t.Cards[s.objs[Obj(o.Source())].card].Name, o.Mode(), o.Target(), v, coverBoard(s, p))
					}
					return
				}
			}
		}
	}
}

// coverDeck draws a two-colour deck: 24 cards, one of each, and 16 basics.
// One in four holds six cards four times over, where combinations such as an
// Equipment and a token that makes mana meet often.
func coverDeck(r *coverRNG, set cardset.Set, names []string) []cardset.Entry {
	basics := [5]string{"Plains", "Island", "Swamp", "Mountain", "Forest"}
	c1 := r.n(5)
	c2 := (c1 + 1 + r.n(4)) % 5
	allow := uint8(1<<c1 | 1<<c2)
	var e []cardset.Entry
	n, copies := 0, 1
	if r.n(4) == 0 {
		copies = 4
	}
	for tries := 0; n < 24 && tries < 4000; tries++ {
		nm := names[r.n(len(names))]
		i, _ := set.Lookup(nm)
		cd := set.Def(i)
		var col uint8
		for c := 0; c < 5; c++ {
			if cd.Cost.Pips[c] > 0 {
				col |= 1 << c
			}
		}
		if cd.Types&kop.TBasic != 0 || col&^allow != 0 {
			continue
		}
		e = append(e, cardset.Entry{Name: nm, Count: copies})
		n += copies
	}
	return append(e, cardset.Entry{Name: basics[c1], Count: 8}, cardset.Entry{Name: basics[c2], Count: 8})
}

// coverRNG is a small splitmix generator.
type coverRNG uint64

func (r *coverRNG) n(m int) int {
	*r += 0x9e3779b97f4a7c15
	z := uint64(*r)
	z = (z ^ z>>30) * 0xbf58476d1ce4e5b9
	z = (z ^ z>>27) * 0x94d049bb133111eb
	z ^= z >> 31
	return int(z % uint64(m))
}

func coverEnv(k string, def int) int {
	if v, err := strconv.Atoi(os.Getenv(k)); err == nil {
		return v
	}
	return def
}

func coverGame(set cardset.Set, names []string, cfg Config, g int, cs *coverStats) {
	r := coverRNG(0x249000 + g)
	var tbl *kop.Table
	var a, b []CardID
	for err := error(errors.New("no decks yet")); err != nil; { // a refused pair of cards: draw again
		tbl, a, b, err = set.Matchup(coverDeck(&r, set, names), coverDeck(&r, set, names))
	}
	defer ReleaseTable(tbl)
	cfg.NoElide = true
	s, w, tapped := new(State), new(State), new(State)
	s.Init(tbl, a, b, uint64(g), cfg)
	cs.games++
	var d Decision
	defer func() { // an engine panic ends its game, and the test reports it once the sweep is done
		if x := recover(); x != nil {
			cs.panics = append(cs.panics, fmt.Sprintf("game %d: %v", g, x))
		}
	}()
	for n := 0; n < coverMaxSteps; n++ {
		s.StepInto(&d)
		if d.Kind == DkNone {
			return
		}
		if d.Kind == DkPriority {
			cs.dec++
			tag := fmt.Sprintf("game %d step %d", g, n)
			coverCheck(s, w, tapped, &d, cs, &r, tag)
			if a := d.Options[r.n(int(d.N))]; a.Kind() != AkPass && a.Kind() != AkPlayLand && r.n(4) == 0 {
				coverFirstAsk(s, w, tapped, d.Player, a, cs, tag)
			}
		}
		i := r.n(int(d.N))
		if d.Kind == DkPriority { // play lands, so that later casts see many of them
			for j, o := range d.Options[:d.N] {
				if o.Kind() == AkPlayLand && r.n(4) > 0 {
					i = j
					break
				}
			}
		}
		s.Apply(d.Options[i])
	}
}

func coverSweep(set cardset.Set, names []string, cfg Config, games, workers int) *coverStats {
	all := &coverStats{rows: map[string]*coverRow{}}
	var mu sync.Mutex
	var wg sync.WaitGroup
	for wk := 0; wk < workers; wk++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			cs := &coverStats{rows: map[string]*coverRow{}}
			for g := wk; g < games; g += workers {
				coverGame(set, names, cfg, g, cs)
			}
			mu.Lock()
			defer mu.Unlock()
			all.add(cs)
		}()
	}
	wg.Wait()
	return all
}

// coverKnownRows reads the listed exceptions: withheld, extra, stalled or fewer, then the row
// (card|kind|mode, card|* or *|kind|mode), then why it is left.
func coverKnownRows(t *testing.T) map[string]bool {
	f, err := os.Open(coverKnown)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	m := map[string]bool{}
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		if ln := sc.Text(); ln != "" && ln[0] != '#' {
			c := strings.Split(ln, "\t")
			if len(c) != 3 {
				t.Fatalf("%s: want 3 columns: %q", coverKnown, ln)
			}
			m[c[0]+"\t"+c[1]] = true
		}
	}
	return m
}

func TestOfferCover(t *testing.T) {
	games := coverEnv("COVER_GAMES", 1000)
	if testing.Short() {
		games = min(games, 100)
	}
	cfg, play := PlayAllConfig(), os.Getenv("COVER_PLAY") == "1"
	if play {
		cfg = PlayConfig()
	}
	known := coverKnownRows(t)
	for _, pool := range [][2]string{{"fdn", ""}, {"fdnblb", "fdn"}, {"fdnblbmh3", "fdnblb"}} {
		t.Run(pool[0], func(t *testing.T) {
			set, names := coverPool(t, pool[0], pool[1])
			all := coverSweep(set, names, cfg, games, coverEnv("COVER_WORKERS", 4))
			inPool := map[string]bool{}
			for _, n := range names {
				inPool[n] = true
			}
			var rows []*coverRow
			seen, added := map[string]bool{}, 0
			for _, r := range all.rows {
				if r.offered > 0 && inPool[r.name] {
					seen[r.name] = true
				}
				added += r.added
				rows = append(rows, r)
			}
			sort.Slice(rows, func(i, j int) bool { return rows[i].key() < rows[j].key() })
			t.Logf("%d games, %d priority decisions, %d of %d cards offered, %d plays added over PlayConfig", all.games, all.dec, len(seen), len(names), added)
			for _, p := range all.panics {
				t.Error(p)
			}
			for _, r := range rows {
				for _, c := range []struct {
					what string
					n, d int
					ex   string
				}{{"withheld", r.withheld, r.offered + r.withheld, r.exWithheld}, {"extra", r.extra, r.added, r.exExtra},
					{"reversed", r.reversed, r.added, r.exRv}, {"stalled", r.stalled, r.added, r.exSt}, {"fewer", r.fewer, r.begun, r.exFewer}, {"lost", r.lost, r.offered + r.lost, r.exLost}} {
					if c.n == 0 {
						continue
					}
					msg := fmt.Sprintf("%s %s: %d of %d; first: %s", c.what, r.key(), c.n, c.d, c.ex)
					// The solver: an extra play is one that tapping by hand can't show (each was followed to its end above,
					// and kfuzz -surface bot has gorge pay for the like); the known file names the cards it happens to.
					play := play || DebugSolver && c.what == "extra" && known["solver extra\t"+r.name+"|*"]
					rare := games >= 5000 && c.n <= 2 && (c.what == "withheld" || c.what == "fewer") // a line of the payment planner missed once in thousands of games
					if play || rare || known[c.what+"\t"+r.key()] || known[c.what+"\t"+r.name+"|*"] || known[fmt.Sprintf("%s\t*|%d|%d", c.what, r.kind, r.mode)] {
						t.Log(msg)
					} else {
						t.Error(msg)
					}
				}
				if r.added > 0 && testing.Verbose() {
					t.Logf("added %s: %d of %d offers", r.key(), r.added, r.offered)
				}
			}
		})
	}
}
