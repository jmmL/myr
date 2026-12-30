// Command playbots wraps gorged so trained .dzgw networks (from dirac gym,
// DraftZero, GNNs, or external runs) can be registered at startup with -netbot
// and played against in the browser alongside built-in bots and -sb-agent
// SpellBench v2 bots.
package main

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/bots"
	_ "github.com/adams-shaun/gorge/bots/all"
	"github.com/adams-shaun/gorge/bots/azmcts"
	"github.com/adams-shaun/gorge/bots/azredeal"
	"github.com/adams-shaun/gorge/bots/botpolicy"
	_ "github.com/adams-shaun/gorge/bots/castprofile"
	"github.com/adams-shaun/gorge/bots/gonet"
	"github.com/adams-shaun/gorge/bots/policynet"
	_ "github.com/adams-shaun/gorge/bots/sbbuiltin"
	_ "github.com/adams-shaun/gorge/bots/sbsearch"
	_ "github.com/adams-shaun/gorge/bots/search"
	"github.com/adams-shaun/gorge/bots/searchprobe"
	"github.com/adams-shaun/gorge/draft/gorgedevents"
	"github.com/adams-shaun/gorge/engine/seat"
	"github.com/adams-shaun/gorge/server/gorged"
)

var policyNameRE = regexp.MustCompile(`^[a-z][a-z0-9]*(-[a-z0-9]+)*$`)

type netBotSpec struct {
	name       string
	netPath    string
	sims       int
	cpuct      float64
	topk       int
	priorOnly  bool
	decks      string
	belief     string
	beliefPool string
	demoTable  bool
	label      string
}

type parsedCLI struct {
	specs          []netBotSpec
	gorgedArgs     []string
	defDecks       string
	defBelief      string
	defBeliefPool  string
	rawNetBotFlags []string
}

func parseArgs(args []string) (parsedCLI, error) {
	var out parsedCLI
	var passthrough []string

	consumeValue := func(i int, flagName string, hasEq bool, eqVal string) (string, int, error) {
		if hasEq {
			return eqVal, i, nil
		}
		if i+1 >= len(args) {
			return "", i, fmt.Errorf("%s requires a value", flagName)
		}
		return args[i+1], i + 1, nil
	}

	for i := 0; i < len(args); i++ {
		arg := args[i]
		name, eqVal, hasEq := strings.Cut(arg, "=")
		switch name {
		case "-netbot", "--netbot":
			val, next, err := consumeValue(i, name, hasEq, eqVal)
			if err != nil {
				return parsedCLI{}, err
			}
			out.rawNetBotFlags = append(out.rawNetBotFlags, val)
			i = next
		case "-default-net-decks", "--default-net-decks":
			val, next, err := consumeValue(i, name, hasEq, eqVal)
			if err != nil {
				return parsedCLI{}, err
			}
			out.defDecks = val
			i = next
		case "-default-net-belief", "--default-net-belief":
			val, next, err := consumeValue(i, name, hasEq, eqVal)
			if err != nil {
				return parsedCLI{}, err
			}
			out.defBelief = val
			i = next
		case "-default-net-belief-pool", "--default-net-belief-pool":
			val, next, err := consumeValue(i, name, hasEq, eqVal)
			if err != nil {
				return parsedCLI{}, err
			}
			out.defBeliefPool = val
			i = next
		default:
			passthrough = append(passthrough, arg)
		}
	}

	defBelief := out.defBelief
	if defBelief == "" {
		defBelief = out.defDecks
	}

	seen := map[string]bool{}
	for _, raw := range out.rawNetBotFlags {
		spec, err := parseNetBotSpec(raw, out.defDecks, defBelief, out.defBeliefPool)
		if err != nil {
			return parsedCLI{}, err
		}
		if seen[spec.name] {
			return parsedCLI{}, fmt.Errorf("-netbot: duplicate policy name %q", spec.name)
		}
		seen[spec.name] = true
		out.specs = append(out.specs, spec)
	}

	var synth []string
	for _, s := range out.specs {
		synth = append(synth,
			"-"+s.name+"-net", s.netPath,
			"-"+s.name+"-decks", s.decks,
			"-"+s.name+"-belief", s.belief,
			fmt.Sprintf("-%s-demo-table=%t", s.name, s.demoTable),
		)
		if s.beliefPool != "" {
			synth = append(synth, "-"+s.name+"-belief-pool", s.beliefPool)
		}
	}
	out.gorgedArgs = append(synth, passthrough...)
	return out, nil
}

