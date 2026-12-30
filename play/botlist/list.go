package botlist

import (
	"encoding/json"
	"fmt"
	"os"
	"slices"
	"strings"
)

// Defaults is s with an empty card set and an empty closed list filled in: Foundations and its train decks.
func (s Spec) Defaults() Spec {
	if s.Set == "" {
		s.Set = "fdn"
	}
	if s.Pool == "" {
		s.Pool = "draft-zero/data/gorge/pool.tsv"
	}
	if s.Belief == 0 {
		s.Belief = 28366
	}
	return s
}

// Read is play/battlesphere.json: gorged's flags, and the bots in the file's order. Each bot has a name, a label, a
// checkpoint and the options that Parse knows.
func Read(path string) (server []string, bots []Spec, err error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, nil, err
	}
	var list struct {
		Server []string
		Bots   []struct {
			Name, Label, Ckpt string
			Options           map[string]any
		}
	}
	if err := json.Unmarshal(b, &list); err != nil {
		return nil, nil, fmt.Errorf("%s: %w", path, err)
	}
	if len(list.Bots) == 0 {
		return nil, nil, fmt.Errorf("%s: no bots", path)
	}
	for _, e := range list.Bots {
		opts := []string{e.Name + "=" + e.Ckpt}
		for k, v := range e.Options {
			opts = append(opts, fmt.Sprintf("%s=%v", k, v))
		}
		slices.Sort(opts[1:])
		s, err := Parse(strings.Join(opts, ","))
		if err != nil {
			return nil, nil, fmt.Errorf("%s: %w", path, err)
		}
		s.Label = e.Label
		bots = append(bots, s.Defaults())
	}
	return list.Server, bots, nil
}
