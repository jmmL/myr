// Command boardfuzz looks for rules and payment faults on small random boards: few
// lands, awkward mana sources, low life, permanents that change costs or grant mana,
// and in hand the cards that ask for them. Both engines play some decisions from each
// board; the bots' menu, every play's payment and the position it leads to are compared
// (dirac/oracle/boardfuzz.go). It finds in minutes what whole games rarely reach.
//
//	go run ./dirac/oracle/cmd/boardfuzz -cards MH3.tsv,FDN.tsv -for 1m -seed 1 -out found.jsonl
//	go run ./dirac/oracle/cmd/boardfuzz -cards MH3.tsv -decks mh3.tsv.gz -for 10m -out found.jsonl
//	go run ./dirac/oracle/cmd/boardfuzz -cards MH3.tsv -replay found.jsonl [-v] [-shrink small.jsonl]
//
// Give one set's list at a time, as drafts do: boards that mix sets show faults no draft
// deck reaches. -decks deals from real deck lists instead: it finds less and says how
// much of it matters. A find is a difference, not yet a fault: judge the small board by
// the rules before passing it on.
//
// -cards takes lists of card names, one a line, or the first column of a .tsv with a
// "card" heading (organic/boosters). Exit status: 1 when a board shows a fault, 2 on a
// usage error, else 0.
package main

import (
	"bufio"
	"compress/gzip"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"runtime/debug"
	"runtime/pprof"
	"slices"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/oracle"
	"github.com/adams-shaun/gorge/dirac/oracle/scensuite"
)

// found is one line of -out.
type found struct {
	Sig     string              `json:"sig"`
	Index   int                 `json:"index"`
	Board   *oracle.FuzzBoard   `json:"board"`
	Outcome oracle.BoardOutcome `json:"outcome"`
}

var (
	cardLists = flag.String("cards", "", "card lists, comma-separated")
	seed      = flag.Uint64("seed", 1, "run seed")
	first     = flag.Int("first", 0, "first board")
	boards    = flag.Int("boards", 0, "boards to play (0: until -for; with -for too, whichever ends first)")
	runFor    = flag.Duration("for", time.Minute, "stop after this long")
	workers   = flag.Int("workers", 4, "boards at once")
	decisions = flag.Int("decisions", 0, "decisions a board (0: 8)")
	limit     = flag.Duration("board-timeout", 60*time.Second, "a board without a result after this long, twice, hangs")
	out       = flag.String("out", "", "append each fault here, a JSON line each")
	replay    = flag.String("replay", "", "play the boards of this file again instead of dealing")
	shrink    = flag.String("shrink", "", "with -replay: cut one board of each kind down and write it here")
	verbose   = flag.Bool("v", false, "with -replay: print the menus at every decision")
	perSig    = flag.Int("each", 1, "with -shrink: boards of each kind")
	cpuProf   = flag.String("cpuprofile", "", "write a CPU profile here")
	deckFile  = flag.String("decks", "", "deal every board from two of the real decks of this file (.tsv.gz, a cards column of \"2 Name|1 Name\")")
	aim       = flag.String("with", "", "put one or two of these cards on every board; separate names with a semicolon")
	aimAll    = flag.Bool("together", false, "put every card of -with on every board")
	lists     = flag.Bool("lists", false, "print how the cards were sorted, and stop")
)

func main() { os.Exit(run()) }

func fail(err error) int { fmt.Fprintln(os.Stderr, "boardfuzz:", err); return 2 }

