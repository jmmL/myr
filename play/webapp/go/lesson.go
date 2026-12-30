//go:build js && wasm

// The after-game teacher in the browser, and its speed test: the search for a turning point in two fixed lost games.
package main

import (
	"encoding/json"
	"fmt"
	"os"
	"runtime"
	"syscall/js"
	"time"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/state"
	"github.com/adams-shaun/gorge/organic/tutor"
	"github.com/adams-shaun/gorge/server/host"
	"github.com/adams-shaun/gorge/server/protocol"
)

// lostGame is a recorded game (lesson-SET.json, or lesson-none-SET.json, where nothing is to be found): how it was made, and its answers.
type lostGame struct {
	Seed         uint64
	Decks        []string    // the seats' names
	Lists        []deck.File // and what they played
	Mulligans    int
	KeepBest     uint8 `json:"keep_best"`
	HandSmoother uint8 `json:"hand_smoother"`
	OpenDivide   uint8 `json:"open_divide"`
	HandTap      uint8 `json:"hand_tap"`
	AutoTrample  bool  `json:"auto_trample"`
	SoleTrample  bool  `json:"sole_trample"`
	Seat         int
	Intents      []decision.Intent
}

func offerLessonTest(t *tutor.Tutor, bot, set string) {
	// a[0] is the game: a packed one by its name ("" or "none"), or one of the caller's (JSON)
	js.Global().Set("gorgeLessonTest", js.FuncOf(func(_ js.Value, a []js.Value) any {
		rec := []byte(a[0].String())
		go func() {
			defer js.Global().Call("gorgeBenchLine", js.Null())
			if f := map[string]string{"": "lesson", "none": "lesson-none"}[string(rec)]; f != "" {
				rec, _ = os.ReadFile("/model/" + f + ".json")
			}
			if err := lessonTest(t, bot, set, rec); err != nil {
				benchLine("lesson test failed: %v", err)
			}
		}()
		return nil
	}))
}

// held is the program's memory: what is in use, and what it has taken from the browser, which it never gives back.
func held() string {
	var m runtime.MemStats
	runtime.ReadMemStats(&m)
	return fmt.Sprintf("%d MB in use, %d MB taken", m.HeapAlloc>>20, m.Sys>>20)
}

func lessonTest(t *tutor.Tutor, bot, set string, rec []byte) error {
	var r lostGame
	if err := json.Unmarshal(rec, &r); err != nil {
		return err
	}
	reg, err := cards.SharedCorpus("/cards")
	if err != nil {
		return err
	}
	e, err := adapter.New([]string{set}, reg, dirac.SurfacePlay)
	if err != nil {
		return err
	}
	var decks [][]*cards.Card
	for _, l := range r.Lists {
		d, err := l.Resolve(reg)
		if err != nil {
			return err
		}
		decks = append(decks, d)
	}
	g := host.FinishedGame{Engine: e, Config: game.Config{Seed: r.Seed, Names: r.Decks, Decks: decks, Mulligans: r.Mulligans, KeepBest: r.KeepBest, HandSmoother: r.HandSmoother,
		OpenDivide: r.OpenDivide, HandTap: r.HandTap, AutoTrample: r.AutoTrample, OldTrample: !r.SoleTrample}, Intents: r.Intents, Seat: state.PlayerID(r.Seat), Policy: bot}
	benchLine("lesson test: %s, %d answers; %s", bot, len(r.Intents), held())
	r0 := time.Now()
	st := t.Ready(g)
	benchLine("RESULT expected: %d to %d s (worked out in %.1f s); %s", st.Least, st.Most, time.Since(r0).Seconds(), held())
	began, said := time.Now(), time.Now()
	key := "test" + began.String() // a second test searches again
	found := time.Duration(0)
	var worst time.Duration
	for {
		asked := time.Now()
		st := t.Lesson(key, g)
		l := st.Lesson
		if st.State != protocol.LessonLooking && found == 0 {
			found = time.Since(began)
			benchLine("RESULT lesson %s%s in %.1f s; longest wait for an answer %.2f s; %s", st.State, map[bool]string{true: " so far"}[st.State == protocol.LessonNone && st.More], found.Seconds(), worst.Seconds(), held())
			if l != nil {
				benchLine("RESULT turn %d: %.2f for %.2f", l.Turn, l.BestWin, l.OwnWin)
			}
		}
		if st.State == protocol.LessonNone && st.More { // paused: the rest is timed on its own
			t.Harder(key)
			began, found, worst = time.Now(), 0, 0
			continue
		}
		if st.State != protocol.LessonLooking && !st.More {
			if l != nil {
				end := l.Best[len(l.Best)-1].View
				benchLine("RESULT played out in another %.1f s: %d and %d positions, over %v, won %v", (time.Since(began) - found).Seconds(), len(l.Own), len(l.Best),
					end.Over, end.Winner != nil && int(*end.Winner) == r.Seat)
			}
			benchLine("RESULT %s", held())
			return nil
		}
		if time.Since(said) > 5*time.Second {
			said = time.Now()
			benchLine("%.0f s: %.0f%%, at most %d s left; %s", time.Since(began).Seconds(), st.Done*100, st.Most, held())
		}
		time.Sleep(250 * time.Millisecond)
		worst = max(worst, time.Since(asked)-250*time.Millisecond)
	}
}
