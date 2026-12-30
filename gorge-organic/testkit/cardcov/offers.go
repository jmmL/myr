package cardcov

import (
	"fmt"
	"sort"
	"strings"

	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/effects"
)

// Offer keys name the options a card's Forge script says the engine must
// offer its controller at some point: the card's own spec, read off the
// compiled script, against which a lockstep run counts what was actually
// offered and chosen (dirac/oracle's offer counters, exp 281). They are a key
// space of their own, apart from Keys (abilities used) and the branch keys
// (choices taken), so neither of those inventories moves.
//
// Key forms:
//
//	cast              the front face cast as a spell (Mode "")
//	cast/<mode>       a cast through a printed alternative or additional cost,
//	                  or a face route: gorge's decision.Option.Mode word
//	                  (kicked, flashback, evoked, modal_spell, adventure_alt, ...)
//	land, land/f1     the front face played as a land; an MDFC's back land face
//	f<f>/a<i>[@zone]  activated ability i of face f (mana abilities excluded: the
//	                  harness pays mana itself); @hand, @graveyard, @exile when
//	                  its ActivationZone$ is not the battlefield (cycling, channel)
//	<k>/m<j>          mode j (Choices$ order) of the modal spell or ability k
//	                  ("f<f>/s" for a face's Charm spell, an ability key otherwise)
//	f<f>/t<i>/opt     the yes/no of optional trigger i of face f
//	f<f>/s/x0, /x+    an {X} announcement offering 0, or a positive X
//
// Not yet covered (reported as gaps in exp 281): "no target" for TargetMin$ 0,
// per-target kinds, and abilities a card grants or gains.

// OfferSlot is one owed offer key with a human label.
type OfferSlot struct {
	Key  string
	Desc string
}

// castModeOfKeyword maps a printed keyword that adds a cast to the
// decision.Option.Mode word gorge offers that cast under. A keyword absent
// here owes no cast key (its cast is a special action or an ability, or the
// corpus has no offer of its own for it).
var castModeOfKeyword = map[string]string{
	"Kicker": "kicked", "Multikicker": "multikicked", "Flashback": "flashback",
	"Evoke": "evoked", "Dash": "dashed", "Overload": "overloaded", "Warp": "warped",
	"Impending": "impended", "Madness": "madness", "Bestow": "bestowed", "Blitz": "blitzed",
	"Prowl": "prowled", "Freerunning": "freerun", "Awaken": "awakened", "Spectacle": "spectacle",
	"Escape": "escape", "Buyback": "buyback", "Surge": "surged", "Miracle": "miracle",
	"Retrace": "retrace", "Jump-start": "jumpstart", "Emerge": "emerged", "Entwine": "entwined",
	"Mayhem": "mayhem", "Harmonize": "harmonize", "Suspend": "suspend", "Disturb": "disturb",
	"Prototype": "prototype", "Offspring": "offspring", "Squad": "squadded",
	"Replicate": "replicated", "Conspire": "conspired", "Casualty": "casualty",
	"Mutate": "mutated", "Aftermath": "aftermath", "Fuse": "fuse",
}

// CastOfferKey is the offer key of a "cast" option whose Mode is mode. The
// per-part kicks of an and/or Kicker ("kicked_a", "kicked_both" ...) all count
// as "cast/kicked".
func CastOfferKey(mode string) string {
	switch {
	case mode == "":
		return "cast"
	case strings.HasPrefix(mode, "kicked"):
		return "cast/kicked"
	}
	return "cast/" + mode
}

// LandOfferKey is the offer key of a land play whose Mode is mode.
func LandOfferKey(mode string) string {
	if mode == "modal_land" {
		return "land/f1"
	}
	return "land"
}

// AbilityOfferKey is the offer key of inventory slot key k with ability sa:
// k, plus "@<zone>" when sa's ActivationZone$ is not the battlefield.
func AbilityOfferKey(k string, sa *cards.SA) string {
	if sa == nil {
		return k
	}
	z := strings.ToLower(strings.TrimSpace(sa.Params["ActivationZone"]))
	if z == "" || z == "battlefield" {
		return k
	}
	return k + "@" + z
}

