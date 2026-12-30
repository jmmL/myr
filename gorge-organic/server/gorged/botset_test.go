package gorged

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/adams-shaun/gorge/bots"
	"github.com/adams-shaun/gorge/bots/heuristic"
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/adapter"
	"github.com/adams-shaun/gorge/engine/deck"
	"github.com/adams-shaun/gorge/engine/seat"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/server/host"
	"github.com/adams-shaun/gorge/server/host/httpapi"
	"github.com/adams-shaun/gorge/server/protocol"
	"github.com/adams-shaun/gorge/testkit/testutil"
)

var botSetSpies = map[string]string{"botset-spy-fdn": "fdn", "botset-spy-mh3": "fdnblbmh3", "botset-spy-blb": "fdnblb", "botset-spy-any": ""}

var botSetOnce sync.Once

// botSetServer serves createGame over four Foundations and four MH3 decks, and returns a POST that gives the seats' deck ids.
func botSetServer(t *testing.T) func(body map[string]any) (int, string, []string) {
	t.Helper()
	botSetOnce.Do(func() {
		for name, set := range botSetSpies {
			bots.Register(bots.Entry{
				Info: bots.Info{Name: name, Label: name, Description: "test-only bot of one card set", Tier: bots.Experimental,
					Formats: []string{"constructed"}, MaxSeats: 2, CardSet: set},
				New: func(o bots.Options) (seat.Seat, error) { return heuristic.NewBot(o.Seed), nil }})
		}
	})
	reg := testutil.CorpusRegistry(t)
	cardsOf := testutil.RepoDeck(t, reg, "ur-delver")
	c := config{imports: newDeckImports(reg), diracSets: "fdn,fdnblbmh3", deckSets: map[string]string{}}
	var pool []string
	for _, n := range []string{"1", "2", "3", "4"} {
		c.deckSets["fdn-"+n], c.deckSets["mh3-"+n] = "fdn", "fdnblbmh3"
		pool = append(pool, "fdn-"+n, "mh3-"+n)
	}
	r, err := host.New(host.Options{Sleep: func(time.Duration, <-chan struct{}) {}, LoadDeck: func(id string) (host.Deck, error) {
		if c.deckSets[id] == "" {
			return host.Deck{}, host.ErrNotFound
		}
		return host.Deck{Name: id, Cards: cardsOf}, nil
	}})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { r.Close() })
	gate := &seatGate{tokenToClaim: map[string]httpapi.SeatClaim{}, claimTokens: map[httpapi.SeatClaim]string{}}
	srv := httptest.NewServer(httpapi.NewHandler(r, httpapi.Options{CreateGame: c.createGame(r, gate, nil, pool, view.Public), Seat: gate.resolve}))
	t.Cleanup(srv.Close)
	return func(body map[string]any) (int, string, []string) {
		t.Helper()
		code, raw := podPost(t, srv.URL, podBody(t, body))
		if code != http.StatusOK {
			return code, string(raw), nil
		}
		var resp httpapi.CreateGameResponse
		if err := json.Unmarshal(raw, &resp); err != nil {
			t.Fatal(err)
		}
		for deadline := time.Now().Add(testutil.WaitBudget); ; time.Sleep(time.Millisecond) {
			ms, err := r.Matches(host.TableID(resp.Table))
			if err != nil {
				t.Fatal(err)
			}
			if len(ms) == 1 && len(ms[0].Seats) == 2 {
				return code, "", []string{ms[0].Seats[0].DeckID, ms[0].Seats[1].DeckID}
			}
			if time.Now().After(deadline) {
				t.Fatalf("table %s has no match", resp.Table)
			}
		}
	}
}

