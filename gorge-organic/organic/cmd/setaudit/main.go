// setaudit (exp 217) reports, for one card pool, each card's support status and what the network's card export
// (organic.BuildCardTables) keeps or loses about it, against a reference pool (FDN, the pool every a-line net trained
// on). It reads tables only; it plays no games.
//
//	setaudit -pool std-blb -ref fdn -out DIR
//
// -pool is a deck pool (ByName: fdn, blb, fdnblb) or a synthetic evidence pool (SynthByName: std-blb, std-mh3, ...).
// Writes DIR/<pool>.cards.tsv (one row per pool entry) and DIR/<pool>.audit.json (counts), and prints the summary.
package main

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"flag"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"

	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/organic"
)

func open(name string) (cardset.Set, error) {
	if s, err := cardset.ByName(name); err == nil {
		return s, nil
	}
	return cardset.SynthByName(name)
}

// vocab is the embedding ids a pool's export uses, per table.
type vocab map[string]map[int32]bool

func (v vocab) add(k string, id int32) {
	if id == 0 {
		return
	}
	if v[k] == nil {
		v[k] = map[int32]bool{}
	}
	v[k][id] = true
}

// idsOf lists card c's exported embedding ids by table name.
func idsOf(ct *organic.CardTables, c int, f func(k string, id int32)) {
	ab := []string{"ab_kind", "trig", "static", "repl", "tgt_kind", "ctrl", "tgt_kind", "whose"}
	for a := 0; a < organic.MaxAb; a++ {
		ai := ct.AbI[(c*organic.MaxAb+a)*organic.AbNI : (c*organic.MaxAb+a+1)*organic.AbNI]
		for j, k := range ab {
			f(k, ai[j])
		}
		for s := 0; s < organic.MaxIns; s++ {
			ii := ct.InsI[((c*organic.MaxAb+a)*organic.MaxIns+s)*organic.InsNI : ((c*organic.MaxAb+a)*organic.MaxIns+s+1)*organic.InsNI]
			for j, k := range []string{"op", "ref", "vkind", "ctrl"} {
				f(k, ii[j])
			}
		}
	}
}

func rowHash(ct *organic.CardTables, c int) [32]byte {
	h := sha256.New()
	put := func(fs []float32) {
		for _, x := range fs {
			binary.Write(h, binary.LittleEndian, math.Float32bits(x))
		}
	}
	puti := func(is []int32) { binary.Write(h, binary.LittleEndian, is) }
	A, I := organic.MaxAb, organic.MaxIns
	put(ct.CardF[c*organic.CardNF : (c+1)*organic.CardNF])
	puti(ct.AbI[c*A*organic.AbNI : (c+1)*A*organic.AbNI])
	put(ct.AbF[c*A*organic.AbNF : (c+1)*A*organic.AbNF])
	puti(ct.InsI[c*A*I*organic.InsNI : (c+1)*A*I*organic.InsNI])
	put(ct.InsF[c*A*I*organic.InsNF : (c+1)*A*I*organic.InsNF])
	var out [32]byte
	copy(out[:], h.Sum(nil))
	return out
}

// lostFields names a filter's non-zero fields other than the two the export keeps (Types, Ctrl): conditions the
// network cannot see (subtypes, colours, predicates, zones, Or alternatives, ...).
func lostFields(t *kop.Table, f kop.FilterID, out map[string]bool) {
	for seen := 0; f != 0 && int(f) < len(t.Filters) && seen < 16; seen++ {
		fl := t.Filters[f]
		v := reflect.ValueOf(fl)
		for i := 0; i < v.NumField(); i++ {
			n := v.Type().Field(i).Name
			if n == "Types" || n == "Ctrl" {
				continue
			}
			if !v.Field(i).IsZero() {
				out[n] = true
			}
		}
		f = fl.Or
	}
}

type row struct {
	idx                     int
	name, kind, status, why string
	nAb, maxSteps, abCut    int
	stepsCut                int
	clamped, lost, newIDs   []string
	dup                     int
}

