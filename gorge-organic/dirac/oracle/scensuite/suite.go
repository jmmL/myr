// Package scensuite runs gorge's oracle scenarios on dirac through the
// scenario bridge (dirac/oracle/scenbridge.go) as a suite: it finds the
// scenario files, lowers each scenario's cards into a kernel table
// (kgen.SynthUnionTable, so the suite needs no pool and reaches every card
// dirac lowers), plays them, classifies each one and holds the result to a
// stored baseline (a ratchet: a new divergence, or a scenario that stops
// agreeing, fails).
//
// The corpora: dirac/oracle/testdata/scenbridge holds the suite's own
// scenarios (the MH3 port), always run; the gorge-compliance corpora
// (scenarios/oracle in audit mode, scenarios/xmageport in fixture mode) run
// when GORGE_COMPLIANCE names a checkout. dirac/oracle/cmd/scenbridge is the
// command line.
package scensuite

import (
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strings"
	"sync"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kgen"
	"github.com/adams-shaun/gorge/dirac/oracle"
)

// Source is one scenario corpus: a root directory walked for .json files,
// named by Label in every case ID, played in Fixture mode or not.
type Source struct {
	Label   string
	Root    string
	Fixture bool
}

// Load reads every scenario of the sources, sorted by ID. keep, when non-nil,
// selects the cases whose file card or any setup card it holds.
func Load(srcs []Source, keep map[string]bool) ([]oracle.BridgeCase, error) {
	var out []oracle.BridgeCase
	for _, src := range srcs {
		var files []string
		err := filepath.WalkDir(src.Root, func(path string, d fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if !d.IsDir() && strings.HasSuffix(path, ".json") {
				files = append(files, path)
			}
			return nil
		})
		if err != nil {
			return nil, err
		}
		sort.Strings(files)
		for _, f := range files {
			cs, err := oracle.LoadBridgeFile(f, src.Fixture)
			if err != nil {
				return nil, err
			}
			rel, err := filepath.Rel(src.Root, f)
			if err != nil {
				return nil, err
			}
			for _, bc := range cs {
				bc.File = src.Label + "/" + filepath.ToSlash(rel)
				if keep == nil || keep[bc.Card] || slices.ContainsFunc(bc.Names(), func(n string) bool { return keep[n] }) {
					out = append(out, bc)
				}
			}
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].ID() < out[j].ID() })
	return out, nil
}

// SetFilter is the card names of the set lists (dirac/cardset/setlists/<SET>.txt)
// sets names, without the basics every list holds.
func SetFilter(dir string, sets []string) (map[string]bool, error) {
	keep := map[string]bool{}
	for _, s := range sets {
		b, err := os.ReadFile(filepath.Join(dir, strings.ToUpper(strings.TrimSpace(s))+".txt"))
		if err != nil {
			return nil, err
		}
		for _, l := range strings.Split(string(b), "\n") {
			if l = strings.TrimSpace(l); l != "" && !strings.HasPrefix(l, "#") && !cardset.IsSynthBasic(l) && l != "Wastes" {
				keep[l] = true
			}
		}
	}
	return keep, nil
}

// Tables lowers one kernel table per distinct card list, shared by the
// scenarios that name the same cards.
type Tables struct {
	cardsDir string
	mu       sync.Mutex
	sets     map[string]*tableEntry
}

type tableEntry struct {
	once sync.Once
	set  cardset.Set
	err  error
}

// NewTables lowers from the corpus in cardsDir.
func NewTables(cardsDir string) *Tables {
	return &Tables{cardsDir: cardsDir, sets: map[string]*tableEntry{}}
}

// Set is the table over names plus the basics, playing unverified cards (a
// refused one stays refused).
func (t *Tables) Set(names []string) (cardset.Set, error) {
	key := slices.Clone(names)
	slices.Sort(key)
	k := strings.Join(key, "\x00")
	t.mu.Lock()
	e, ok := t.sets[k]
	if !ok {
		e = &tableEntry{}
		t.sets[k] = e
	}
	t.mu.Unlock()
	e.once.Do(func() {
		d, err := kgen.SynthUnionTable(key, t.cardsDir, "scenbridge")
		if err != nil {
			e.err = err
			return
		}
		e.set = cardset.AllowUnverified(cardset.NewDataSet(d))
	})
	return e.set, e.err
}

// Run plays every case on workers goroutines.
func Run(c *oracle.Corpus, cases []oracle.BridgeCase, tables *Tables, cfg oracle.BridgeConfig, workers int) []oracle.BridgeResult {
	res := make([]oracle.BridgeResult, len(cases))
	var wg sync.WaitGroup
	next := make(chan int)
	for w := 0; w < max(1, workers); w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := range next {
				res[i] = c.RunBridge(&cases[i], tables.Set, cfg)
			}
		}()
	}
	for i := range cases {
		next <- i
	}
	close(next)
	wg.Wait()
	return res
}

