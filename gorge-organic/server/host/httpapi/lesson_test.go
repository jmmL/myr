package httpapi

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/server/host"
	"github.com/adams-shaun/gorge/server/protocol"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

// stubLessons finds lessons in games against "bot" and answers with the game it was asked about.
type stubLessons struct {
	got    func(string, host.FinishedGame)
	left   func(string)
	harder func(string)
	// lines, if set, is the lesson it has found, still being played out
	lines *protocol.LessonLines
}

func (stubLessons) Policies() []string { return []string{"bot"} }

func (s stubLessons) Lesson(key string, g host.FinishedGame) protocol.Lesson {
	if s.got != nil {
		s.got(key, g)
	}
	if s.lines != nil {
		return protocol.Lesson{State: protocol.LessonFound, Lesson: s.lines, More: true}
	}
	return protocol.Lesson{State: protocol.LessonLooking, Done: 0.5}
}

func (stubLessons) Ready(host.FinishedGame) protocol.Lesson {
	return protocol.Lesson{State: protocol.LessonReady, Least: 20, Most: 90}
}

func (stubLessons) Chances(string, host.FinishedGame) protocol.Lesson {
	return protocol.Lesson{State: protocol.LessonReady, Chances: []protocol.TurnChance{{Turn: 9, Win: .25}}}
}

func (s stubLessons) Harder(key string) { s.harder(key) }

func (s stubLessons) Leave(key string) { s.left(key) }

// lessonServer is a game of seat 0 (token "s0") against policy, on a server with stubLessons.
func lessonServer(t *testing.T, policy string, humans []int, stub stubLessons) (string, *host.Registry) {
	t.Helper()
	r, err := host.New(host.Options{LoadDeck: loader(t), Sleep: func(time.Duration, <-chan struct{}) {}})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { r.Close() })
	if err := r.AddTable(host.TableConfig{ID: "t1", Name: "lesson", Seats: 2, Decks: []string{"a", "b"}, Seed: 5,
		Spectator: view.Omniscient, Humans: humans, BotPolicy: policy}); err != nil {
		t.Fatal(err)
	}
	if err := r.Start("t1"); err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(NewHandler(r, Options{Lessons: stub, Seat: func(req *http.Request) (SeatClaim, bool) {
		return SeatClaim{Table: "t1", Seat: 0}, req.Header.Get("X-Seat-Session") == "s0"
	}}))
	t.Cleanup(srv.Close)
	return srv.URL, r
}

func askLesson(t *testing.T, method, url, session string) (int, string) {
	t.Helper()
	url, query, _ := strings.Cut(url, "?")
	req, _ := http.NewRequest(method, url+"/api/tables/t1/matches/1/lesson?"+query, nil)
	req.Header.Set("X-Seat-Session", session)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, strings.TrimSpace(string(b))
}

// concede answers for seat 0 until it may concede, and does; it returns once the match is over.
func concede(t *testing.T, r *host.Registry) {
	t.Helper()
	deadline := time.Now().Add(testutil.WaitBudget)
	for time.Now().Before(deadline) {
		if ms, err := r.Matches("t1"); err == nil && len(ms) > 0 && ms[0].State == protocol.MatchFinished {
			return
		}
		d, err := r.Pending("t1", 1, 0)
		if err != nil {
			time.Sleep(time.Millisecond)
			continue
		}
		in := decision.Intent{Seq: d.Seq, Player: d.Player}
		for _, o := range d.Options {
			if o.Kind == "concede" {
				in.Choices = []int{o.Index}
			}
		}
		for i := 0; len(in.Choices) == 0 && i < d.Min; i++ {
			in.Choices = append(in.Choices, d.Options[i].Index)
		}
		if err := r.SubmitIntent("t1", 1, 0, in); err != nil {
			t.Fatal(err)
		}
	}
	t.Fatal("the match did not end")
}

// A lesson is for the seat that lost, once the game is over: before that it would show hidden cards.
func TestLessonIsForALostGame(t *testing.T) {
	var key, left string
	var game host.FinishedGame
	url, r := lessonServer(t, "bot", []int{0}, stubLessons{got: func(k string, g host.FinishedGame) { key, game = k, g }, left: func(k string) { left = k }})
	parkedSeq(t, r, 0)
	if code, body := askLesson(t, "GET", url, "s0"); code != http.StatusConflict || key != "" {
		t.Fatalf("while the game goes on: %d %s (searched %q), want 409 and no search", code, body, key)
	}
	concede(t, r)
	if code, body := askLesson(t, "GET", url, ""); code != http.StatusUnauthorized || key != "" {
		t.Fatalf("without a token: %d %s, want 401", code, body)
	}
	if code, body := askLesson(t, "GET", url+"?ready=1", "s0"); code != http.StatusOK || body != `{"state":"ready","least":20,"most":90}` || key != "" {
		t.Fatalf("how long it takes: %d %s (searched %q), want the time and no search", code, body, key)
	}
	code, body := askLesson(t, "GET", url, "s0")
	if code != http.StatusOK || body != `{"state":"looking","done":0.5}` {
		t.Fatalf("after the loss: %d %s", code, body)
	}
	if key != "t1/1" || game.Seat != 0 || game.Policy != "bot" || game.Engine == nil || len(game.Intents) == 0 {
		t.Fatalf("the finder got %q, seat %d, policy %q, %d intents", key, game.Seat, game.Policy, len(game.Intents))
	}
	if code, _ := askLesson(t, "DELETE", url, ""); code != http.StatusUnauthorized || left != "" {
		t.Fatalf("leaving without a token: %d, want 401", code)
	}
	if code, _ := askLesson(t, "DELETE", url, "s0"); code != http.StatusNoContent || left != "t1/1" {
		t.Fatalf("leaving: %d, left %q", code, left)
	}
}

