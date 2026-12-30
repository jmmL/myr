package adapter

// Laid over the engine by tools/direct_cards (private top/main): a game from a scripted start in any kernel setting, whose
// priority lists every play the kernel offers. The ordinary adapter turns some casts into payment actions and drops the
// second of two casts of one card; a card test must see the kernel's own menu.

import (
	"fmt"
	"slices"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
	"github.com/adams-shaun/gorge/dirac/kop"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/game"
	"github.com/adams-shaun/gorge/engine/state"
)

// Scen is a game a card test drives.
type Scen struct {
	*Game
	list *decision.Decision // the priority menu, nil until asked for
	acts []dirac.Action
}

func NewScen(set cardset.Set, tbl *kop.Table, reg *cards.Registry, decks [][]*cards.Card, seed uint64, cfg dirac.Config, st *dirac.Start) (*Scen, error) {
	var ids [dirac.MaxSeats][]dirac.CardID
	for i, d := range decks {
		var err error
		if ids[i], err = deckIDs(tbl, d); err != nil {
			return nil, err
		}
	}
	g := &Game{eng: &Engine{sets: []cardset.Set{set}, reg: reg, surface: dirac.SurfacePlay}, set: set, tbl: tbl, hold: holdTable(tbl),
		cfg: game.Config{Decks: decks, Names: []string{"p0", "p1"}, Seed: seed}, log: newLog(seed)}
	g.tr.BindSet(set, tbl, reg)
	g.bind()
	g.s.InitNStart(tbl, ids, uint8(len(decks)), seed, cfg, st)
	g.s.Project(&g.kp)
	g.ids.sync(&g.kp)
	g.settle()
	return &Scen{Game: g}, nil
}

// StandIn changes the position from outside the game (a test's floating mana) and asks the pending decision again.
func (c *Scen) StandIn(f func(*dirac.State)) {
	f(&c.s)
	c.list = nil
	c.settle()
}

// Ask is the pending decision, with every kernel play at priority.
func (c *Scen) Ask() *decision.Decision {
	if c.pend == nil {
		return nil
	}
	if c.pend.Kind != decision.KPriority {
		c.relabel()
		return c.pend
	}
	if c.list != nil {
		return c.list
	}
	d := &decision.Decision{Seq: c.pend.Seq, Player: c.pend.Player, Kind: decision.KPriority, Min: 1, Max: 1}
	c.acts = c.acts[:0]
	var es []entry
	var pass []dirac.Action
	for i := 0; i < int(c.d.N); i++ {
		if x := c.d.Options[i]; x.Kind() == dirac.AkPass {
			pass = append(pass, x)
		} else {
			es = append(es, c.priorityEntry(c.d.Player, x))
		}
	}
	for i := 1; i < len(es); i++ {
		for j := i; j > 0 && es[j].key < es[j-1].key; j-- {
			es[j], es[j-1] = es[j-1], es[j]
		}
	}
	add := func(o decision.Option, a dirac.Action) {
		if fs := c.face2(o); o.Kind == "cast" && fs != "" {
			o.Label = fs + " (" + o.Mode + ")"
		}
		o.Index = len(d.Options)
		d.Options, c.acts = append(d.Options, o), append(c.acts, a)
	}
	for _, e := range es {
		add(e.opt, e.act)
	}
	for _, a := range pass {
		add(decision.Option{Kind: "pass", Label: "Pass"}, a)
	}
	c.list = d
	return d
}

// Answer plays choices of Ask's decision.
func (c *Scen) Answer(choices []int) error {
	d := c.Ask()
	if d.Kind == decision.KPriority {
		if len(choices) != 1 || choices[0] < 0 || choices[0] >= len(c.acts) {
			return fmt.Errorf("priority takes one play, not %v", choices)
		}
		a := c.acts[choices[0]]
		c.s.Apply(a)
		c.passed = a.Kind() == dirac.AkPass
	} else {
		if err := d.Validate(decision.Intent{Seq: d.Seq, Player: d.Player, Choices: choices}); err != nil {
			return err
		}
		c.scratch()
		if !c.multi {
			c.ws.Apply(c.Game.acts[choices[0]])
		} else {
			if err := c.playPicks(choices); err != nil {
				return err
			}
			if c.closes(len(choices)) {
				if err := c.playDone(); err != nil {
					return err
				}
			}
		}
		c.s.CopyFrom(c.ws)
		c.passed = false
	}
	c.list = nil
	c.settle()
	return nil
}

