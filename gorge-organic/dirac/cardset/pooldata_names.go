package cardset

import (
	"fmt"
	"sort"

	"github.com/adams-shaun/gorge/dirac/kop"
)

// A card that chooses a card name as it enters (ExtChooseName: Kai Winn,
// Faithless Leader) keeps the choice in the permanent's chosen byte as the
// named card's CardID, so every nameable id must fit below the byte's "none"
// value 255 and a nameable card must have one name. A matchup table numbers
// its cards compactly, so that is about its own cards; the pool table
// numbers them by their stable PoolIDs, which a big pool outgrows.

// choosesName reports whether a table card's program opens an as-enters card
// name choice.
func choosesName(cd *kop.CardDef) bool {
	n, _ := choosesNameKind(cd)
	return n
}

// activatesOffBattlefield reports whether a table card has an activated ability
// whose source must be off the battlefield (cycling, channel, a graveyard
// ability). gorge's CantBeActivated reads no zone, so an any-card name forbids
// those too, which the kernel's battlefield-only check (actForbiddenAb) does
// not: a table holding such a card beside an any-card name chooser is refused.
func activatesOffBattlefield(cd *kop.CardDef) bool {
	for _, ab := range cd.Abilities {
		if ab.Kind == kop.AbActivated && ab.ActZone != kop.ZoneNone && ab.ActZone != kop.ZoneBattlefield {
			return true
		}
	}
	return false
}

// namedProhibitionsOnly reports whether every card of t that chooses a name
// reads it only through spell-cost and activation statics the kernel also
// applies off the battlefield: a StatCantActivate keyed on the chosen name
// (CantActNamed) with no other card condition (dirac actForbiddenOff), and
// statics that do not concern activations; each chooser has at least one
// such prohibition. Disruptor Flute, Pithing Needle,
// Sorcerous Spyglass (exp 179). Any other chosen-name reader beside a card
// activated from off the battlefield keeps the refusal.
func namedProhibitionsOnly(t *kop.Table) bool {
	for i := range t.Cards {
		cd := &t.Cards[i]
		if n, _ := choosesNameKind(cd); !n {
			continue
		}
		named := false
		for _, ab := range cd.Abilities {
			if ab.Kind != kop.AbStatic || ab.Static.Kind != kop.StatCantActivate {
				continue
			}
			if ab.Static.A&kop.CantActNamed == 0 || ab.Static.Filter == 0 || t.Filters[ab.Static.Filter] != (kop.Filter{}) {
				return false
			}
			named = true
		}
		if !named {
			return false // a chooser with no named prohibition reads the name some other way
		}
	}
	return true
}

// choosesNameKind is choosesName, and whether the choice is over every card's
// name, lands included (ExtChooseName B = 1 or 2: Sorcerous Spyglass; a
// mid-resolution NameCard's B = 0, the unrestricted ask, Demonic Consultation).
func choosesNameKind(cd *kop.CardDef) (names, anyCard bool) {
	for _, ab := range cd.Abilities {
		for _, in := range ab.Prog {
			if in.Op == kop.OpExt && in.Ext() == kop.ExtChooseName {
				names = true
				anyCard = anyCard || in.B.N == 1 || in.B.N == 2
			}
			if in.Op == kop.OpExt && in.Ext() == kop.ExtNameCard {
				// a mid-resolution card-name choice (gorge effNameCard) keeps
				// its answer in the same chosen byte: the table lists the
				// names it offers and refuses what cannot fit
				names = true
				anyCard = anyCard || in.B.N == 0
			}
		}
	}
	return names, anyCard
}

// nameEntries is the pool entries a card-name choice names: the main cards
// and every face entry a main card's Faces names (a face is a nameable
// name). Tokens name nothing.
func nameEntries(d *PoolData) []int {
	out := make([]int, 0, d.NumCards)
	for i := 0; i < d.NumCards; i++ {
		out = append(out, i)
		for _, f := range d.Defs[i].Faces {
			out = append(out, int(f))
		}
	}
	return out
}

// manyNames reports a card with two names at once off the stack (CR 709.4b, a
// split card, a Room included), which one CardID does not spell: a table
// holding one beside a name chooser is refused.
func manyNames(cd *kop.CardDef) bool {
	return len(cd.Faces) > 0 && (cd.FaceMode == kop.FaceSplit || cd.FaceMode == kop.FaceRoom)
}

// nameableFaces is the CardIDs a card's names are (CR 201.4b-f; gorge
// cards.NameableFace): its own, and the other face's of a double-faced, meld,
// flip, adventurer, omen or preparation card. A prototype face prints the
// card's one name.
func nameableFaces(cd *kop.CardDef, c kop.CardID) []kop.CardID {
	if len(cd.Faces) < 2 || cd.FaceMode == kop.FacePrototype {
		return []kop.CardID{c}
	}
	return cd.Faces[:2]
}

