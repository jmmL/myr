package adapter

import (
	"regexp"
	"slices"
	"strconv"
	"strings"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/canon"
	"github.com/adams-shaun/gorge/engine/cards"
	"github.com/adams-shaun/gorge/engine/decision"
	"github.com/adams-shaun/gorge/engine/effects"
	"github.com/adams-shaun/gorge/engine/rules/cost"
)

// This file words the asks the kernel poses without any text. Display only: an
// answer names an option by its index, never by these words.

// payTheCost is what effects.UnlessPayPhrase says of a cost it cannot word.
const payTheCost = "Pay the cost"

// chosenEnergy is an energy payment of a number the ability's controller chose.
var chosenEnergy = regexp.MustCompile(`PayEnergy<[A-Z]+>`)

// plainSpecs are the object words a cost phrase says in full. Any other filter
// ("Hand", "Random", "Card.nonLand") would lose what it asks for.
var plainSpecs = []string{"Card", "Creature", "Land", "Artifact", "Enchantment", "Permanent", "Planeswalker", "Token", "You"}

// costPart is one bracketed part of a script cost, its count, filter and description.
var costPart = regexp.MustCompile(`\w+<([^/>]+)(?:/([^/>]*))?(?:/([^>]*))?>`)

// wordable reports whether a phrase can say all that cost c asks for: no filter it
// would drop, no script variable it would price as a number.
func wordable(c string) bool {
	for _, m := range costPart.FindAllStringSubmatch(c, -1) {
		if m[2] != "" && m[3] == "" && !slices.Contains(plainSpecs, m[2]) {
			return false
		}
	}
	for _, f := range strings.Fields(costPart.ReplaceAllString(c, "")) {
		if f != "Mandatory" && strings.Trim(f, "0123456789WUBRGCSXPTQ/{}") != "" {
			return false
		}
	}
	return true
}

// costWords is a script cost as an order to the player: "Pay 2 energy",
// "Discard a card". A cost it cannot say in full stays "Pay the cost": the ability's
// own text is shown with the ask, and a vague label is better than a false one.
func costWords(c string) string {
	c = strings.TrimSpace(c)
	switch {
	case c == "Discard<1/Hand>":
		return "Discard your hand"
	case c == "Sac<1/CARDNAME>":
		return "Sacrifice this permanent"
	case chosenEnergy.MatchString(c):
		return "Pay that much energy"
	case !wordable(c):
		return payTheCost
	}
	if m := manaPips(c); m != "" {
		return "Pay " + m
	}
	p := effects.UnlessPayPhrase(c)
	if p == payTheCost {
		if p = cost.CapitaliseFirst(cost.CostPhrase(cost.ParseCost(c))); p == "" {
			return payTheCost
		}
	}
	return withArticle(oneOf(p))
}

// manaPips is a cost of mana alone in the symbols the client draws: "1 G" is "{1}{G}".
func manaPips(c string) string {
	var b strings.Builder
	for _, f := range strings.Fields(c) {
		f = strings.Trim(f, "{}")
		if _, err := strconv.Atoi(f); err != nil && (len(f) != 1 || !strings.Contains("WUBRGCSX", f)) {
			return ""
		}
		b.WriteString("{" + f + "}")
	}
	return b.String()
}

// bareObject is an order whose object has no article: "Sacrifice nonland permanent".
var bareObject = regexp.MustCompile(`^(Discard|Sacrifice|Exile) ([a-z]+)( |$)`)

func withArticle(p string) string {
	m := bareObject.FindStringSubmatch(p)
	if m == nil || slices.Contains([]string{"a", "an", "another", "this", "your", "the", "two", "three", "four", "five", "any"}, m[2]) {
		return p
	}
	article := "a "
	if strings.ContainsRune("aeiou", rune(m[2][0])) {
		article = "an "
	}
	return m[1] + " " + article + p[len(m[1])+1:]
}

// oneObject is a count of one in front of a noun: "Discard 1 card".
var oneObject = regexp.MustCompile(`^((?:Discard|Sacrifice|Exile|Draw|Return|Tap) )1 ([a-z])`)