func parseNetBotSpec(raw, defDecks, defBelief, defBeliefPool string) (netBotSpec, error) {
	parts := strings.Split(raw, ",")
	if len(parts) == 0 || strings.TrimSpace(parts[0]) == "" {
		return netBotSpec{}, fmt.Errorf("-netbot: empty spec")
	}
	name, netPath, ok := strings.Cut(parts[0], "=")
	if !ok {
		return netBotSpec{}, fmt.Errorf("-netbot %q: want name=path[,key=value...]", raw)
	}
	name = strings.TrimSpace(name)
	netPath = strings.TrimSpace(netPath)
	if !policyNameRE.MatchString(name) {
		return netBotSpec{}, fmt.Errorf("-netbot: invalid policy name %q (want ^[a-z][a-z0-9]*(-[a-z0-9]+)*$)", name)
	}
	if netPath == "" {
		return netBotSpec{}, fmt.Errorf("-netbot %s: missing network path (or 'none')", name)
	}

	spec := netBotSpec{
		name:       name,
		netPath:    netPath,
		sims:       100,
		cpuct:      0.5,
		topk:       6,
		decks:      defDecks,
		belief:     defBelief,
		beliefPool: defBeliefPool,
	}
	var beliefSet bool

	for _, kv := range parts[1:] {
		if strings.TrimSpace(kv) == "" {
			continue
		}
		k, v, hasEq := strings.Cut(kv, "=")
		if !hasEq {
			return netBotSpec{}, fmt.Errorf("-netbot %s: option %q missing '='", name, kv)
		}
		k = strings.TrimSpace(k)
		v = strings.TrimSpace(v)
		switch k {
		case "sims":
			n, err := strconv.Atoi(v)
			if err != nil {
				return netBotSpec{}, fmt.Errorf("-netbot %s: sims %q: %w", name, v, err)
			}
			spec.sims = n
		case "cpuct":
			f, err := strconv.ParseFloat(v, 64)
			if err != nil {
				return netBotSpec{}, fmt.Errorf("-netbot %s: cpuct %q: %w", name, v, err)
			}
			spec.cpuct = f
		case "topk":
			n, err := strconv.Atoi(v)
			if err != nil {
				return netBotSpec{}, fmt.Errorf("-netbot %s: topk %q: %w", name, v, err)
			}
			spec.topk = n
		case "prior_only":
			b, err := strconv.ParseBool(v)
			if err != nil {
				return netBotSpec{}, fmt.Errorf("-netbot %s: prior_only %q: %w", name, v, err)
			}
			spec.priorOnly = b
		case "decks":
			spec.decks = v
		case "belief":
			spec.belief = v
			beliefSet = true
		case "belief_pool":
			spec.beliefPool = v
		case "demo":
			b, err := strconv.ParseBool(v)
			if err != nil {
				return netBotSpec{}, fmt.Errorf("-netbot %s: demo %q: %w", name, v, err)
			}
			spec.demoTable = b
		case "label":
			spec.label = v
		default:
			return netBotSpec{}, fmt.Errorf("-netbot %s: unknown option %q", name, k)
		}
	}

	if !beliefSet && spec.belief == "" {
		spec.belief = spec.decks
	}

	if spec.netPath != "none" {
		st, err := os.Stat(spec.netPath)
		if err != nil {
			return netBotSpec{}, fmt.Errorf("-netbot %s: network %q: %w", name, spec.netPath, err)
		}
		if st.IsDir() {
			return netBotSpec{}, fmt.Errorf("-netbot %s: network %q is a directory", name, spec.netPath)
		}
	} else if spec.priorOnly {
		return netBotSpec{}, fmt.Errorf("-netbot %s: prior_only=true cannot be used with net=none", name)
	}

	if !spec.priorOnly && spec.sims < 1 {
		return netBotSpec{}, fmt.Errorf("-netbot %s: sims must be >= 1, got %d", name, spec.sims)
	}
	if spec.cpuct <= 0 {
		return netBotSpec{}, fmt.Errorf("-netbot %s: cpuct must be > 0, got %g", name, spec.cpuct)
	}
	if spec.topk != 0 && spec.topk < 2 {
		return netBotSpec{}, fmt.Errorf("-netbot %s: topk must be 0 or >= 2, got %d", name, spec.topk)
	}
	if spec.decks == "" {
		return netBotSpec{}, fmt.Errorf("-netbot %s: decks directory is required (pass decks=... or -default-net-decks)", name)
	}
	if spec.belief == "" {
		return netBotSpec{}, fmt.Errorf("-netbot %s: belief directory is required (pass belief=... or -default-net-belief)", name)
	}

	return spec, nil
}

