// undone writes the lines a person took back in a Battlesphere game as records of their own, to replay like any other:
//
//	go run ./cmd/undone play/data-aline/GAME OUT
//
// makes OUT/<n>/1.{json,intents} for the nth undo, oldest first. There is no 1.events: a replay on the engine that
// played the game makes them, and is right when its log's hash is the "head" in 1.json.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"strconv"

	"github.com/adams-shaun/gorge/server/host"
)

func main() {
	log.SetFlags(0)
	if len(os.Args) != 3 {
		log.Fatal("usage: undone GAME-FOLDER OUT")
	}
	if err := run(filepath.Clean(os.Args[1]), os.Args[2]); err != nil {
		log.Fatal(err)
	}
}

func run(game, out string) error {
	lines, err := host.ReadUndone(filepath.Dir(game), host.TableID(filepath.Base(game)), 1)
	if err != nil {
		return err
	}
	raw, err := os.ReadFile(filepath.Join(game, "1.json"))
	if err != nil {
		return err
	}
	var made map[string]json.RawMessage // raw: a seed doesn't fit a float
	if err := json.Unmarshal(raw, &made); err != nil {
		return err
	}
	for _, k := range []string{"result", "winner", "turns", "reason"} { // the finished game's, not this line's
		delete(made, k)
	}
	for i, l := range lines {
		made["state"] = json.RawMessage(`"live"`)
		made["head"] = json.RawMessage(strconv.Quote(l.Head))
		made["events"] = json.RawMessage(strconv.Itoa(l.Events))
		sc, err := json.MarshalIndent(made, "", "  ")
		if err != nil {
			return err
		}
		var ins bytes.Buffer
		enc := json.NewEncoder(&ins)
		for _, in := range l.Intents {
			if err := enc.Encode(in); err != nil {
				return err
			}
		}
		dir := filepath.Join(out, strconv.Itoa(i+1))
		if err := os.MkdirAll(dir, 0o755); err != nil {
			return err
		}
		for name, b := range map[string][]byte{"1.json": sc, "1.intents": ins.Bytes()} {
			if err := os.WriteFile(filepath.Join(dir, name), b, 0o644); err != nil {
				return err
			}
		}
		fmt.Printf("%s: %d intents, %d of them taken back\n", dir, len(l.Intents), len(l.Intents)-l.At)
	}
	return nil
}