// Outcome is a case's suite outcome: the bridge verdict, refined for an
// agreeing case by gorge's expectation verdict.
//
//	pass          agree, and gorge (so dirac) meets the expectations
//	shared-fail   agree, gorge fails the expectations in the audit run too: dirac shares gorge's failure
//	start-fail    agree, gorge fails only from the start (the scenario leans on setup-trigger semantics)
//	diverges      dirac differs from gorge
//	refuses       dirac does not play a card of the scenario
//	harness       the bridge cannot play it
func Outcome(r *oracle.BridgeResult) string {
	switch r.Verdict {
	case oracle.BridgeAgree:
		switch {
		case len(r.GorgeFails) == 0:
			return "pass"
		case len(r.GorgeOrigFails) > 0:
			return "shared-fail"
		}
		return "start-fail"
	case oracle.BridgeDiverges:
		return "diverges"
	case oracle.BridgeRefuses:
		return "refuses"
	}
	return "harness"
}

// rank orders outcomes for the ratchet: a case may move up, never down to
// diverges, and an agreeing case may not drop to harness or diverges.
func agrees(o string) bool { return o == "pass" || o == "shared-fail" || o == "start-fail" }

// TSV is the report: one row per case.
func TSV(cases []oracle.BridgeCase, res []oracle.BridgeResult) []byte {
	var b strings.Builder
	b.WriteString("case\toutcome\tverdict\tgorge\tgorge_audit\tknown_bug\tdecisions\tdetail\n")
	clean := strings.NewReplacer("\t", " ", "\n", " ")
	for i, r := range res {
		gorge := verdictOf(r.GorgeRan, r.GorgeFails)
		audit := verdictOf(true, r.GorgeOrigFails)
		fmt.Fprintf(&b, "%s\t%s\t%s\t%s\t%s\t%v\t%d\t%s\n", r.Case, Outcome(&r), r.Verdict, clean.Replace(gorge), clean.Replace(audit),
			cases[i].KnownBug != "", r.Decisions, clean.Replace(r.Detail))
	}
	return []byte(b.String())
}

func verdictOf(ran bool, fails []string) string {
	switch {
	case !ran:
		return "-"
	case len(fails) == 0:
		return "pass"
	}
	return "fail: " + strings.Join(fails, " | ")
}

// Summary counts the outcomes, "pass 12, refuses 16".
func Summary(res []oracle.BridgeResult) string {
	counts := map[string]int{}
	for i := range res {
		counts[Outcome(&res[i])]++
	}
	keys := make([]string, 0, len(counts))
	for k := range counts {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	parts := make([]string, len(keys))
	for i, k := range keys {
		parts[i] = fmt.Sprintf("%s %d", k, counts[k])
	}
	return fmt.Sprintf("%d scenarios: %s", len(res), strings.Join(parts, ", "))
}

// Baseline is a stored run: case ID -> outcome.
type Baseline map[string]string

// BaselineTSV is the baseline file of a run: "case<TAB>outcome" rows, sorted.
func BaselineTSV(res []oracle.BridgeResult) []byte {
	var b strings.Builder
	b.WriteString("# scenario bridge baseline: case<TAB>outcome (dirac/oracle/scensuite). Regenerate with DIRAC_UPDATE_SCENBRIDGE=1.\n")
	for i := range res {
		fmt.Fprintf(&b, "%s\t%s\n", res[i].Case, Outcome(&res[i]))
	}
	return []byte(b.String())
}

// ReadBaseline reads a baseline file.
func ReadBaseline(path string) (Baseline, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	out := Baseline{}
	for _, l := range strings.Split(string(b), "\n") {
		if l == "" || strings.HasPrefix(l, "#") {
			continue
		}
		k, v, ok := strings.Cut(l, "\t")
		if !ok {
			return nil, fmt.Errorf("%s: bad row %q", path, l)
		}
		out[k] = v
	}
	return out, nil
}

// Compare holds res to base: regressions fail the suite, rises are reported.
// A regression is a case that diverges and did not before (new cases
// included), or one that agreed and now does not (bar a card newly refused
// by dirac, the sanctioned fall) or that passed and now fails.
func Compare(base Baseline, res []oracle.BridgeResult) (regressions, rises []string) {
	for i := range res {
		r := &res[i]
		now := Outcome(r)
		was, known := base[r.Case]
		switch {
		case now == was:
		case now == "diverges":
			regressions = append(regressions, fmt.Sprintf("%s: %s -> diverges: %s", r.Case, orNew(was, known), r.Detail))
		case !known:
			rises = append(rises, fmt.Sprintf("%s: new, %s", r.Case, now))
		case agrees(was) && now == "refuses":
			rises = append(rises, fmt.Sprintf("%s: %s -> refuses (a card newly refused): %s", r.Case, was, r.Detail))
		case agrees(was) && !agrees(now):
			regressions = append(regressions, fmt.Sprintf("%s: %s -> %s: %s", r.Case, was, now, r.Detail))
		case was == "pass" && now != "pass":
			regressions = append(regressions, fmt.Sprintf("%s: pass -> %s: %s", r.Case, now, strings.Join(r.GorgeFails, " | ")))
		default:
			rises = append(rises, fmt.Sprintf("%s: %s -> %s", r.Case, was, now))
		}
	}
	return regressions, rises
}

func orNew(was string, known bool) string {
	if !known {
		return "new"
	}
	return was
}

// Compliance is a gorge-compliance checkout's two corpora: scenarios/oracle
// (the hand Oracle-text audit, audit mode) and scenarios/xmageport (the XMage
// ports, fixture mode).
func Compliance(root string) []Source {
	return []Source{
		{Label: "oracle", Root: filepath.Join(root, "scenarios", "oracle")},
		{Label: "xmageport", Root: filepath.Join(root, "scenarios", "xmageport"), Fixture: true},
	}
}