// TestNewGameKeepsTheSet posts what the page's New game sends after a game, the bot and no decks, for many seeds: both decks
// come from the bot's set every time. Before, they were drawn from both sets.
func TestNewGameKeepsTheSet(t *testing.T) {
	post := botSetServer(t)
	for bot, want := range map[string]string{"botset-spy-mh3": "mh3-", "botset-spy-fdn": "fdn-"} {
		for seed := 1; seed <= 15; seed++ {
			code, msg, decks := post(map[string]any{"format": "constructed", "bot_policy": bot, "mulligans": 6, "seed": seed})
			if code != http.StatusOK || !strings.HasPrefix(decks[0], want) || !strings.HasPrefix(decks[1], want) || decks[0] == decks[1] {
				t.Fatalf("%s seed %d: %d %s decks %v, want two of %s", bot, seed, code, msg, decks, want)
			}
		}
	}
}

// TestBothDecksFromOneSet: the seat left to the server follows the named deck, a table with no set of its own (any bot, or two
// people) still draws two decks of one set, and a mixed pair or a bot of another set is refused by name.
func TestBothDecksFromOneSet(t *testing.T) {
	post := botSetServer(t)
	for _, c := range []struct {
		name    string
		body    map[string]any
		want    string // both decks' prefix; "" any one set
		refused string
	}{
		{"human FDN deck, any bot", map[string]any{"bot_policy": "botset-spy-any", "human_deck": "fdn-1"}, "fdn-", ""},
		{"bot MH3 deck, any bot", map[string]any{"bot_policy": "botset-spy-any", "bot_deck": "mh3-1"}, "mh3-", ""},
		{"human MH3 deck, MH3 bot", map[string]any{"bot_policy": "botset-spy-mh3", "human_deck": "mh3-2"}, "mh3-", ""},
		{"new game after MH3, any bot", map[string]any{"bot_policy": "botset-spy-any", "same_set_as": "mh3-3"}, "mh3-", ""},
		{"new game after FDN, any bot", map[string]any{"bot_policy": "botset-spy-any", "same_set_as": "fdn-3"}, "fdn-", ""},
		{"new game after FDN, now an MH3 bot", map[string]any{"bot_policy": "botset-spy-mh3", "same_set_as": "fdn-3"}, "mh3-", ""},
		{"new game after a deck no longer here", map[string]any{"bot_policy": "botset-spy-any", "same_set_as": "gone"}, "", ""},
		{"no decks, any bot", map[string]any{"bot_policy": "botset-spy-any"}, "", ""},
		{"two people, MH3 decks, FDN bot by name", map[string]any{"bot_policy": "botset-spy-fdn", "humans": 2, "human_deck": "mh3-1", "bot_deck": "mh3-2"}, "mh3-", ""},
		{"two people, no decks", map[string]any{"bot_policy": "botset-spy-fdn", "humans": 2}, "", ""},
		{"FDN against MH3", map[string]any{"bot_policy": "botset-spy-mh3", "human_deck": "fdn-1", "bot_deck": "mh3-1"}, "", "different card sets"},
		{"FDN against MH3, any bot", map[string]any{"bot_policy": "botset-spy-any", "human_deck": "fdn-1", "bot_deck": "mh3-1"}, "", "different card sets"},
		{"FDN decks, MH3 bot", map[string]any{"bot_policy": "botset-spy-mh3", "human_deck": "fdn-1", "bot_deck": "fdn-2"}, "", "plays only decks of card set fdnblbmh3"},
		{"a bot whose set has no decks", map[string]any{"bot_policy": "botset-spy-blb"}, "", "this server has none"},
	} {
		for seed := 1; seed <= 10; seed++ {
			c.body["format"], c.body["seed"] = "constructed", seed
			code, msg, decks := post(c.body)
			if c.refused != "" {
				if code == http.StatusOK || !strings.Contains(msg, c.refused) {
					t.Errorf("%s: %d %s decks %v, want a refusal naming %q", c.name, code, msg, decks, c.refused)
				}
				break
			}
			if code != http.StatusOK || decks[0][:4] != decks[1][:4] || !strings.HasPrefix(decks[0], c.want) {
				t.Errorf("%s seed %d: %d %s decks %v, want both of %q", c.name, seed, code, msg, decks, c.want)
				break
			}
		}
	}
}

