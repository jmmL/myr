package main

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"

	"github.com/adams-shaun/gorge/organic"
	"github.com/adams-shaun/gorge/organic/spellbench"
	"github.com/adams-shaun/gorge/server/spellbench/protocol"
	"github.com/adams-shaun/gorge/server/spellbench/wire"
)

type request struct {
	Type     string `json:"request_type"`
	Protocol string `json:"protocol"`
	ID       string `json:"request_id"`
	Game     string `json:"game_id"`
	Seed     uint64 `json:"agent_seed"`
	Seat     string `json:"seat"`
	Rules    struct {
		StartingSeat string `json:"starting_seat"`
	} `json:"rules"`
	OwnDeck struct {
		List []protocol.DeckRow `json:"decklist"`
	} `json:"own_deck"`
	Decision protocol.SeatDecision `json:"decision"`
}

func run() error {
	var cfg organic.ArenaConfig
	var auditPath string
	flag.StringVar(&cfg.GoNet, "weights", "", "a4 .orgw weights")
	flag.StringVar(&cfg.CardsDir, "cards", "", "Gorge card corpus directory")
	flag.StringVar(&cfg.Deck, "deck", "", "one Foundations deck JSON used to initialize the arena")
	flag.StringVar(&cfg.BeliefPool, "belief-pool", "", "Foundations training pool TSV for play-out search")
	flag.IntVar(&cfg.Belief, "belief-decks", 0, "number of training decks to use as the closed prior")
	flag.IntVar(&cfg.Playout, "playouts", 0, "play-outs per candidate (0 plays the raw model, 144 is the browser bot's budget)")
	flag.IntVar(&cfg.GoThreads, "threads", 1, "parallel play-out workers")
	flag.BoolVar(&cfg.Greedy, "greedy", false, "choose the model's top move for raw decisions")
	flag.StringVar(&auditPath, "audit", "", "append one JSON coverage record per game")
	// Cheap search (exp 126; the crowned bot's setting since 2026-12-13) and a bot name for other a-line models
	// (anchor ladder, exp 162). Defaults keep the a4 panel (088) unchanged.
	flag.Float64Var(&cfg.StopZ, "stop-z", 0, "stop a move's play-outs once the leader is clear by this many paired standard errors (0: off)")
	flag.Float64Var(&cfg.StopEq, "stop-eq", 0, "also stop when every rival is confidently within this win chance of the leader (0: off)")
	flag.IntVar(&cfg.StopStep, "stop-step", 0, "worlds per stop-rule round (0: 8)")
	prefix := flag.String("name", "a4", "registered bot name prefix (-raw or -playout is appended)")
	flag.Parse()
	if cfg.Deck == "" || cfg.GoNet == "" || cfg.Playout < 0 || cfg.GoThreads < 1 {
		return fmt.Errorf("-weights and -deck are required; -playouts must be nonnegative and -threads positive")
	}
	bot, err := spellbench.New(cfg)
	if err != nil {
		return err
	}
	name := *prefix + "-raw"
	if cfg.Playout > 0 {
		name = *prefix + "-playout"
	}
	version := fmt.Sprintf("0.1.0/k%d-t%d-b%d-g%t", cfg.Playout, cfg.GoThreads, cfg.Belief, cfg.Greedy)
	if cfg.StopZ > 0 || cfg.StopEq > 0 {
		version += fmt.Sprintf("-z%g-eq%g-s%d", cfg.StopZ, cfg.StopEq, cfg.StopStep)
	}
	audit := os.Stderr
	if auditPath != "" {
		audit, err = os.OpenFile(auditPath, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0600)
		if err != nil {
			return err
		}
		defer audit.Close()
	}
	return serve(os.Stdin, os.Stdout, audit, bot, name, version)
}

func serve(r io.Reader, w, diagnostics io.Writer, b *spellbench.Bot, name, version string) error {
	reader := wire.NewReader(r)
	writer := json.NewEncoder(w)
	game := ""
	for {
		line, readErr := reader.ReadLine()
		if errors.Is(readErr, io.EOF) {
			return nil
		}
		var q request
		err := readErr
		code := "malformed_json"
		if err != nil && !errors.Is(err, wire.ErrLineTooLong) {
			return err
		}
		if err == nil {
			err = json.Unmarshal(line, &q)
		}
		resp := map[string]any{"protocol": protocol.Name, "request_id": q.ID}
		if err == nil {
			code = "malformed_request"
			switch {
			case q.Protocol != protocol.Name:
				err = fmt.Errorf("expected %s", protocol.Name)
			case q.Type == "hello":
				resp["response_type"] = "hello_ok"
				resp["bot"] = map[string]string{"name": name, "version": version}
				resp["requires"] = map[string][]string{"observation": {}, "extensions": {}}
				resp["extensions_accepted"] = []string{}
			case q.Type == "game_start":
				game = ""
				if q.Game == "" {
					err = fmt.Errorf("missing game_id")
					break
				}
				err = b.Start(q.Seat, q.Rules.StartingSeat, q.OwnDeck.List, q.Seed)
				if err == nil {
					game = q.Game
				}
				resp["response_type"] = "ack"
			case q.Type == "choose" && q.Game == game && game != "":
				var pick uint32
				code = "internal_error"
				pick, err = b.Choose(&q.Decision)
				if err == nil {
					resp["response_type"] = "choice"
					resp["selection"] = map[string]uint32{"candidate_id": pick}
				}
			case q.Type == "game_over" && q.Game == game && game != "":
				if err := json.NewEncoder(diagnostics).Encode(struct {
					Bot  string `json:"bot"`
					Game string `json:"game_id"`
					spellbench.Stats
				}{name, game, b.Stats}); err != nil {
					return err
				}
				game = ""
				resp["response_type"] = "ack"
			case q.Type == "ping":
				resp["response_type"] = "ack"
			default:
				err = fmt.Errorf("unexpected %s for game %q", q.Type, q.Game)
			}
		}
		if err != nil {
			resp["response_type"] = "error"
			resp["error"] = map[string]string{"code": code, "message": err.Error()}
		}
		if err := writer.Encode(resp); err != nil {
			return err
		}
	}
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
