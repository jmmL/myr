// Serve a .dzgw checkpoint through Gorge's neutral Spellbench adapter.
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"math"
	"math/rand/v2"
	"os"
	"regexp"

	"github.com/adams-shaun/gorge/bots"
	"github.com/adams-shaun/gorge/bots/gonet"
	"github.com/adams-shaun/gorge/bots/policynet"
	"github.com/adams-shaun/gorge/bots/spellbench/builtins"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/seat"
	"github.com/adams-shaun/gorge/engine/view"
	"github.com/adams-shaun/gorge/server/spellbench/agent"
)

type checkpointSeat struct {
	model    *policynet.Model
	fallback seat.Seat
	sample   bool
	rng      *rand.Rand
	scored   int
	// diracLands plays the fallback's land drop without asking the policy, as dirac does: the gym nets never
	// score a land play against pass (dirac search/points.go, LandSearch off), and asked anyway they mostly pass
	// (exp 2026-12-05_030: g011 vs uniform on managym 0.43 without, 0.90 with).
	diracLands bool
	// policyCasts lets the policy choose casts at priority. Under auto-pay the neutral decision lists almost no
	// legacy cast options; each payable cast is a PaymentAction, which the tactical fallback otherwise answers
	// itself (exp 030 §5). Each action with a plan becomes a candidate scored as its plain cast option, appended
	// after d's own options: azmcts priorsWith's payCasts form, dirac's PriorTopK prior (exp 2026-12-05_038).
	policyCasts bool
	// tacticalOnly answers every decision with the tactical fallback and never scores the policy: the `tact`
	// control and ladder anchor (exp 030, 034).
	tacticalOnly bool
	casts        int // decisions where the policy answered with a cast it was offered as a payment action
	castOffers   int // decisions where at least one payment-action cast was offered to the policy
}

func (s *checkpointSeat) Decide(ctx context.Context, v view.View, d decision.Decision) (decision.Intent, error) {
	switch d.Kind {
	case decision.KPriority, decision.KTarget, decision.KChoose, decision.KAttackers, decision.KBlockers:
	default:
		return s.fallback.Decide(ctx, v, d)
	}
	fallback, err := s.fallback.Decide(ctx, v, d)
	if s.tacticalOnly {
		return fallback, err
	}
	if err != nil || len(d.Options) == 0 || len(fallback.Choices) > 1 || fallback.Announce != nil {
		return fallback, err
	}
	castsHere := s.policyCasts && d.Kind == decision.KPriority
	if fallback.Payment != nil && !castsHere {
		return fallback, err
	}
	if s.diracLands && d.Kind == decision.KPriority && len(fallback.Choices) == 1 &&
		fallback.Choices[0] >= 0 && fallback.Choices[0] < len(d.Options) && d.Options[fallback.Choices[0]].Kind == "play_land" {
		return fallback, nil
	}
	in := decision.Intent{Player: d.Player, Seq: d.Seq}
	var answers []decision.Intent
	var options []policynet.Option
	valid := make([]bool, len(d.Options))
	for i := range d.Options {
		candidate := in
		candidate.Choices = []int{i}
		valid[i] = d.Validate(candidate) == nil
	}
	// Payment-action casts with no valid legacy option of their own, in offer order.
	var payCasts []*decision.PaymentAction
	if castsHere {
		for i := range d.PaymentActions {
			a := &d.PaymentActions[i]
			if len(a.Plans) == 0 {
				continue
			}
			if b := a.BaseOptionIndex; b != nil && *b >= 0 && *b < len(d.Options) && valid[*b] {
				continue
			}
			payCasts = append(payCasts, a)
		}
	}
	n := len(d.Options) + len(payCasts)
	for i, o := range d.Options {
		if valid[i] {
			candidate := in
			candidate.Choices = []int{i}
			answers = append(answers, candidate)
			options = append(options, policynet.EncodeOptionWith(s.model.Features, v, d.Player, d.Kind, o, i, n))
		}
	}
	fallbackOffered := fallback.Payment == nil
	for j, a := range payCasts {
		candidate := in
		// No d.Validate here: in the neutral world it rejects every payment intent, the fallback's too ("payment
		// action id is malformed"), while the session accepts them by action ID. The candidate is the offered
		// action with its first plan, as the AutoPay fallback itself answers (builtins payWith).
		candidate.Payment = &decision.PaymentSelection{ActionID: a.ID, Plan: decision.ClonePaymentPlan(a.Plans[0])}
		if fallback.Payment != nil && fallback.Payment.ActionID == a.ID {
			candidate = fallback // the fallback's own plan for this action, verbatim
			fallbackOffered = true
		}
		answers = append(answers, candidate)
		options = append(options, policynet.EncodeOptionWith(s.model.Features, v, d.Player, d.Kind,
			decision.Option{Kind: "cast", Obj: a.Cast.Object, Player: d.Player, Label: a.Label}, len(d.Options)+j, n))
	}
	if !fallbackOffered {
		return fallback, nil
	}
	// An empty declaration is legal for some targets and combat decisions.
	if len(fallback.Choices) == 0 && d.Validate(fallback) == nil {
		answers = append(answers, fallback)
		options = append(options, policynet.EncodeOptionWith(s.model.Features, v, d.Player, d.Kind,
			decision.Option{Kind: "pass"}, len(d.Options), len(d.Options)+1))
	}
	if len(answers) < 2 {
		return fallback, nil
	}
	scores := s.model.Score(policynet.EncodeStateWith(s.model.Features, v, d.Player, nil), options)
	s.scored++
	if len(payCasts) > 0 {
		s.castOffers++
	}
	pick := func(i int) (decision.Intent, error) {
		if answers[i].Payment != nil {
			s.casts++
		}
		return answers[i], nil
	}
	best := 0
	for i, score := range scores {
		if math.IsNaN(float64(score)) || math.IsInf(float64(score), 0) {
			return decision.Intent{}, fmt.Errorf("checkpoint produced a non-finite policy score")
		}
		if score > scores[best] {
			best = i
		}
	}
	if s.sample {
		weights := make([]float64, len(scores))
		total := 0.0
		for i, score := range scores {
			weights[i] = math.Exp(float64(score) - float64(scores[best]))
			total += weights[i]
		}
		draw := s.rng.Float64() * total
		for i, weight := range weights {
			draw -= weight
			if draw < 0 {
				return pick(i)
			}
		}
	}
	return pick(best)
}