// relabel names the options the ordinary labels leave alike: the cards of a "choose a card name" ask, and the two sides of a
// card an effect casts.
func (c *Scen) relabel() {
	front, face, faces := c.s.FeatPlayFaceAsk()
	var dredge []dirac.Obj
	if c.d.Sub == dirac.ChGenBranch {
		if dredge = c.s.ScenDredge(uint8(c.pend.Player)); len(dredge) != len(c.pend.Options)-1 {
			dredge = nil
		}
	}
	for i := range c.pend.Options {
		switch o := &c.pend.Options[i]; {
		case c.d.Sub == dirac.ChGenName && i < len(c.Game.acts):
			o.Label = c.nameOf(dirac.CardID(c.Game.acts[i].Mode()))
		case i < len(dredge) && o.Kind == "mode":
			o.Label = "Dredge " + c.nameOf(c.kp.Objs[dredge[i]].Card)
		case o.Kind == "multikick" && !faces:
			o.Label = fmt.Sprintf("Pay replicate or multikicker %d times", o.Amount)
			if o.Amount == 1 {
				o.Label = "Pay replicate or multikicker once"
			}
		case o.Kind == "castface" && faces:
			o.Label = "Cast " + c.nameOf([2]dirac.CardID{front, face}[min(o.Amount, 1)])
		}
	}
}

func (c *Scen) nameOf(id dirac.CardID) string {
	if f := c.face(id); f != nil {
		return f.Name
	}
	return ""
}

// KeepCopied is the answer that leaves a copy's targets as they are, nil when no copy asks for new ones.
func (c *Scen) KeepCopied() []int {
	if c.d.Sub != dirac.SubCopyTarget || c.d.Kind != dirac.DkTarget || c.pend == nil {
		return nil
	}
	at := map[int]int{}
	for i, a := range c.Game.acts {
		if j := c.s.FeatCopyInherited(dirac.TCode(a.Target())); j >= 0 {
			at[j] = i
		}
	}
	var out []int
	for j := 0; len(out) < c.pend.Min; j++ {
		i, ok := at[j]
		if !ok {
			return nil
		}
		out = append(out, i)
	}
	return out
}

// LandsTapped runs f with seat p's lands tapped but one, and puts the position back.
func (c *Scen) LandsTapped(p uint8, but state.ObjID, f func()) {
	held := new(dirac.State)
	held.CopyFrom(&c.s)
	c.StandIn(func(s *dirac.State) { s.ScenTapLands(p, dirac.Obj(c.RefOf(but))) })
	f()
	c.StandIn(func(s *dirac.State) { s.CopyFrom(held) })
}

// HasShroud reports shroud, which the adapter's keyword list leaves out.
func (c *Scen) HasShroud(id state.ObjID) bool {
	r := c.RefOf(id)
	return int(r) < int(c.kp.NObj) && c.s.HasKeyword(dirac.Obj(r), kop.KwShroud)
}

// Reads reports whether the engine keeps track of subtype w in this game: only those a card of the two decks prints or reads.
func (c *Scen) Reads(w string) bool { return slices.Contains(c.tbl.Subtypes, w) }

// PlacesShields reports whether a card of the game can place a shield counter.
func (c *Scen) PlacesShields() bool { return c.s.ScenPlacesShields() }

// Types is an object's type line as the rules engine itself derives it on the battlefield. The adapter's own line, which a
// person's screen shows, leaves some type changes out.
func (c *Scen) Types(id state.ObjID) (words []string, ok bool) {
	r := c.RefOf(id)
	if int(r) >= int(c.kp.NObj) || c.kp.Objs[r].Zone != kop.ZoneBattlefield {
		return nil, false
	}
	ch := &c.kp.Chars[r]
	for _, w := range []struct {
		m kop.TypeMask
		w string
	}{{kop.TArtifact, "Artifact"}, {kop.TBattle, "Battle"}, {kop.TCreature, "Creature"}, {kop.TEnchantment, "Enchantment"}, {kop.TLand, "Land"},
		{kop.TPlaneswalker, "Planeswalker"}, {kop.TKindred, "Kindred"}, {kop.TLegendary, "Legendary"}, {kop.TBasic, "Basic"}, {kop.TAura, "Aura"},
		{kop.TEquipment, "Equipment"}} {
		if kop.TypeMask(ch.Types)&w.m != 0 {
			words = append(words, w.w)
		}
	}
	for i, n := range c.tbl.Subtypes {
		if ch.AllSub || ch.Subs.Has(i) {
			words = append(words, n)
		}
	}
	return words, true
}

// face2 names the second side of a card that o casts, "" when o casts the first.
func (c *Scen) face2(o decision.Option) string {
	switch o.Mode {
	case "adventure_alt", "split_alt", "modal_spell":
		if r := c.RefOf(o.Obj); int(r) < int(c.kp.NObj) {
			if fs := c.tbl.Cards[c.kp.Objs[r].Card].Faces; len(fs) > 1 {
				return c.nameOf(fs[1])
			}
		}
	}
	return ""
}