// oneOf words a cost's count of one as an article: "Discard a card".
func oneOf(p string) string {
	m := oneObject.FindStringSubmatchIndex(p)
	if m == nil {
		return p
	}
	article := "a "
	if strings.ContainsRune("aeiou", rune(p[m[4]])) {
		article = "an "
	}
	return p[:m[3]] + article + p[m[4]:]
}

// declineWords is the option that turns the payment pay down.
func declineWords(pay string) string {
	if strings.HasPrefix(pay, "Pay ") {
		return "Don't pay"
	}
	return "Don't"
}

// lowerFirst puts an imperative inside a sentence.
func lowerFirst(s string) string {
	if s == "" {
		return s
	}
	return strings.ToLower(s[:1]) + s[1:]
}

// triggerCost is the cost the resolving ability itself asks for ("you may pay
// {E}{E}. When you do, ..."), as costWords says it.
func (g *Game) triggerCost() string {
	if top := int(g.kp.NStack) - 1; top >= 0 {
		e := &g.kp.Stack[top]
		sa := g.stackSA(e)
		if sa == latentSA {
			sa = onlySA(g.face(e.Card), "", "Cost") // a Saga's chapter
		}
		for ; sa != nil; sa = sa.Sub {
			for _, c := range []string{sa.Params["Cost"], effects.ActivationOf(sa).UnlessCost} {
				if c = strings.TrimSpace(c); c != "" {
					return costWords(c)
				}
			}
		}
	}
	return payTheCost
}

// entryCost is the payment a permanent asks for as it enters ("you may pay 3 life.
// If you don't, it enters tapped"), with the replacement's own text.
func (g *Game) entryCost() (prompt, pay string, ok bool) {
	src := g.s.FeatEnterSource()
	if int(src) >= int(g.kp.NObj) {
		return "", "", false
	}
	gc := g.card(g.kp.Objs[src].Card)
	if gc == nil {
		return "", "", false
	}
	// The kernel's card names the front face until the land is on the battlefield.
	faces := slices.Clone(gc.Faces)
	if f := g.face(g.kp.Objs[src].Card); f != nil {
		faces = append([]*cards.Face{f}, faces...)
	}
	for _, f := range faces {
		for i := range f.Repls {
			for sa := f.Repls[i].With; sa != nil; sa = sa.Sub {
				if c := effects.ActivationOf(sa).UnlessCost; c != "" {
					return named(f.Repls[i].ParamStr(cards.PKDescription), f.Name), costWords(c), true
				}
			}
		}
	}
	return "", "", false
}

// onlyChoice is face f's one modal ability of kind api, or nil: how a "when you do,
// choose one" or an "as this enters, it becomes your choice of" is found, neither of
// which is the ability the stack names.
func onlyChoice(f *cards.Face, api string) *cards.SA {
	return onlySA(f, api, "Choices")
}

// onlySA is face f's one ability of kind api (any, if api is "") that carries param, or nil when it has
// none or several.
func onlySA(f *cards.Face, api, param string) *cards.SA {
	if f == nil {
		return nil
	}
	var found *cards.SA
	for name, body := range f.SVars {
		if !strings.Contains(body, "$ "+api) || !strings.Contains(body, param+"$") {
			continue
		}
		if sa := cards.ResolveSVar(f.SVars, name); sa != nil && (api == "" || sa.API == api) {
			if found != nil {
				return nil
			}
			found = sa
		}
	}
	return found
}

// expandAbility puts a modal ability's modes where the script leaves the word
// ABILITY ("When you do, ABILITY").
func expandAbility(f *cards.Face, text string) string {
	if f == nil || !strings.Contains(text, "ABILITY") {
		return text
	}
	sa := onlyChoice(f, "Charm")
	if sa == nil {
		return strings.ReplaceAll(text, "ABILITY", "choose a mode")
	}
	var modes []string
	for _, name := range strings.Split(sa.Params["Choices"], ",") {
		name = strings.TrimSpace(name)
		modes = append(modes, strings.TrimSuffix(effects.CharmModeLabel(cards.ResolveSVar(f.SVars, name), name), "."))
	}
	text = strings.ReplaceAll(text, "ABILITY", howMany(sa, len(modes))+" — "+strings.Join(modes, "; or ")+".")
	return doubleStop.Replace(text)
}