func buildNetBotInfo(spec netBotSpec, netPath string) bots.Info {
	label := spec.label
	var desc string
	if netPath == "none" {
		if label == "" {
			label = fmt.Sprintf("%s (AlphaZero %d sims, heuristic leaf)", spec.name, spec.sims)
		}
		desc = fmt.Sprintf("Closed-list AlphaZero search with %d simulations (cpuct %.2f) and heuristic leaf evaluation (no neural network).", spec.sims, spec.cpuct)
	} else {
		base := filepath.Base(netPath)
		parent := filepath.Base(filepath.Dir(netPath))
		shortPath := filepath.Join(parent, base)
		if spec.priorOnly {
			if label == "" {
				label = fmt.Sprintf("%s (raw policy prior, %s)", spec.name, shortPath)
			}
			desc = fmt.Sprintf("Raw .dzgw policy network (%s) without MCTS search (PriorOnly, top-k %d).", shortPath, spec.topk)
		} else {
			if label == "" {
				label = fmt.Sprintf("%s (%d sims, %s)", spec.name, spec.sims, shortPath)
			}
			desc = fmt.Sprintf("Closed-list AlphaZero MCTS (%d sims, cpuct %.2f, top-k %d) guided by .dzgw checkpoint %s.", spec.sims, spec.cpuct, spec.topk, shortPath)
		}
	}
	return bots.Info{
		Name:        spec.name,
		Label:       label,
		Description: desc,
		Tier:        bots.Production,
		Env:         true,
		Search:      true,
		ClosedLists: true,
		Formats:     []string{"constructed"},
		MaxSeats:    2,
		Caretaker:   "bot",
	}
}

func newNetBotSeat(spec netBotSpec, model *policynet.Model, belief *searchprobe.Belief, o bots.Options) (seat.Seat, error) {
	cfg := azredeal.Hosted()
	cfg.World = azmcts.WorldRedealClosed
	cfg.Belief = belief
	cfg.Search.Sims = spec.sims
	cfg.Search.CPUCT = spec.cpuct
	cfg.Search.AutoPayment = o.AutoPayMana
	if model != nil {
		cfg.Search.PriorTopK = spec.topk
	}
	cfg.Search.OpponentNodes = true
	cfg.Search.OpponentMirror = true
	cfg.Search.Kinds = azmcts.FullKinds()
	cfg.Search.Kinds.Mulligan = true
	cfg.Search.MulliganWorlds = azredeal.MulliganWorlds
	cfg.Search.MulliganTurns = azredeal.MulliganTurns
	cfg.Mulligan = botpolicy.MulliganConstructed
	cfg.Search.Line = o.ExpectedLine
	if spec.priorOnly {
		cfg.PriorOnly = true
		cfg.Search.StopEarly = nil
	} else {
		cfg.Search.StopEarly = &azmcts.GapStop{Sims: spec.sims}
	}
	return azredeal.NewWithModel(o, cfg, model)
}

func registerNetBot(spec netBotSpec) {
	gorged.RegisterNetBot(spec.name, gorged.NetBot{
		NetHelp: fmt.Sprintf("the .dzgw checkpoint (or 'none') for %s", spec.name),
		Enable: func(path string, belief *searchprobe.Belief) error {
			var model *policynet.Model
			if path != "none" {
				var err error
				model, err = gonet.Model(path)
				if err != nil {
					return fmt.Errorf("%s: load %s: %w", spec.name, path, err)
				}
			}
			info := buildNetBotInfo(spec, path)
			bots.Register(bots.Entry{
				Info: info,
				New: func(o bots.Options) (seat.Seat, error) {
					return newNetBotSeat(spec, model, belief, o)
				},
			})
			return nil
		},
	})
}

func extensions() gorged.Extensions {
	events := &gorgedevents.Plugin{}
	return gorged.Extensions{Events: events, Flags: events.Flags}
}

func main() {
	parsed, err := parseArgs(os.Args[1:])
	if err != nil {
		fmt.Fprintln(os.Stderr, "playbots:", err)
		os.Exit(2)
	}
	for _, spec := range parsed.specs {
		registerNetBot(spec)
	}
	os.Exit(gorged.Main(parsed.gorgedArgs, extensions()))
}
