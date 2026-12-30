package host

import (
	"testing"

	"github.com/adams-shaun/gorge/bots"
	"github.com/adams-shaun/gorge/engine/seat"
)

const switchesTestPolicy = "test-switches"

func init() {
	bots.Register(bots.Entry{Info: bots.Info{Name: switchesTestPolicy, Label: "switches (test)", Description: "test-only: asks for both engine switches",
		Tier: bots.Experimental, AllOptions: true, KeepHand: true, Formats: []string{"constructed"}, MaxSeats: 2, Caretaker: "bot"},
		New: func(bots.Options) (seat.Seat, error) { return nil, nil }})
}

// A bot's seat whose policy asks for them gets the engine's switches; a person's seat never does, and a game saved
// before the switches (ResumePlain) is made without them.
func TestBotSwitches(t *testing.T) {
	for _, c := range []struct {
		name string
		cfg  TableConfig
		want uint8
	}{
		{"bot in seat 1", TableConfig{Seats: 2, Humans: []int{0}, BotPolicy: switchesTestPolicy}, 2},
		{"bot in seat 0", TableConfig{Seats: 2, Humans: []int{1}, BotPolicy: switchesTestPolicy}, 1},
		{"two bots", TableConfig{Seats: 2, BotPolicy: switchesTestPolicy}, 3},
		{"two people", TableConfig{Seats: 2, Humans: []int{0, 1}, BotPolicy: switchesTestPolicy}, 0},
		{"another bot", TableConfig{Seats: 2, Humans: []int{0}, BotPolicy: "bot"}, 0},
		{"one seat's own policy", TableConfig{Seats: 2, BotPolicy: "bot", SeatBotPolicies: []string{"", switchesTestPolicy}}, 2},
	} {
		offer, keep := botSwitches(c.cfg)
		if offer != c.want || keep != c.want {
			t.Errorf("%s: offer all %d, keep hand %d, want %d", c.name, offer, keep, c.want)
		}
	}
}

// The switches reach the match's config, and a saved game from before them is made without.
func TestBotSwitchesInTheMatchConfig(t *testing.T) {
	r, err := New(testOptions(t))
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	cfg := TableConfig{ID: "s", Seats: 2, Decks: []string{"a", "b"}, Humans: []int{0}, BotPolicy: switchesTestPolicy, Seed: 7}
	config := func() (uint8, uint8) {
		gc, _, _, err := r.matchConfig(cfg, 1, nil)
		if err != nil {
			t.Fatal(err)
		}
		return gc.OfferAll, gc.KeepHand
	}
	if offer, keep := config(); offer != 2 || keep != 2 {
		t.Errorf("a new game: offer all %d, keep hand %d, want 2 and 2", offer, keep)
	}
	defer func() { ResumePlain = nil }()
	ResumePlain = func(seed uint64) bool { return seed == cfg.Seed }
	if offer, keep := config(); offer != 0 || keep != 0 {
		t.Errorf("a game saved before the switches: offer all %d, keep hand %d, want none", offer, keep)
	}
}