func run() int {
	flag.Parse()
	debug.SetGCPercent(400) // a board's copies die young
	if os.Getenv("GOMEMLIMIT") == "" {
		debug.SetMemoryLimit(6 << 30) // a run of an hour reached 14 GB without it, and a machine that swaps reports hangs
	}
	var names []string
	for _, f := range strings.Split(*cardLists, ",") {
		if f == "" {
			return fail(fmt.Errorf("give -cards"))
		}
		raw, err := os.ReadFile(f)
		if err != nil {
			return fail(err)
		}
		tsv := strings.HasPrefix(string(raw), "card\t")
		for i, l := range strings.Split(strings.TrimSpace(string(raw)), "\n") {
			if n, _, _ := strings.Cut(l, "\t"); strings.TrimSpace(n) != "" && !(tsv && i == 0) {
				names = append(names, strings.TrimSpace(n))
			}
		}
	}
	dir, err := cardset.CorpusDir()
	if err != nil {
		return fail(err)
	}
	c, err := oracle.OpenCorpus(dir, "")
	if err != nil {
		return fail(err)
	}
	bc, err := oracle.SortBoardCards(c.Reg, names)
	if err != nil {
		return fail(err)
	}
	if *aim != "" && *deckFile != "" {
		return fail(fmt.Errorf("-with has no place on boards dealt from -decks"))
	}
	if *aim != "" {
		for _, n := range strings.Split(*aim, ";") {
			card, ok := c.Reg.Lookup(strings.TrimSpace(n))
			if !ok {
				return fail(fmt.Errorf("-with: no card named %q", n))
			}
			bc.Aim = append(bc.Aim, card.Faces[0].Name)
		}
	}
	if err := bc.SortAim(); err != nil {
		return fail(err)
	}
	bc.AimAll = *aimAll
	if *lists {
		b, _ := json.MarshalIndent(bc, "", " ")
		fmt.Println(string(b))
		return 0
	}
	fmt.Printf("%d cards: %d lands, %d mana sources, %d that change costs or grant permissions, %d that react, %d with a cost of their own, %d token makers\n",
		len(bc.All), len(bc.Lands), len(bc.Sources), len(bc.Changes), len(bc.Reacts), len(bc.Costly), len(bc.Makers))
	var decks [][]string
	if *deckFile != "" {
		if decks, err = readDecks(*deckFile, bc.All); err != nil {
			return fail(err)
		}
		fmt.Printf("%d decks\n", len(decks))
	}
	tables := scensuite.NewTables(dir)
	all := append(append(slices.Clone(bc.All), bc.Aim...), "Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes")
	set, err := tables.Set(all)
	if err != nil {
		return fail(err)
	}
	br := &oracle.BoardRun{Corpus: c, Table: func([]string) (cardset.Set, error) { return set, nil }, MaxDecisions: *decisions}
	if *verbose && *replay != "" {
		br.Trace = os.Stdout
	}
	play := func(b *oracle.FuzzBoard) oracle.BoardOutcome {
		return oracle.WithinTimeoutRetry(*limit, true, func() oracle.BoardOutcome { return br.Play(b) },
			oracle.BoardOutcome{Verdict: "fault", Sig: "hangs"})
	}
	if *replay != "" {
		return replayAll(play)
	}
	var w *os.File
	if *out != "" {
		if w, err = os.OpenFile(*out, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644); err != nil {
			return fail(err)
		}
		defer w.Close()
	}
	var (
		mu       sync.Mutex
		wg       sync.WaitGroup
		next     atomic.Int64
		verdicts = map[string]int{}
		whys     = map[string]int{}
		sigs     = map[string]int{}
		example  = map[string]string{}
		steps    int
		accepted int
	)
	if *cpuProf != "" {
		f, err := os.Create(*cpuProf)
		if err != nil {
			return fail(err)
		}
		defer f.Close()
		if err := pprof.StartCPUProfile(f); err != nil {
			return fail(err)
		}
		defer pprof.StopCPUProfile()
	}
	timed := *boards == 0
	flag.Visit(func(f *flag.Flag) { timed = timed || f.Name == "for" })
	start := time.Now()
	for range *workers {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for {
				i := int(next.Add(1)) - 1
				if *boards > 0 && i >= *boards || timed && time.Since(start) > *runFor {
					return
				}
				var b *oracle.FuzzBoard
				if decks != nil {
					b = bc.DealDeck(*seed, *first+i, decks)
				} else {
					b = bc.Deal(*seed, *first+i)
				}
				b.Decisions = *decisions // a saved board is played again as it was
				o := play(b)
				mu.Lock()
				verdicts[o.Verdict]++
				steps += o.Decisions
				accepted += o.Accepted
				if o.Why != "" {
					why, _, _ := strings.Cut(o.Why, "\n")
					whys[o.Verdict+": "+why]++
				}
				if o.Sig != "" {
					sigs[o.Sig]++
					if _, ok := example[o.Sig]; !ok {
						example[o.Sig] = detail(&o)
					}
					if w != nil {
						line, _ := json.Marshal(found{o.Sig, *first + i, b, o})
						w.Write(append(line, '\n'))
					}
				}
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	el := time.Since(start)
	n := 0
	for _, v := range verdicts {
		n += v
	}
	fmt.Printf("%d boards, %d decisions in %s (%.0f boards a minute): %s; %d legal payments differ\n", n, steps, el.Round(time.Second), float64(n)/el.Minutes(), counts(verdicts), accepted)
	br.Stats.Print(os.Stdout)
	br.Steps.Print(os.Stdout)
	for _, k := range top(whys, 15) {
		fmt.Printf("not compared: %d %s\n", whys[k], cut(k))
	}
	starts := map[string]int{} // saved, but mostly a start that one engine sets up differently
	for k, n := range sigs {
		if s, ok := strings.CutPrefix(k, "the starts differ: "); ok {
			starts[s] = n
			delete(sigs, k)
		}
	}
	for _, k := range top(starts, 200) {
		fmt.Printf("the starts differ: %d %s\n", starts[k], k)
	}
	fmt.Printf("%d kinds of fault\n", len(sigs))
	for _, k := range top(sigs, 200) {
		fmt.Printf("%5d %s\n        %s\n", sigs[k], k, cut(example[k]))
	}
	if len(sigs) > 0 {
		return 1
	}
	return 0
}

func detail(o *oracle.BoardOutcome) string {
	if o.Div == nil {
		return o.Why
	}
	return strings.TrimSpace(o.Div.Detail + " " + strings.Join(o.Div.Diff[:min(3, len(o.Div.Diff))], "; "))
}

func cut(s string) string {
	s = strings.ReplaceAll(s, "\n", " / ")
	if len(s) > 400 {
		s = s[:400] + "..."
	}
	return s
}

func counts(m map[string]int) string {
	var out []string
	for _, k := range top(m, 99) {
		out = append(out, fmt.Sprintf("%d %s", m[k], k))
	}
	return strings.Join(out, ", ")
}

func top(m map[string]int, n int) []string {
	var ks []string
	for k := range m {
		ks = append(ks, k)
	}
	sort.Slice(ks, func(i, j int) bool { return m[ks[i]] > m[ks[j]] || m[ks[i]] == m[ks[j]] && ks[i] < ks[j] })
	return ks[:min(n, len(ks))]
}

// readDecks reads the decks whose cards are all in known, basics apart.
func readDecks(file string, known []string) ([][]string, error) {
	f, err := os.Open(file)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	z, err := gzip.NewReader(f)
	if err != nil {
		return nil, err
	}
	front := map[string]string{}
	for _, n := range append(slices.Clone(known), "Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes") {
		front[n] = n
	}
	col, left := -1, 0
	var decks [][]string
	sc := bufio.NewScanner(z)
	sc.Buffer(nil, 1<<20)
next:
	for sc.Scan() {
		fields := strings.Split(sc.Text(), "\t")
		if col < 0 {
			if col = slices.Index(fields, "cards"); col < 0 {
				return nil, fmt.Errorf("%s: no cards column", file)
			}
			continue
		}
		var d []string
		for _, e := range strings.Split(fields[col], "|") {
			var n int
			num, name, _ := strings.Cut(e, " ")
			if _, err := fmt.Sscan(num, &n); err != nil {
				return nil, fmt.Errorf("%s: deck entry %q", file, e)
			}
			name, _, _ = strings.Cut(name, " // ")
			if front[name] == "" {
				left++
				continue next
			}
			for range n {
				d = append(d, name)
			}
		}
		decks = append(decks, d)
	}
	if err := sc.Err(); err != nil {
		return nil, err
	}
	if len(decks) == 0 {
		return nil, fmt.Errorf("%s: no deck of these cards alone", file)
	}
	if left > 0 {
		fmt.Printf("%d decks left out: they have a card that isn't in the list\n", left)
	}
	return decks, nil
}

// replayAll plays saved boards again, and with -shrink cuts one of each kind down.
func replayAll(play func(*oracle.FuzzBoard) oracle.BoardOutcome) int {
	f, err := os.Open(*replay)
	if err != nil {
		return fail(err)
	}
	defer f.Close()
	var all []found
	sc := bufio.NewScanner(f)
	sc.Buffer(nil, 1<<26)
	for sc.Scan() {
		var x found
		if err := json.Unmarshal(sc.Bytes(), &x); err != nil {
			return fail(err)
		}
		all = append(all, x)
	}
	if err := sc.Err(); err != nil {
		return fail(err)
	}
	if *shrink != "" {
		n := map[string]int{}
		all = slices.DeleteFunc(all, func(x found) bool { n[x.Sig]++; return n[x.Sig] > *perSig })
	}
	still := make([]bool, len(all))
	var wg sync.WaitGroup
	jobs := make(chan int)
	for range *workers {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := range jobs {
				x := &all[i]
				o := play(x.Board)
				if still[i] = o.Sig != ""; !still[i] {
					x.Outcome = o
					continue
				}
				x.Sig, x.Outcome = o.Sig, o
				if *shrink != "" && o.Sig != "hangs" {
					x.Board, x.Outcome = oracle.ShrinkBoard(x.Board, o, play)
				}
			}
		}()
	}
	for i := range all {
		jobs <- i
	}
	close(jobs)
	wg.Wait()
	bad := 0
	var small []byte
	for i := range all {
		x := &all[i]
		if !still[i] {
			if o := &x.Outcome; o.Verdict != "agree" {
				fmt.Printf("%s  %s (board %d): %s\n", o.Verdict, x.Sig, x.Index, o.Why)
				continue
			}
			fmt.Printf("fixed  %s (board %d)\n", x.Sig, x.Index)
			continue
		}
		bad++
		fmt.Printf("FAULT  %s (board %d)\n        %s\n", x.Sig, x.Index, cut(detail(&x.Outcome)))
		if x.Outcome.Where != "" {
			fmt.Printf("        at: %s\n", cut(x.Outcome.Where))
		}
		if *shrink != "" {
			fmt.Printf("%s        played: %s\n", x.Board, strings.Join(x.Outcome.Actions, " "))
		}
		line, _ := json.Marshal(x)
		small = append(append(small, line...), '\n')
	}
	fmt.Printf("%d of %d boards still show a fault\n", bad, len(all))
	if *shrink != "" {
		if err := os.WriteFile(*shrink, small, 0o644); err != nil {
			return fail(err)
		}
	}
	return min(bad, 1)
}