// doubleStop takes out the full stop after a mode that already ends in one, as
// reminder text does, or before the script's own.
var doubleStop = strings.NewReplacer(".).", ".)", ".;", ";", "..", ".")

// kickedCount is a number of modes with a condition, its plain case last:
// "Count$Kicked.2.1".
var kickedCount = regexp.MustCompile(`^Count\$.*\.\d+\.(\d+)$`)

var countWords = []string{"", "one", "two", "three", "four", "five"}

// howMany is a modal ability's own "choose one", "choose one or both", with what the
// script adds to it. A number that is not known here is left out: the modes follow.
func howMany(sa *cards.SA, modes int) string {
	num, least := strings.TrimSpace(sa.Params["CharmNum"]), strings.TrimSpace(sa.Params["MinCharmNum"])
	more := strings.TrimSuffix(strings.TrimSpace(sa.Params["AdditionalDescription"]), ".")
	if num == "" {
		num = "1"
	}
	if m := kickedCount.FindStringSubmatch(num); m != nil && more != "" {
		num, least = m[1], ""
	} else if strings.HasPrefix(more, "or more") {
		num, least = least, ""
	}
	if least == "" {
		least = num
	}
	hi, errHi := strconv.Atoi(num)
	lo, errLo := strconv.Atoi(least)
	how := "choose"
	switch {
	case errHi != nil || errLo != nil || hi < 1 || hi >= len(countWords) || lo > hi:
	case lo == hi:
		how += " " + countWords[hi]
	case lo == 0:
		how += " up to " + countWords[hi]
	case lo == 1 && hi == 2 && modes == 2:
		how += " one or both"
	case lo == 1 && hi == modes:
		how += " one or more"
	default:
		how += " " + countWords[lo] + " to " + countWords[hi]
	}
	switch {
	case more == "":
		return how
	case more[0] == '.':
		return how + more
	case more[0] >= 'A' && more[0] <= 'Z':
		return how + ". " + more
	}
	return how + " " + more
}

// named puts the card's name where a script leaves CARDNAME, and its short name where
// it leaves NICKNAME: "Breya" of "Breya, Etherium Shaper", as the view does.
func named(text, name string) string {
	short, _, _ := strings.Cut(name, " ")
	return strings.NewReplacer("CARDNAME", name, "NICKNAME", strings.TrimRight(short, ",")).Replace(text)
}

// bareAsks is the question of a pick whose options say only which card or player.
var bareAsks = map[string]string{
	"card":         "Choose a card",
	"color":        "Choose a color",
	"clone":        "Choose what to copy",
	"convoke":      "Tap creatures to help pay",
	"counter_pick": "Choose what gets the counters",
	"dig":          "Choose a card to take",
	"altaddcost":   "Choose the additional cost",
	"divide":       "Choose how to divide it",
	"exert":        "Exert this attacker?",
	"enchant":      "Choose what to enchant",
	"exilecost":    "Exile cards to pay the cost",
	"hand_move":    "Choose a card from your hand",
	"hidden_pick":  "Choose a card",
	"keep":         "Choose which one to keep",
	"kicker":       "Pay the kicker cost?",
	"castface":     "Choose how to cast it",
	"multikick":    "Choose how many times to kick it",
	"number":       "Choose a number",
	"permanent":    "Choose a permanent",
	"pile-a":       "Choose a pile",
	"proliferate":  "Proliferate: choose permanents and players",
	"returncost":   "Return a permanent to pay the cost",
	"search":       "Choose a card to find",
	"tapcost":      "Tap a permanent to pay the cost",
	"twopiles":     "Choose the cards for the face-down pile",
	"type":         "Choose a creature type",
	"x":            "Choose a value for X",
	"primary":      "Put it on the top or the bottom of the library?",
	"yes":          "Do this?",
	"no":           "Do this?",
	"zone":         "Choose where to search",
	"mana":         "Choose a color of mana",
}

