package aline

import (
	"encoding/json"
	"fmt"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/organic"
)

// TestTeachBench looks for lessons in the games TEACH_GAMES (names in TEACH_DIR, apart by spaces), all of one card set, with
// DefaultTeachWork changed by TEACH_WORK (JSON), and scores each lesson found on deals of its own (TEACH_TRUE).
func TestTeachBench(t *testing.T) {
	games := strings.Fields(os.Getenv("TEACH_GAMES"))
	if len(games) == 0 {
		t.Skip("TEACH_GAMES not set")
	}
	W := envInt("TEACH_W", 4)
	for _, name := range games {
		t.Setenv("TEACH_REC", os.Getenv("TEACH_DIR")+"/"+name)
		rig := newTeachRig(t, W*16)
		g := rig.start(t)
		cs, err := TeachChoices(g, rig.ins, rig.seat)
		if err != nil {
			t.Fatal(err)
		}
		tc, err := organic.NewTeacher(rig.a, g.Table(), organic.TeachConfig{Workers: W, Rows: 16, CPUCT: 0.6, Even: 0.25})
		if err != nil {
			t.Fatal(err)
		}
		t0 := time.Now()
		var ls []*Lesson
		var scan int64
		n := 0
		each := func(l *Lesson) {
			n++
			scan = tc.Asks.Load()
			if os.Getenv("TEACH_WORDS") != "" {
				fmt.Printf("  i%d turn %d %.2f v %.2f drop %.2f asks %d\n    own  %s\n    best %s\n", l.At, l.Pos.Turn, l.BestWin, l.OwnWin, l.Drop, scan, words(g, l.Own), words(g, l.Best))
			}
		}
		w := DefaultTeachWork
		if q := os.Getenv("TEACH_WORK"); q != "" {
			if err := json.Unmarshal([]byte(q), &w); err != nil {
				t.Fatal(err)
			}
		}
		w.Each = each
		w.Pause = func() bool {
			fmt.Printf("PAUSE %s asks %d, %.1f s\n", name, tc.Asks.Load(), time.Since(t0).Seconds())
			return true
		}
		ls = FindLessons(tc, cs, w, nil)
		if tc.Err() != nil {
			t.Fatal(tc.Err())
		}
		dt := time.Since(t0)
		all := tc.Asks.Load()
		fmt.Printf("GAME %s choices %d of %d, asks %d scan %d, %.1f s, lessons %d", name, n, len(cs), all, scan, dt.Seconds(), len(ls))
		if len(ls) > 0 {
			l := ls[0]
			s := tc.Compare(&l.Pos, [][]organic.TeachMove{l.Own, l.Best}, envInt("TEACH_TRUE", 1600), 0x7472757468)
			d, se := s[1].Gain(s[0])
			fmt.Printf(", turn %d i%d says %.3f v %.3f, TRUE gain %.3f +-%.3f", l.Pos.Turn, l.At, l.BestWin, l.OwnWin, d, 1.96*se)
		}
		fmt.Println()
	}
}