// Only a question that says so lets a paused search go on.
func TestLessonLooksHarderWhenAsked(t *testing.T) {
	told := 0
	url, r := lessonServer(t, "bot", []int{0}, stubLessons{harder: func(string) { told++ }})
	concede(t, r)
	for i, q := range []string{"", "?harder=1"} {
		if code, body := askLesson(t, "GET", url+q, "s0"); code != http.StatusOK || told != i {
			t.Fatalf("%q: %d %s, told %d times", q, code, body, told)
		}
	}
}

// A turn of its own is a search of its own.
func TestLessonInOneTurn(t *testing.T) {
	var key, left string
	turn := 0
	url, r := lessonServer(t, "bot", []int{0}, stubLessons{got: func(k string, g host.FinishedGame) { key, turn = k, g.Turn }, left: func(k string) { left = k }})
	concede(t, r)
	if code, body := askLesson(t, "GET", url+"?turn=7", "s0"); code != http.StatusOK || key != "t1/1/7" || turn != 7 {
		t.Fatalf("%d %s: searched %q, turn %d", code, body, key, turn)
	}
	if code, _ := askLesson(t, "DELETE", url+"?turn=7", "s0"); code != http.StatusNoContent || left != key {
		t.Fatalf("leaving: %d, left %q", code, left)
	}
	for _, q := range []string{"x", "0", "-1"} {
		if code, _ := askLesson(t, "GET", url+"?turn="+q, "s0"); code != http.StatusBadRequest {
			t.Errorf("turn %s: %d", q, code)
		}
	}
}

// The turns' win chances begin no search.
func TestLessonChances(t *testing.T) {
	url, r := lessonServer(t, "bot", []int{0}, stubLessons{got: func(string, host.FinishedGame) { t.Error("a search began") }})
	concede(t, r)
	if code, body := askLesson(t, "GET", url+"?chances=1", "s0"); code != http.StatusOK || !strings.Contains(body, `"chances":[{"turn":9,"win":0.25}]`) {
		t.Fatalf("%d %s", code, body)
	}
}

func TestLessonOnlyAgainstBotsItKnows(t *testing.T) {
	url, r := lessonServer(t, "lethal-pressure", []int{0}, stubLessons{got: func(string, host.FinishedGame) { t.Error("searched a game against another bot") }})
	concede(t, r)
	if code, body := askLesson(t, "GET", url, "s0"); code != http.StatusConflict {
		t.Fatalf("%d %s, want 409", code, body)
	}
}

// A better line still being played out is sent in parts: each answer has the steps after those the page has.
func TestLessonGoesOnWhereThePageIs(t *testing.T) {
	step := func(say string) protocol.LessonStep { return protocol.LessonStep{Say: []string{say}} }
	lines := &protocol.LessonLines{Turn: 4, Own: []protocol.LessonStep{step("own")}, Best: []protocol.LessonStep{step("one"), step("two"), step("three")}}
	url, r := lessonServer(t, "bot", []int{0}, stubLessons{lines: lines})
	concede(t, r)
	for _, c := range []struct {
		query     string
		own, best int
	}{{"", 1, 3}, {"?have=2", 0, 1}, {"?have=3", 0, 0}, {"?have=9", 0, 0}} {
		code, body := askLesson(t, "GET", url+c.query, "s0")
		var got protocol.Lesson
		if err := json.Unmarshal([]byte(body), &got); err != nil || code != http.StatusOK || !got.More || len(got.Lesson.Own) != c.own || len(got.Lesson.Best) != c.best ||
			got.Lesson.Own == nil || got.Lesson.Best == nil {
			t.Fatalf("%q: %d %s (%v), want %d and %d steps", c.query, code, body, err, c.own, c.best)
		}
	}
	if len(lines.Own) != 1 || len(lines.Best) != 3 {
		t.Fatal("an answer changed the finder's lesson")
	}
}
