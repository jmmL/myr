// Command codeshow prints named Go definitions instead of whole stretches of a file (token saving).
//
//	tools/code_show ~/gorge/dirac offerTurnUp turnUpListed   whole definitions, with file and line numbers
//	tools/code_show ~/gorge/dirac State.offerPlay            only that receiver's method
//	tools/code_show --refs ~/gorge/dirac offerTurnUp         lines that use the name
//
// Go's own parser finds the definitions. Anything left out is said: text over -max-chars, names not found, matches in
// test files (searched only with -tests) and files that don't parse. Exit code 1 if a name is missing or a file is broken.
package main

import (
	"bytes"
	"flag"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

type item struct{ file, label, text string }

func main() {
	refs := flag.Bool("refs", false, "list the lines that use the names")
	tests := flag.Bool("tests", false, "include _test.go files")
	maxChars := flag.Int("max-chars", 8000, "limit on printed code; 0 for none")
	if len(os.Args) > 1 && os.Args[1] == "--" { // from the wrapper: keeps `go run` from taking PATH as source
		os.Args = append(os.Args[:1], os.Args[2:]...)
	}
	flag.Parse()
	if flag.NArg() < 2 {
		fmt.Println("usage: code_show [--refs] [--tests] [--max-chars N] PATH NAME...")
		os.Exit(2)
	}
	root, names := flag.Arg(0), flag.Args()[1:]
	if real, err := filepath.EvalSymlinks(root); err == nil {
		root = real
	}
	for _, n := range names {
		if strings.HasPrefix(n, "-") {
			fmt.Println("put options before PATH:", n)
			os.Exit(2)
		}
	}
	info, err := os.Stat(root)
	if err != nil {
		fmt.Println(err)
		os.Exit(2)
	}
	base := root
	if !info.IsDir() {
		base = filepath.Dir(root)
	}
	word := map[string]*regexp.Regexp{}
	for _, n := range names {
		word[n] = regexp.MustCompile(`\b` + regexp.QuoteMeta(n[strings.LastIndex(n, ".")+1:]) + `\b`)
	}
	found, inTests := map[string]int{}, map[string]int{}
	var items []item
	bad := false
	walkErr := filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			if path != root && strings.HasPrefix(d.Name(), ".") {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(path, ".go") {
			return nil
		}
		src, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		var hits []string
		for _, n := range names {
			if word[n].Match(src) {
				hits = append(hits, n)
			}
		}
		if len(hits) == 0 {
			return nil
		}
		rel, _ := filepath.Rel(base, path)
		var got []item
		var by [][]string
		if *refs {
			for i, line := range strings.Split(string(src), "\n") {
				var m []string
				for _, n := range hits {
					if word[n].MatchString(line) {
						m = append(m, n)
					}
				}
				if m != nil {
					at := fmt.Sprintf("%s:%d", rel, i+1)
					t := []rune(strings.TrimSpace(line))
					if len(t) > 200 {
						t = append(t[:200], []rune(" …(line cut)")...)
					}
					got, by = append(got, item{rel, at, at + ": " + string(t)}), append(by, m)
				}
			}
		} else {
			got, by, err = definitions(rel, src, hits)
			if err != nil {
				fmt.Printf("NOT PARSED: %v\n", err)
				bad = true
				return nil
			}
		}
		count := found
		if strings.HasSuffix(path, "_test.go") && !*tests && info.IsDir() {
			count = inTests
		} else {
			items = append(items, got...)
		}
		for _, m := range by {
			for _, n := range m {
				count[n]++
			}
		}
		return nil
	})
	if walkErr != nil {
		fmt.Println(walkErr)
		os.Exit(2)
	}
	used := 0
	var left []item
	for _, it := range items {
		if *maxChars > 0 && used+len(it.text) > *maxChars {
			left = append(left, it)
			continue
		}
		fmt.Println(it.text)
		used += len(it.text) + 1
	}
	if len(left) > 0 {
		fmt.Printf("NOT SHOWN, over --max-chars %d (%d of %d):\n", *maxChars, len(left), len(items))
		if *refs {
			n := map[string]int{}
			for _, it := range left {
				n[it.file]++
			}
			for _, it := range left {
				if n[it.file] > 0 {
					fmt.Printf("  %s: %d lines\n", it.file, n[it.file])
					n[it.file] = 0
				}
			}
		} else {
			for _, it := range left {
				fmt.Println("  " + it.label)
			}
		}
	}
	for _, n := range names {
		if inTests[n] > 0 {
			fmt.Printf("ALSO IN TEST FILES, not shown: %s, %d (add --tests)\n", n, inTests[n])
		}
		if found[n] == 0 {
			fmt.Println("NOT FOUND:", n)
			bad = true
		}
	}
	if bad {
		os.Exit(1)
	}
}