// TestDeckCardSets reads the set of a real Foundations deck and of one with an MH3 card.
func TestDeckCardSets(t *testing.T) {
	reg := testutil.CorpusRegistry(t)
	e, err := adapter.New([]string{"fdn", "fdnblbmh3"}, reg, dirac.SurfacePlay)
	if err != nil {
		t.Skip(err)
	}
	dir := setDeckDir(t, map[string]string{"a": "Stab", "b": "Basking Broodscale"})
	got, err := deckCardSets(e, reg, dir, []string{"a", "b"})
	if err != nil || got["a"] != "fdn" || got["b"] != "fdnblbmh3" {
		t.Fatalf("sets %v, err %v", got, err)
	}
}

// setDeckDir writes a 40-card deck for each id: four of the card named and 36 Swamps.
func setDeckDir(t *testing.T, decks map[string]string) string {
	t.Helper()
	dir := t.TempDir()
	for id, card := range decks {
		raw, err := json.Marshal(deck.File{Name: id, Format: "limited", Cards: []deck.Entry{{Name: card, Count: 4}, {Name: "Swamp", Count: 36}}})
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(dir, id+".json"), raw, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return dir
}

// TestServeRefusesMixedSets runs the real server over real decks of two sets: it works out each deck's set at the start, so
// the match-up of a Foundations deck against an MH3 deck is refused, and a new game after an MH3 one deals two MH3 decks.
func TestServeRefusesMixedSets(t *testing.T) {
	url, cancel, done := startServe(t, config{
		engine: adapter.Name, diracSets: "fdn,fdnblbmh3", decksGiven: true, formatsRaw: "constructed", tables: 0, seats: 2,
		autoMana: true, botAutoPayMana: true, vsbot: true, vsbotSpectator: "public",
		decks: setDeckDir(t, map[string]string{"fdn-a": "Stab", "fdn-b": "Stab", "mh3-a": "Basking Broodscale", "mh3-b": "Basking Broodscale"}),
	})
	defer cancel()
	for deadline := time.Now().Add(testutil.WaitBudget); ; time.Sleep(time.Second / 40) {
		var tables []protocol.TableInfo
		err := pollJSON(done, url+"/api/tables", &tables)
		if err == nil {
			break
		}
		if errors.Is(err, errServeExited) || time.Now().After(deadline) {
			t.Fatal(err)
		}
	}
	code, raw := podPost(t, url, podBody(t, map[string]any{"format": "constructed", "bot_policy": "bot", "human_deck": "fdn-a", "bot_deck": "mh3-a"}))
	if code == http.StatusOK || !strings.Contains(string(raw), "different card sets") {
		t.Fatalf("a Foundations deck against an MH3 deck: %d %s", code, raw)
	}
	for seed := 1; seed <= 10; seed++ {
		code, raw := podPost(t, url, podBody(t, map[string]any{"format": "constructed", "bot_policy": "bot", "same_set_as": "mh3-a", "seed": seed}))
		var made httpapi.CreateGameResponse
		if code != http.StatusOK || json.Unmarshal(raw, &made) != nil {
			t.Fatalf("seed %d: %d %s", seed, code, raw)
		}
		var ms []protocol.MatchInfo
		for deadline := time.Now().Add(testutil.WaitBudget); len(ms) == 0; time.Sleep(time.Millisecond) {
			if err := pollJSON(done, url+"/api/tables/"+made.Table+"/matches?seat=0&token="+made.Token, &ms); err != nil || time.Now().After(deadline) {
				t.Fatalf("seed %d: no match: %v", seed, err)
			}
		}
		for _, s := range ms[0].Seats {
			if !strings.HasPrefix(s.DeckID, "mh3-") {
				t.Fatalf("seed %d: a new game after an MH3 one dealt %s", seed, s.DeckID)
			}
		}
	}
}