func keys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func main() {
	poolName := flag.String("pool", "", "pool to audit (deck pool or synthetic evidence pool)")
	refName := flag.String("ref", "fdn", "reference pool for 'never trained' embedding ids")
	outDir := flag.String("out", ".", "output directory")
	names := flag.String("names", "", "card list file: audit these cards from the synthetic pools (-pool names the output)")
	flag.Parse()
	if *poolName == "" {
		fmt.Fprintln(os.Stderr, "setaudit: -pool is required")
		os.Exit(2)
	}
	die := func(err error) {
		fmt.Fprintln(os.Stderr, "setaudit:", err)
		os.Exit(1)
	}
	ref, err := open(*refName)
	if err != nil {
		die(err)
	}
	rt, err := ref.Pool()
	if err != nil {
		die(err)
	}
	rct := organic.BuildCardTables(rt)
	seen := vocab{}
	for c := 0; c < rct.N; c++ {
		idsOf(rct, c, seen.add)
	}
	// -names: a card list (e.g. dirac/cardset/setlists/MH3.txt) read from whichever synthetic pools hold its cards
	// (the tail-NN pools), for a set with no evidence pool of its own in this build.
	type source struct {
		set cardset.Set
		t   *kop.Table
		ct  *organic.CardTables
	}
	var srcs []source
	want := map[string]bool{}
	if *names != "" {
		b, err := os.ReadFile(*names)
		if err != nil {
			die(err)
		}
		for _, ln := range strings.Split(string(b), "\n") {
			if ln = strings.TrimSpace(ln); ln != "" && !strings.HasPrefix(ln, "#") {
				want[ln] = true
			}
		}
		all, err := cardset.SynthNames()
		if err != nil {
			die(err)
		}
		for _, n := range all {
			if !strings.HasPrefix(n, "tail-") && !strings.HasPrefix(n, "std-") {
				continue
			}
			s, err := cardset.SynthByName(n)
			if err != nil {
				die(err)
			}
			t, err := s.Pool()
			if err != nil {
				die(err)
			}
			srcs = append(srcs, source{s, t, organic.BuildCardTables(t)})
		}
	} else {
		s, err := open(*poolName)
		if err != nil {
			die(err)
		}
		t, err := s.Pool()
		if err != nil {
			die(err)
		}
		srcs = append(srcs, source{s, t, organic.BuildCardTables(t)})
	}
	var rows []row
	groups := map[[32]byte][]int{}
	done := map[string]bool{}
	vmax := map[string]int{"ab_kind": organic.VocabAbKind, "trig": organic.VocabTrig, "static": organic.VocabStatic,
		"repl": organic.VocabRepl, "tgt_kind": organic.VocabTgtKind, "ctrl": organic.VocabCtrl, "whose": organic.VocabWhose,
		"op": organic.VocabOp, "ref": organic.VocabRef, "vkind": organic.VocabVKind}
	for _, sc := range srcs {
		set, t, ct := sc.set, sc.t, sc.ct
		for c := 0; c < ct.N; c++ {
			if len(want) > 0 && (!want[ct.Names[c]] || done[ct.Names[c]]) {
				continue
			}
			done[ct.Names[c]] = true
			rows = append(rows, row{})
			r := &rows[len(rows)-1]
			r.idx, r.name, r.dup = c, ct.Names[c], -1
			r.kind, r.status = "token", "-" // a pool's CardIDs put tokens before later cards once a pool grows (fdnblb)
			if i, ok := set.Lookup(r.name); ok {
				st := set.Status(i)
				r.kind, r.status, r.why = "card", st.String(), set.Reason(i)
			}
			cd := &t.Cards[c]
			r.nAb = len(cd.Abilities)
			if r.nAb > organic.MaxAb {
				r.abCut = r.nAb - organic.MaxAb
			}
			clamped, lost, fresh := map[string]bool{}, map[string]bool{}, map[string]bool{}
			chk := func(k string, raw int) {
				if raw+1 >= vmax[k] {
					clamped[fmt.Sprintf("%s:%d", k, raw)] = true
				}
			}
			for a := range cd.Abilities {
				ab := &cd.Abilities[a]
				if len(ab.Prog) > r.maxSteps {
					r.maxSteps = len(ab.Prog)
				}
				if a < organic.MaxAb && len(ab.Prog) > organic.MaxIns {
					r.stepsCut += len(ab.Prog) - organic.MaxIns
				}
				chk("ab_kind", int(ab.Kind))
				switch ab.Kind {
				case kop.AbTriggered:
					chk("trig", int(ab.Trig.Event))
					chk("whose", int(ab.Trig.Whose))
					lostFields(t, ab.Trig.Filter, lost)
				case kop.AbStatic:
					chk("static", int(ab.Static.Kind))
					lostFields(t, ab.Static.Filter, lost)
				case kop.AbReplacement:
					chk("repl", int(ab.Repl.Kind))
				}
				for j := 0; j < int(ab.NTargets) && j < len(ab.Targets); j++ {
					chk("tgt_kind", int(ab.Targets[j].Kind))
					if j == 0 {
						lostFields(t, ab.Targets[0].Filter, lost)
					} else if ab.Targets[j].Filter != 0 {
						lost[fmt.Sprintf("target%d", j+1)] = true // only the first target's filter is exported
					}
				}
				if ab.NTargets > 2 {
					lost["targets>2"] = true
				}
				for _, in := range ab.Prog {
					chk("op", int(in.Op))
					chk("ref", int(in.Obj))
					chk("vkind", int(in.A.K))
					lostFields(t, in.F, lost)
				}
			}
			idsOf(ct, c, func(k string, id int32) {
				if id != 0 && !seen[k][id] {
					fresh[fmt.Sprintf("%s:%d", k, id-1)] = true
				}
			})
			r.clamped, r.lost, r.newIDs = keys(clamped), keys(lost), keys(fresh)
			if r.kind == "card" {
				h := rowHash(ct, c)
				groups[h] = append(groups[h], len(rows)-1)
			}
		}
	}
	if len(want) > 0 { // names no pool holds: missing from the corpus or the tables
		for n := range want {
			if !done[n] {
				rows = append(rows, row{idx: -1, name: n, kind: "card", status: "missing", dup: -1})
			}
		}
	}
	nGroups := 0
	for _, g := range groups {
		if len(g) < 2 {
			continue
		}
		for _, c := range g {
			rows[c].dup = nGroups
		}
		nGroups++
	}
	if err := os.MkdirAll(*outDir, 0o755); err != nil {
		die(err)
	}
	var b strings.Builder
	b.WriteString("idx\tkind\tname\tstatus\treason\tabilities\tmax_steps\tabilities_cut\tsteps_cut\tclamped\tlost_filter_fields\tnew_ids\tdup_group\n")
	count := map[string]int{}
	lostBy, newBy := map[string]int{}, map[string]int{}
	cards := 0
	for _, r := range rows {
		fmt.Fprintf(&b, "%d\t%s\t%s\t%s\t%s\t%d\t%d\t%d\t%d\t%s\t%s\t%s\t%d\n", r.idx, r.kind, r.name, r.status,
			strings.ReplaceAll(r.why, "\t", " "), r.nAb, r.maxSteps, r.abCut, r.stepsCut, strings.Join(r.clamped, ","),
			strings.Join(r.lost, ","), strings.Join(r.newIDs, ","), r.dup)
		if r.kind != "card" {
			continue
		}
		cards++
		count["status:"+r.status]++
		if r.abCut > 0 {
			count["abilities_cut"]++
		}
		if r.stepsCut > 0 {
			count["steps_cut"]++
		}
		if len(r.clamped) > 0 {
			count["clamped"]++
		}
		if len(r.lost) > 0 {
			count["lost_filter_any"]++
		}
		if len(r.newIDs) > 0 {
			count["new_ids_any"]++
		}
		if r.dup >= 0 {
			count["shares_feature_row"]++
		}
		for _, k := range r.lost {
			lostBy[k]++
		}
		for _, k := range r.newIDs {
			newBy[strings.SplitN(k, ":", 2)[0]]++
		}
	}
	base := filepath.Join(*outDir, *poolName)
	if err := os.WriteFile(base+".cards.tsv", []byte(b.String()), 0o644); err != nil {
		die(err)
	}
	sum := map[string]any{"pool": *poolName, "ref": *refName, "entries": len(rows), "cards": cards, "counts": count,
		"dup_groups": nGroups, "lost_filter_fields": lostBy, "new_ids_by_table": newBy,
		"limits": map[string]int{"max_abilities": organic.MaxAb, "max_steps": organic.MaxIns, "keyword_bits": 32}}
	js, _ := json.MarshalIndent(sum, "", " ")
	if err := os.WriteFile(base+".audit.json", js, 0o644); err != nil {
		die(err)
	}
	fmt.Println(string(js))
}