// poolNamesFit reports whether the pool table can hold a card name choice:
// no card with two names at once (manyNames) and every real nonland card's
// PoolID below 255. Face entries are the nameable names of their multi-face
// mains, so they count with them.
func poolNamesFit(d *PoolData, anyCard bool) bool {
	for _, i := range nameEntries(d) {
		if manyNames(&d.Defs[i]) || anyCard && activatesOffBattlefield(&d.Defs[i]) {
			return false
		}
		if (anyCard || d.Defs[i].Types&kop.TLand == 0) && d.PoolID[i] >= 255 {
			return false
		}
	}
	return true
}

// nameInertCards marks the cards that choose a card name when the pool table
// cannot hold the choice (poolNamesFit): Pool plays them as inert fallbacks,
// and the Set says so (Inert), as it does for a card it does not lower. A
// face entry counts with its main card (nameEntries). nil when no card needs
// it.
func nameInertCards(d *PoolData) []bool {
	var out []bool
	var fit [2]int8 // by anyCard: -1 unmeasured, 0 no, 1 yes
	fit = [2]int8{-1, -1}
	for _, i := range nameEntries(d) {
		names, anyCard := choosesNameKind(&d.Defs[i])
		if !names {
			continue
		}
		f := 0
		if anyCard {
			f = 1
		}
		if fit[f] < 0 {
			fit[f] = 0
			if poolNamesFit(d, anyCard) {
				fit[f] = 1
			}
		}
		if fit[f] == 0 {
			if out == nil {
				out = make([]bool, d.NumIDs)
			}
			out[i] = true
		}
	}
	return out
}

// nameChoices fills Table.NameCards when a card of the table chooses a card
// name as it enters: the real nonland cards of the table (a matchup's cards,
// or the whole pool for the pool table), ascending by CardID. gorge lists the
// same cards' names sorted; the lockstep compares the two as sets. Each face of
// a double-faced, adventurer, omen or preparation card is a name of its own,
// judged by that face (nameableFaces): an object's CardID is its current
// face's, so the chosen CardID names the face. A matchup
// holding a split card or a Room (manyNames) or a nameable CardID of 255 or more beside a name
// chooser is refused, as roomNameGuard refuses a Room beside a name reader,
// with an InteractionRefusal of reason "namechoice" (kfuzz counts it as a
// refused pair: either card plays without the other); the pool table instead plays the chooser inert when it cannot fit
// (nameInertCards), so it never reaches here with one.
func (s dataSet) nameChoices(t *kop.Table, pool []int, id map[int]kop.CardID) error {
	chooses, anyCard := false, false
	for i := range t.Cards {
		n, a := choosesNameKind(&t.Cards[i])
		chooses, anyCard = chooses || n, anyCard || a
	}
	if !chooses {
		return nil
	}
	for _, i := range pool {
		if i >= s.d.NumCards {
			continue // a token has no name a player may choose
		}
		c := id[i]
		if cd := &t.Cards[c]; manyNames(cd) {
			return nameChoiceRefusal(t, cd.Name, "a nameable card has two names at once")
		}
		for _, c := range nameableFaces(&t.Cards[c], c) {
			cd := &t.Cards[c]
			if anyCard && activatesOffBattlefield(cd) && !namedProhibitionsOnly(t) {
				return nameChoiceRefusal(t, cd.Name, "an any-card name forbids an ability activated from off the battlefield, which the kernel does not model")
			}
			if c >= 255 && (anyCard || cd.Types&kop.TLand == 0) {
				return nameChoiceRefusal(t, cd.Name, fmt.Sprintf("a nameable card has CardID %d, past the chosen byte", c))
			}
			if anyCard {
				t.NameCardsAny = append(t.NameCardsAny, c)
			}
			if cd.Types&kop.TLand == 0 {
				t.NameCards = append(t.NameCards, c)
			}
		}
	}
	sort.Slice(t.NameCards, func(a, b int) bool { return t.NameCards[a] < t.NameCards[b] })
	sort.Slice(t.NameCardsAny, func(a, b int) bool { return t.NameCardsAny[a] < t.NameCardsAny[b] })
	return nil
}

// nameChoiceRefusal is nameChoices' refusal of t: its name choosers beside the
// nameable card named, which cannot share a table with them.
func nameChoiceRefusal(t *kop.Table, named, why string) error {
	var cards []string
	for i := range t.Cards {
		if choosesName(&t.Cards[i]) && t.Cards[i].Name != named {
			cards = append(cards, t.Cards[i].Name)
		}
	}
	return &InteractionRefusal{Reason: "namechoice", Why: why, Cards: append(cards, named)}
}