type flushWriter struct{ *bufio.Writer }

func (w flushWriter) Write(p []byte) (int, error) {
	n, err := w.Writer.Write(p)
	if err == nil {
		err = w.Flush()
	}
	return n, err
}

func run() error {
	net := flag.String("net", "", "closed-list .dzgw checkpoint")
	corpus := flag.String("corpus", "", "compiled Gorge card corpus")
	mode := flag.String("mode", "greedy", "greedy or sample")
	tag := flag.String("tag", "", "optional unique ID suffix for a tournament entrant")
	audit := flag.String("audit", "", "append one checkpoint scoring record per completed game")
	tacticalOnly := flag.Bool("tactical-only", false, "answer every decision with the tactical fallback (exp 030 control, ladder anchor `tact`)")
	policyCasts := flag.Bool("policy-casts", false, "let the policy choose casts offered as payment actions (exp 2026-12-05_038); off keeps earlier panels comparable")
	diracLands := flag.Bool("dirac-lands", false, "play the fallback's land drop unasked, as dirac does (exp 2026-12-05_030); off keeps earlier panels comparable")
	native := flag.Bool("native", false, "read gorge's x_gorge_view_v1 instead of rebuilding from the v2 observation (gorge env only; exp 028)")
	flag.Parse()
	if *mode != "greedy" && *mode != "sample" {
		return fmt.Errorf("unknown policy mode %q", *mode)
	}
	reg, err := cards.OpenCorpus(*corpus)
	if err != nil {
		return err
	}
	model, err := gonet.Model(*net)
	if err != nil {
		return err
	}
	if model.Features != policynet.FeaturesEntity {
		return fmt.Errorf("checkpoint needs the redacted entity encoder, got %v", model.Features)
	}
	key := "dzgw-" + *mode
	if *tag != "" {
		if valid, _ := regexp.MatchString("^[a-z0-9]+(-[a-z0-9]+)*$", *tag); !valid {
			return fmt.Errorf("invalid tournament entrant tag %q", *tag)
		}
		key += "-" + *tag
	}
	var current *checkpointSeat
	bots.Register(bots.Entry{
		Info: bots.Info{Name: key, Label: key, Tier: bots.Experimental, MaxSeats: 2},
		New: func(o bots.Options) (seat.Seat, error) {
			current = &checkpointSeat{
				model:        model,
				fallback:     builtins.NewTactical(builtins.AutoPay, o.Seed, builtins.NewRegistryLookup(reg), builtins.DefaultTacticalWeights()),
				sample:       *mode == "sample",
				rng:          rand.New(rand.NewPCG(o.Seed, 1)),
				diracLands:   *diracLands,
				policyCasts:  *policyCasts,
				tacticalOnly: *tacticalOnly,
			}
			return current, nil
		},
	})
	server, err := agent.New(key)
	if err != nil {
		return err
	}
	server.SetRegistry(reg)
	if !*native {
		if err := server.EnableNeutral(); err != nil {
			return err
		}
	}
	server.OnGameOver = func() {
		if *audit == "" {
			return
		}
		log, err := os.OpenFile(*audit, os.O_WRONLY|os.O_APPEND|os.O_CREATE, 0600)
		if err != nil {
			panic(err)
		}
		defer log.Close()
		if err := json.NewEncoder(log).Encode(map[string]int{
			"scored": current.scored, "translation_fallbacks": server.Fallbacks(), "forced": server.Forced(),
			"cast_offers": current.castOffers, "policy_casts": current.casts,
		}); err != nil {
			panic(err)
		}
	}
	return agent.Serve(os.Stdin, flushWriter{bufio.NewWriter(os.Stdout)}, server)
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
