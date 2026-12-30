package history

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/server/host"
	"github.com/adams-shaun/gorge/server/protocol"
)

const won = `{"state":"finished","winner":0,"turns":7,"bot_policy":"a10-po","seats":[{"deck":"D0","deck_id":"FDN_a_WU","human":true},{"deck":"D1"}]}`

const (
	evs = `{"seq":0,"kind":20,"player":1,"text":"mulligan"}
{"seq":1,"kind":20,"text":"mulligan"}
{"seq":2,"kind":20,"text":"mulligan"}
{"seq":3,"kind":20,"text":"mulligan"}
{"seq":4,"kind":9,"player":1,"amount":1}
{"seq":8,"kind":18,"player":1,"text":"conceded"}
`
	ints = `{"seq":0,"player":1,"choices":[0]}
{"seq":1,"player":0,"choices":[1]}
{"seq":2,"player":0,"choices":[0]}
{"seq":3,"player":0,"choices":[4]}
`
)

func record1(t *testing.T, dir, sidecar string) {
	t.Helper()
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	for ext, text := range map[string]string{"json": sidecar, "events": evs, "intents": ints} {
		if err := os.WriteFile(filepath.Join(dir, "1."+ext), []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

func games(t *testing.T, s *Store) []Row {
	t.Helper()
	g, err := s.Games()
	if err != nil {
		t.Fatal(err)
	}
	return g
}

func TestOnlyAPersonsFinishedGamesAreListed(t *testing.T) {
	dir := t.TempDir()
	s := Open(dir)
	record1(t, filepath.Join(dir, "g1"), won) // a script's: nobody noted it
	record1(t, filepath.Join(dir, "g2"), strings.Replace(won, "finished", "live", 1))
	record1(t, filepath.Join(dir, "g3"), won)
	for _, g := range []string{"g2", "g3"} {
		if err := s.Began(g, "person", Made{Set: "fdn", BotName: "a10", Net: "b445", Engine: "e1"}); err != nil {
			t.Fatal(err)
		}
	}
	gs := games(t, s)
	if len(gs) != 1 {
		t.Fatalf("%d games: %v", len(gs), gs)
	}
	g := gs[0]
	for k, want := range map[string]any{"result": "won", "conceded": false, "onPlay": false, "turns": 7.0, "mulligans": 1.0, "botMulligans": 0.0,
		"deck": "FDN_a_WU", "botDeck": "D1", "bot": "a10-po", "botName": "a10", "net": "b445", "engine": "e1", "set": "fdn", "by": "person", "format": 1.0} {
		if g[k] != want {
			t.Errorf("%s: %v, want %v", k, g[k], want)
		}
	}
	if len(g.text("ended")) != len("2026-12-26T19:00:00.000Z") {
		t.Errorf("ended %q", g["ended"])
	}
	// The other one ends: the list sees it.
	record1(t, filepath.Join(dir, "g2"), strings.Replace(won, `"winner":0`, `"winner":1`, 1))
	if gs = games(t, s); len(gs) != 2 {
		t.Errorf("%d games after another ended", len(gs))
	}
}

// finder is a search that says what it is told to.
type finder struct {
	host.LessonFinder
	l protocol.Lesson
}

func (f *finder) Lesson(string, host.FinishedGame) protocol.Lesson { return f.l }
func (f *finder) Leave(string)                                     {}

func TestLessonsAreKeptWithTheirGame(t *testing.T) {
	dir := t.TempDir()
	s := Open(dir)
	for _, g := range []string{"g1", "g2"} {
		record1(t, filepath.Join(dir, g), won)
	}
	if err := s.Began("g1", "person", Made{Set: "fdn"}); err != nil {
		t.Fatal(err)
	}
	id := games(t, s)[0].text("id")
	f := &finder{l: protocol.Lesson{State: protocol.LessonLooking}}
	k := s.Keep(f)
	kept := func(n int) []Row {
		t.Helper()
		ls, err := s.Lessons()
		if err != nil || len(ls) != n {
			t.Fatalf("%d lessons, want %d (%v)", len(ls), n, err)
		}
		return ls
	}
	k.Lesson("g1/1", host.FinishedGame{})
	kept(0)
	f.l = protocol.Lesson{State: protocol.LessonNone}
	k.Lesson("g1/1/5", host.FinishedGame{})
	k.Lesson("g2/1", host.FinishedGame{}) // a script's game
	if l := kept(1)[0]; l["turn"] != 5 || l["state"] != "none" || l["game"] != id {
		t.Errorf("nothing found: %v", l)
	}
	step := protocol.LessonStep{Say: []string{"Attack"}}
	f.l = protocol.Lesson{State: protocol.LessonFound, More: true, Lesson: &protocol.LessonLines{Turn: 5, OwnWin: 0, BestWin: 0.6, Own: []protocol.LessonStep{step}, Best: []protocol.LessonStep{{}, step}}}
	k.Lesson("g1/1", host.FinishedGame{})
	f.l.Lesson = &protocol.LessonLines{Turn: 5, BestWin: 0.6, Own: f.l.Lesson.Own, Best: []protocol.LessonStep{{}, step, step}}
	k.Lesson("g1/1", host.FinishedGame{}) // too soon to write again
	best := func() int {
		t.Helper()
		b, err := s.Lines(id, 0)
		if err != nil {
			t.Fatal(err)
		}
		var l protocol.LessonLines
		if err := json.Unmarshal(b, &l); err != nil {
			t.Fatal(err)
		}
		return len(l.Best)
	}
	if best() != 2 {
		t.Errorf("%d steps", best())
	}
	k.Leave("g1/1") // left: what was heard last is written
	if best() != 3 {
		t.Errorf("%d steps once left", best())
	}
	l := kept(2)[0]
	if l["turn"] != 0 || l["onTurn"] != 5.0 || l["ownWin"] != 0.0 || l["bestWin"] != 0.6 || l["lines"] != nil || len(l["best"].([]any)) != 2 {
		t.Errorf("found: %v", l)
	}
	f.l = protocol.Lesson{State: protocol.LessonNone}
	k.Lesson("g1/1", host.FinishedGame{}) // a second search
	if l := kept(2)[0]; l["state"] != "found" {
		t.Errorf("a search that found nothing undid it: %v", l)
	}
	if b, err := s.Lines(id, 7); b != nil || err != nil {
		t.Errorf("no such lesson: %s, %v", b, err)
	}
}

func file(gs ...string) string {
	return `{"battlesphere":"history","format":1,"games":[` + strings.Join(gs, ",") + "]}\n"
}

const undone = `{"at":1,"events":9,"head":"00","intents":[]}` + "\n"

func exported(id, lessons string) string {
	rec, _ := json.Marshal(map[string]string{"json": won, "intents": ints, "events": evs, "undone": undone})
	return `{"format":1,"id":"` + id + `","set":"mh3","ended":"2026-12-26T19:00:00.000Z","by":"person","result":"lost","decks":3,"limit":0,"record":` + string(rec) + `,"lessons":[` + lessons + `]}`
}

func TestImport(t *testing.T) {
	dir := t.TempDir()
	s := Open(dir)
	noRecord := `{"id":"b2","ended":"2026-12-25T19:00:00.000Z","result":"won","record":null,"lessons":[]}`
	five := `{"format":1,"game":"a1","turn":5,"state":"found","onTurn":5,"lines":{"turn":5,"own":[],"best":[]}}`
	none := `{"format":1,"game":"a1","turn":0,"state":"none","more":false,"lines":null}`
	in := func(text string, want Import) {
		t.Helper()
		if got, err := s.Import(strings.NewReader(text)); err != nil || got != want {
			t.Fatalf("%+v, %v, want %+v", got, err, want)
		}
	}
	in(file(exported("a1", five), noRecord), Import{Added: 2})
	in(file(exported("a1", five+","+none), exported("c3", "")), Import{Added: 1, Known: 1, Lessons: 1}) // later, with one more search
	gs := games(t, s)
	if len(gs) != 3 || gs[0]["id"] != "b2" || gs[1]["result"] != "lost" || gs[1]["decks"] != 3.0 || gs[1]["record"] != nil {
		t.Errorf("games: %v", gs)
	}
	ls, err := s.Lessons()
	if err != nil || len(ls) != 2 || ls[0]["game"] != "a1" || ls[1]["lines"] != nil {
		t.Errorf("lessons: %v, %v", ls, err)
	}
	if b, err := s.Lines("a1", 5); err != nil || !strings.Contains(string(b), `"best"`) {
		t.Errorf("lines: %s, %v", b, err)
	}
	if b, err := s.Lines("a1", 0); err != nil || b != nil {
		t.Errorf("a search that found nothing has lines: %s, %v", b, err)
	}
	if b, err := os.ReadFile(filepath.Join(dir, "imported/a1/1.events")); err != nil || string(b) != evs {
		t.Errorf("record: %v", err)
	}
	if b, err := os.ReadFile(filepath.Join(dir, "imported/a1/1.undone")); err != nil || string(b) != undone {
		t.Errorf("undone moves: %v", err)
	}
}

func TestAnImportBringsTheBetterLesson(t *testing.T) {
	s := Open(t.TempDir())
	found := func(state string, more bool, best string) string {
		return fmt.Sprintf(`{"turn":0,"state":%q,"more":%v,"lines":{"best":[%s]}}`, state, more, best)
	}
	for i, x := range []struct {
		lesson string
		added  int
		lines  string
	}{
		{`{"turn":0,"state":"none","more":true,"lines":null}`, 0, ""},
		{found("found", true, "1"), 1, `{"best":[1]}`},
		{found("found", false, "1,2"), 1, `{"best":[1,2]}`},
		{found("found", true, "3"), 0, `{"best":[1,2]}`},
		{`{"turn":0,"state":"none","more":false,"lines":null}`, 0, `{"best":[1,2]}`},
	} {
		n, err := s.Import(strings.NewReader(file(exported("a1", x.lesson))))
		if err != nil || n.Lessons != x.added {
			t.Errorf("%d: %+v, %v", i, n, err)
		}
		if b, _ := s.Lines("a1", 0); string(b) != x.lines {
			t.Errorf("%d: lines %s, want %s", i, b, x.lines)
		}
	}
}

func TestASlowImportHoldsNobodyUp(t *testing.T) {
	s := Open(t.TempDir())
	r, w := io.Pipe()
	done := make(chan error)
	go func() { _, err := s.Import(r); done <- err }()
	if _, err := io.WriteString(w, file(exported("a1", ""), exported("b2", ""))[:900]); err != nil { // the first game and a part of the next
		t.Fatal(err)
	}
	listed := make(chan struct{})
	go func() { _, _ = s.Games(); close(listed) }()
	select {
	case <-listed:
	case <-time.After(10 * time.Second):
		t.Fatal("the list waits for the import")
	}
	w.Close()
	if err := <-done; !errors.Is(err, ErrFile) {
		t.Errorf("cut short: %v", err)
	}
}

func TestADamagedGameIsBroughtAgain(t *testing.T) {
	dir := t.TempDir()
	s := Open(dir)
	bad := filepath.Join(dir, imported, "a1")
	if err := errors.Join(os.MkdirAll(bad, 0o755), os.WriteFile(filepath.Join(bad, playedFile), nil, 0o644)); err != nil {
		t.Fatal(err)
	}
	if n, err := s.Import(strings.NewReader(file(exported("a1", ""), exported("b2", "")))); err != nil || n.Added != 2 {
		t.Errorf("%+v, %v", n, err)
	}
	if gs := games(t, s); len(gs) != 2 {
		t.Errorf("%d games", len(gs))
	}
}

func TestALessonThatCouldNotBeWrittenIsTriedAgain(t *testing.T) {
	dir := t.TempDir()
	s := Open(dir)
	record1(t, filepath.Join(dir, "g1"), won)
	if err := s.Began("g1", "person", Made{}); err != nil {
		t.Fatal(err)
	}
	block := filepath.Join(dir, "g1", "lesson-0.json.tmp")
	if err := os.Mkdir(block, 0o755); err != nil {
		t.Fatal(err)
	}
	k := s.Keep(&finder{l: protocol.Lesson{State: protocol.LessonNone}})
	k.Lesson("g1/1", host.FinishedGame{})
	if err := os.Remove(block); err != nil {
		t.Fatal(err)
	}
	k.Lesson("g1/1", host.FinishedGame{})
	if ls, err := s.Lessons(); len(ls) != 1 {
		t.Errorf("%d lessons, %v", len(ls), err)
	}
}

func TestImportRefuses(t *testing.T) {
	for name, text := range map[string]string{
		"nothing": "", "another file": `{"cards":[]}`, "a list": `[1]`, "a game that names a path": file(`{"id":"../g1","result":"won","ended":"x"}`),
		"a newer format": strings.Replace(file(), `"format":1`, `"format":2`, 1), "unnamed": `{"games":[]}`, "no result": file(`{"id":"a","ended":"x"}`),
		"cut short": file(exported("a1", ""))[:400],
	} {
		dir := t.TempDir()
		s := Open(dir)
		if _, err := s.Import(strings.NewReader(text)); !errors.Is(err, ErrFile) {
			t.Errorf("%s: %v", name, err)
		}
		if gs := games(t, s); len(gs) != 0 {
			t.Errorf("%s: %v", name, gs)
		}
	}
}
