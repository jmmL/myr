package history

import (
	"bufio"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"

	"github.com/adams-shaun/gorge/engine/events"
	"github.com/adams-shaun/gorge/server/protocol"
)

// facts are what the page counts, read from a game's record. play/webapp/js/history.js reads the same from the same
// files, and its test asks both about the same records.
type facts struct {
	Result       string `json:"result"` // won, lost or draw
	Conceded     bool   `json:"conceded"`
	OnPlay       bool   `json:"onPlay"`
	Turns        int32  `json:"turns"`
	Mulligans    int    `json:"mulligans"`
	BotMulligans int    `json:"botMulligans"`
	Deck         string `json:"deck"`
	BotDeck      string `json:"botDeck"`
	Bot          string `json:"bot"`
}

type recordSeat struct {
	Deck   string `json:"deck"`
	DeckID string `json:"deck_id"`
	Human  bool   `json:"human"`
}

func (s recordSeat) deck() string {
	if s.DeckID != "" {
		return s.DeckID
	}
	return s.Deck
}

// readFacts reads match 1 of a folder; nil is a game that isn't finished.
func readFacts(dir string) (*facts, error) {
	var m struct {
		State     string       `json:"state"`
		Winner    *int         `json:"winner"`
		Turns     int32        `json:"turns"`
		BotPolicy string       `json:"bot_policy"`
		Seats     []recordSeat `json:"seats"`
	}
	err := readJSON(filepath.Join(dir, "1.json"), &m)
	if errors.Is(err, fs.ErrNotExist) || err == nil && m.State != protocol.MatchFinished {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if len(m.Seats) != 2 {
		return nil, errors.New("not a game of two")
	}
	me := 0
	if !m.Seats[0].Human && m.Seats[1].Human {
		me = 1
	}
	f := &facts{Result: "draw", Turns: m.Turns, Deck: m.Seats[me].deck(), BotDeck: m.Seats[1-me].deck(), Bot: m.BotPolicy}
	if m.Winner != nil {
		f.Result = "lost"
		if *m.Winner == me {
			f.Result = "won"
		}
	}

	asked := map[int]bool{} // the mulligan questions
	begun, gaveUp := false, false
	err = lines(filepath.Join(dir, "1.events"), func(b []byte) error {
		var e struct {
			Seq    int         `json:"seq"`
			Kind   events.Kind `json:"kind"`
			Player int         `json:"player"`
			Text   string      `json:"text"`
		}
		if err := json.Unmarshal(b, &e); err != nil {
			return err
		}
		switch {
		case e.Text == "mulligan":
			asked[e.Seq] = true
		case e.Kind == events.TurnChange && !begun:
			begun, f.OnPlay = true, e.Player == me
		case e.Kind == events.PlayerLost && e.Text == "conceded" && !gaveUp:
			gaveUp, f.Conceded = true, e.Player == me
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	// Up to the hand a player keeps (choice 0): which cards then go to the bottom is asked under the same name.
	var kept [2]bool
	var again [2]int
	err = lines(filepath.Join(dir, "1.intents"), func(b []byte) error {
		var i struct {
			Seq     int   `json:"seq"`
			Player  int   `json:"player"`
			Choices []int `json:"choices"`
		}
		if err := json.Unmarshal(b, &i); err != nil {
			return err
		}
		if !asked[i.Seq] || i.Player < 0 || i.Player > 1 || kept[i.Player] {
			return nil
		}
		if len(i.Choices) == 0 || i.Choices[0] == 0 {
			kept[i.Player] = true
		} else {
			again[i.Player]++
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	for p, n := range again {
		switch {
		case !kept[p]: // given up before a hand was kept
		case p == me:
			f.Mulligans = n
		default:
			f.BotMulligans = n
		}
	}
	return f, nil
}

// lines calls fn with each line of a file.
func lines(name string, fn func([]byte) error) error {
	f, err := os.Open(name)
	if err != nil {
		return err
	}
	defer f.Close()
	r := bufio.NewReader(f)
	for {
		b, err := r.ReadBytes('\n')
		if len(b) > 1 {
			if err := fn(b); err != nil {
				return err
			}
		}
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
	}
}