// definitions returns the top-level definitions in src that match a name, and which names each one matches.
func definitions(rel string, src []byte, names []string) (items []item, by [][]string, err error) {
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, rel, src, parser.ParseComments|parser.SkipObjectResolution)
	if err != nil {
		return nil, nil, err
	}
	lines := bytes.Split(src, []byte("\n"))
	line := func(p token.Pos) int { return fset.PositionFor(p, false).Line }
	cut := func(from, to int) string { return string(bytes.Join(lines[from-1:to], []byte("\n"))) }
	add := func(recv string, defined []string, doc *ast.CommentGroup, from, to token.Pos, note string) {
		var m []string
		for _, n := range names {
			for _, d := range defined {
				if n == d || recv != "" && n == recv+"."+d {
					m = append(m, n)
					break
				}
			}
		}
		if m == nil {
			return
		}
		a, b := line(from), line(to)
		if doc != nil {
			a = line(doc.Pos())
		}
		if recv != "" {
			recv += "."
		}
		label := fmt.Sprintf("%s:%d-%d %s%s", rel, a, b, recv, strings.Join(defined, ", "))
		items = append(items, item{rel, label, "== " + label + note + "\n" + cut(a, b)})
		by = append(by, m)
	}
	for _, decl := range f.Decls {
		switch d := decl.(type) {
		case *ast.FuncDecl:
			add(receiver(d), []string{d.Name.Name}, d.Doc, d.Pos(), d.End(), "")
		case *ast.GenDecl:
			var value *ast.ValueSpec // the last const with its own value: later ones repeat it
			for _, s := range d.Specs {
				var defined []string
				var doc *ast.CommentGroup
				note := ""
				switch s := s.(type) {
				case *ast.TypeSpec:
					defined, doc = []string{s.Name.Name}, s.Doc
				case *ast.ValueSpec:
					for _, id := range s.Names {
						defined = append(defined, id.Name)
					}
					doc = s.Doc
					if d.Tok == token.CONST {
						if len(s.Values) > 0 {
							value = s
						} else if value != nil {
							note = fmt.Sprintf(" (repeats line %d: %s)", line(value.Pos()), cut(line(value.Pos()), line(value.End())))
						}
					}
				default:
					continue
				}
				from := s.Pos()
				if !d.Lparen.IsValid() {
					from, doc = d.Pos(), d.Doc
				} else {
					note = fmt.Sprintf(" in the %s block at lines %d-%d", d.Tok, line(d.Pos()), line(d.End())) + note
				}
				add("", defined, doc, from, s.End(), note)
			}
		}
	}
	return items, by, nil
}

func receiver(d *ast.FuncDecl) string {
	if d.Recv == nil || len(d.Recv.List) == 0 {
		return ""
	}
	t := d.Recv.List[0].Type
	for {
		switch x := t.(type) {
		case *ast.StarExpr:
			t = x.X
		case *ast.ParenExpr:
			t = x.X
		case *ast.IndexExpr:
			t = x.X
		case *ast.IndexListExpr:
			t = x.X
		case *ast.Ident:
			return x.Name
		default:
			return ""
		}
	}
}