// barePrompt is the question of a KChoose the kernel poses with no words.
func (g *Game) barePrompt(d *decision.Decision) string {
	if len(d.Options) == 0 {
		return "Choose"
	}
	switch g.d.Sub {
	case dirac.ChGenDivide, dirac.ChCastDivide:
		return bareAsks["divide"]
	case dirac.ChGenEnterDefender:
		return "Choose what it attacks"
	case dirac.ChKsrTarget:
		return "Choose new target" // the page knows a redirect by these words
	case dirac.ChDrawUpto:
		return "Draw up to " + strconv.Itoa(len(d.Options)) + " card(s)?"
	}
	kind := d.Options[0].Kind
	switch kind {
	case "trigger_cost_pay":
		return g.triggerCost() + "?"
	case "trigger_cost_decline":
		return "You can't " + lowerFirst(g.triggerCost()) // an unpayable cost leaves only this option
	case "opening_yes", "opening_no":
		return "Begin the game with " + g.cardName(g.RefOf(d.Options[0].Obj)) + " on the battlefield?"
	case "number":
		// Forge's ListTitle$ names the number: "amount of energy to pay"
		if sa := g.resolvingSA("ChooseNumber"); sa != nil {
			if t := strings.TrimSpace(sa.Params["ListTitle"]); t != "" {
				return "Choose the " + t
			}
		}
	}
	if p, ok := bareAsks[kind]; ok {
		return p
	}
	return "Choose"
}

// bareLabel words a pick whose kernel option carries no text of its own; "" leaves
// the card's name or the option's kind.
func (g *Game) bareLabel(o *decision.Option, x dirac.Action, c canon.Canon) string {
	switch o.Kind {
	case "trigger_cost_pay":
		return g.triggerCost()
	case "trigger_cost_decline":
		if g.d.N == 1 {
			return "Continue" // it cannot be paid: there is nothing to turn down
		}
		return declineWords(g.triggerCost())
	case "exert":
		if o.Obj == 0 {
			return "Don't exert"
		}
		return "Exert " + g.cardName(c.Src())
	case "clone":
		if x.Mode() == 1 {
			return "Copy nothing" // it enters as itself
		}
	case "opening_yes":
		return "Yes"
	case "opening_no":
		return "No"
	case "yes":
		if o.Obj == 0 {
			return "Yes"
		}
	case "no":
		if o.Obj == 0 {
			return "No"
		}
	case "pile-a":
		return "First pile"
	case "pile-b":
		return "Second pile"
	case "primary":
		return "Top"
	case "bottom":
		if o.Obj == 0 {
			return "Bottom"
		}
	case "zone":
		sa := g.resolvingSA("ChangeZone")
		if top := int(g.kp.NStack) - 1; sa == nil && top >= 0 {
			sa = onlySA(g.face(g.kp.Stack[top].Card), "ChangeZone", "OriginAlternative") // a Saga's chapter
		}
		if sa != nil {
			zones := strings.Split(sa.Params["Origin"]+","+sa.Params["OriginAlternative"], ",")
			if m := int(c.Mode()); m < len(zones) && zones[m] != "" {
				return "Search the " + strings.ToLower(strings.TrimSpace(zones[m]))
			}
		}
	case "type":
		return typeName(int(x.Target())<<8 | int(x.Mode()))
	case "proliferate":
		if o.Obj == 0 && int(o.Player) < len(g.board.g.Players) {
			return g.board.g.SeatFacingName(o.Player)
		}
	}
	return ""
}

// typeName is the type a ChGenType option names: its place in the creature-type
// vocabulary, or a hash of the word for a land, basic land or card type.
func typeName(v int) string {
	if words := effects.CreatureTypeWordList(); v < len(words) {
		return words[v]
	}
	for _, cat := range []string{"Land", "Card"} {
		for _, w := range effects.TypeChoiceLabels(cat, "", "") {
			if int(canon.NameValue(w)) == v {
				return w
			}
		}
	}
	return ""
}
