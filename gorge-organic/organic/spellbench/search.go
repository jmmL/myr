package spellbench

import (
	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/server/spellbench/protocol"
)

// search uses the same play-out evaluator as the browser arena. The neutral
// host is authoritative: every offered choice must have an unambiguous legal
// Dirac action at this snapshot before any simulation is attempted.
func (b *Bot) search(p *position, d *protocol.SeatDecision) (int, string, error) {
	if p.decision.Kind != dirac.DkPriority || !p.exact {
		return 0, "observation", nil
	}
	world := p.board
	passes := uint8(0)
	if d.Observation.PassedSeats == nil {
		if world.Active != world.Prio {
			passes = 1
		}
	} else {
		for _, s := range d.Observation.PassedSeats {
			if pass, ok := seat(s); ok && pass != b.player {
				passes = 1
			}
		}
	}
	if !b.complete(&world) {
		return 0, "deck_accounting", nil
	}
	if err := b.world.InitObservedPriority(b.table, &world, b.starter, passes, b.seed^d.SeatStep); err != nil {
		return 0, "position", nil
	}
	b.world.SetNoElide(true)
	native := b.world.Step()
	if native.Kind != dirac.DkPriority || native.Player != b.player || b.world.Turn() != int(world.Turn) {
		return 0, "position", nil
	}
	if !b.matchesBoard(p) {
		return 0, "public_board_mismatch", nil
	}

	filtered := p.decision
	used := make(map[dirac.Action]bool)
	for i, c := range d.Candidates {
		expected := p.decision.Options[i]
		switch c.Semantic.Kind {
		case "pass", "play_land":
		case "cast_spell":
			switch label(c.Semantic, "method") {
			case "normal", "flashback", "adventure", "mdfc_back", "split_left", "split_right":
			default:
				return 0, "candidate_mapping", nil
			}
		case "activate_ability":
			// Index spaces are engine-specific. A single offered activation
			// per object on both sides can be matched without trusting the index.
			for j, other := range d.Candidates {
				if i != j && other.Semantic.Kind == "activate_ability" && p.decision.Options[j].Source() == expected.Source() {
					return 0, "candidate_mapping", nil
				}
			}
		default:
			return 0, "candidate_mapping", nil
		}
		var match dirac.Action
		count := 0
		for _, a := range native.Options[:native.N] {
			if a == expected || c.Semantic.Kind == "activate_ability" && a.Kind() == dirac.AkActivate && a.Source() == expected.Source() {
				match = a
				count++
			}
		}
		if count != 1 || used[match] {
			return 0, "candidate_mapping", nil
		}
		used[match] = true
		filtered.Options[i] = match
	}

	before := b.game.Stats()
	choice, err := b.game.Pick(&b.world, &filtered)
	if err != nil {
		return 0, "", err
	}
	after := b.game.Stats()
	b.Stats.Simulations += after.PoPlayouts - before.PoPlayouts
	if after.Fallbacks > before.Fallbacks || after.PoPlayouts == before.PoPlayouts {
		return 0, "no_playout_score", nil
	}
	for i, a := range filtered.Options[:filtered.N] {
		if a == choice {
			return i, "", nil
		}
	}
	return 0, "candidate_mapping", nil
}

// complete adds the seat's unseen own cards from its registered list. The
// opponent's hidden zones contain anonymous placeholders that the native
// closed-list dealer replaces before every simulation.
func (b *Bot) complete(p *dirac.Projection) bool {
	left := make(map[kop.CardID]int)
	for _, id := range b.own {
		if id == unknownCard || b.set.InertID(id) {
			return false
		}
		left[id]++
	}
	for i := dirac.Obj(1); i < p.NObj; i++ {
		o := &p.Objs[i]
		if o.Owner == b.player && !o.Token {
			if left[o.Card] == 0 {
				return false
			}
			left[o.Card]--
		}
	}
	appendCard := func(id kop.CardID, side uint8, zone kop.Zone) bool {
		if p.NObj >= dirac.MaxObj {
			return false
		}
		p.Objs[p.NObj] = dirac.ProjObj{Card: id, Owner: side, Ctrl: side, Zone: zone, Attached: dirac.NoObj, Blocks: dirac.NoObj, Attacks: dirac.NoTarget}
		p.NObj++
		return true
	}
	ownN := 0
	// Iterate in registered-list order. The dealer shuffles in each world,
	// and there is no input for the host's real library order.
	for _, id := range b.own {
		if left[id] > 0 {
			if !appendCard(id, b.player, kop.ZoneLibrary) {
				return false
			}
			left[id]--
			ownN++
		}
	}
	if ownN != int(p.LibN[b.player]) {
		return false
	}
	opp := 1 - b.player
	filler := b.cards["Mountain"]
	for i := 0; i < int(p.HandN[opp]); i++ {
		if !appendCard(filler, opp, kop.ZoneHand) {
			return false
		}
	}
	for i := 0; i < int(p.LibN[opp]); i++ {
		if !appendCard(filler, opp, kop.ZoneLibrary) {
			return false
		}
	}
	return true
}

func (b *Bot) matchesBoard(observed *position) bool {
	var rebuilt dirac.Projection
	b.world.Project(&rebuilt)
	if rebuilt.Prio != observed.board.Prio || rebuilt.Step != observed.board.Step || rebuilt.NStack != 0 ||
		rebuilt.Life != observed.board.Life || rebuilt.Lands != observed.board.Lands || rebuilt.Pool != observed.board.Pool ||
		rebuilt.HandN != observed.board.HandN || rebuilt.LibN != observed.board.LibN {
		return false
	}
	for i := dirac.Obj(1); i < observed.board.NObj; i++ {
		want, have := &observed.board.Objs[i], &rebuilt.Objs[i]
		if want.Zone != have.Zone || want.Card != have.Card {
			return false
		}
		if want.Zone != kop.ZoneBattlefield {
			continue
		}
		if want.Ctrl != have.Ctrl || want.Flags != have.Flags || want.Damage != have.Damage ||
			want.Power != have.Power || want.Tough != have.Tough || want.Attached != have.Attached || want.Counters != have.Counters || want.CountersX != have.CountersX {
			return false
		}
		if observed.knownKeywords[i] {
			kw, _ := b.world.FeatKeywords(i)
			if kw != observed.keywords[i] {
				return false
			}
		}
	}
	return true
}