// OfferInventory is c's owed offer keys, sorted by key.
func OfferInventory(c *cards.Card) []OfferSlot {
	var out []OfferSlot
	seen := map[string]bool{}
	owe := func(k, d string) {
		if !seen[k] {
			seen[k] = true
			out = append(out, OfferSlot{Key: k, Desc: d})
		}
	}
	for fi, f := range c.Faces {
		if f == nil {
			continue
		}
		// a face is cast as a spell unless it is a land: a permanent card
		// has no SP ability of its own, so "has a spell ability" would miss it
		spell := !f.IsLand()
		switch {
		case fi == 0 && f.IsLand():
			owe("land", "play "+f.Name)
		case fi == 0:
			owe("cast", "cast "+f.Name)
		case fi == 1 && strings.EqualFold(c.AlternateMode, "Modal") && f.IsLand():
			owe("land/f1", "play back face "+f.Name)
		case fi == 1 && spell:
			switch strings.ToLower(c.AlternateMode) {
			case "modal":
				owe("cast/modal_spell", "cast back face "+f.Name)
			case "adventure":
				owe("cast/adventure_alt", "cast adventure "+f.Name)
			case "split":
				owe("cast/split_alt", "cast half "+f.Name)
			}
		}
		if spell && (fi == 0 || c.AlternateMode != "DoubleFaced") && strings.Contains(f.ManaCost, "X") {
			k := fmt.Sprintf("f%d/s", fi)
			owe(k+"/x0", "X = 0")
			owe(k+"/x+", "X > 0")
		}
		for _, kw := range f.Keywords {
			name, _, _ := strings.Cut(kw, ":")
			if m, ok := castModeOfKeyword[strings.TrimSpace(name)]; ok {
				owe(CastOfferKey(m), "cast with "+strings.TrimSpace(name))
			}
		}
		for i, t := range f.Triggers {
			if t.Effect == nil || bookkeepingTrigger(t) || t.ParamStr(cards.PKOptionalDecider) == "" {
				continue
			}
			owe(fmt.Sprintf("f%d/t%d/opt", fi, i), "optional "+t.Mode)
		}
	}
	for _, s := range Inventory(c) {
		if s.Mana || !strings.Contains(s.Key, "/a") {
			continue
		}
		owe(AbilityOfferKey(s.Key, s.SA), s.Desc)
	}
	for _, m := range modeSlots(c) {
		for j, l := range m.labels {
			owe(m.modeKey(j), l)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Key < out[j].Key })
	return out
}

// OfferKeys is OfferInventory's keys.
func OfferKeys(c *cards.Card) []string {
	inv := OfferInventory(c)
	out := make([]string, len(inv))
	for i, s := range inv {
		out[i] = s.Key
	}
	return out
}

// OfferRef is what one compiled ability pointer of a deck card is, for the
// offer counters: the card it belongs to, its inventory key ("f<f>/a<i>",
// "f<f>/t<i>" or "f<f>/s" for a face's spell ability) and, for a Charm, its
// modes' Choices$ names in order.
type OfferRef struct {
	Card  string
	Key   string
	Modes []string
	Opt   bool // an optional trigger (its Effect)
}

// OfferIndex maps every compiled ability pointer of the decks' cards (spell
// abilities, activated abilities, trigger effects) to what it is. A pointer
// two cards share (a shared compiled body) maps to every owner.
func OfferIndex(decks [][]*cards.Card) map[*cards.SA][]OfferRef {
	out := map[*cards.SA][]OfferRef{}
	seenCard := map[string]bool{}
	for _, d := range decks {
		for _, c := range d {
			if c == nil || len(c.Faces) == 0 || c.Faces[0] == nil {
				continue
			}
			n := cardName(c)
			if seenCard[n] {
				continue
			}
			seenCard[n] = true
			add := func(sa *cards.SA, key string, opt bool) {
				if sa == nil {
					return
				}
				r := OfferRef{Card: n, Key: key, Opt: opt}
				if sa.API == "Charm" {
					r.Modes = append([]string(nil), effects.CharmOf(sa).Modes...)
				}
				out[sa] = append(out[sa], r)
			}
			for fi, f := range c.Faces {
				if f == nil {
					continue
				}
				add(f.SpellAbility(), fmt.Sprintf("f%d/s", fi), false)
				for i, t := range f.Triggers {
					if t.Effect == nil || bookkeepingTrigger(t) {
						continue
					}
					add(t.Effect, fmt.Sprintf("f%d/t%d", fi, i), t.ParamStr(cards.PKOptionalDecider) != "")
				}
			}
			for _, s := range Inventory(c) {
				if strings.Contains(s.Key, "/a") {
					add(s.SA, AbilityOfferKey(s.Key, s.SA), false)
				}
			}
		}
	}
	return out
}

// OptionalTriggerKeys is c's optional-trigger offer keys ("f<f>/t<i>/opt").
func OptionalTriggerKeys(c *cards.Card) []string {
	var out []string
	for _, k := range OfferKeys(c) {
		if strings.HasSuffix(k, "/opt") {
			out = append(out, k)
		}
	}
	return out
}
