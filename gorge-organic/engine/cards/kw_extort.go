// Keyword expansion split out of keywords.go so that tickets touching
// different keywords stop colliding on one file. Each expander is
// registered by head; a duplicate head panics (registerKeyword).

package cards

func kwExtort(f *Face, i int, k, head, param string, has func(kind, line string) bool) {
	// CR 702.101: "Whenever you cast a spell, you may pay {W/B}. If you
	// do, each opponent loses 1 life and you gain that much life." A
	// SpellCast trigger on the controller whose own Cost$ is the {W/B}: the
	// triggered-cost window asks, funds and charges it as the trigger
	// resolves (mana abilities included, CR 605.3a), and the drain runs on a
	// pay.
	f.addKeywordTrigger(head, k, "Mode$ SpellCast | ValidActivatingPlayer$ You | TriggerZones$ Battlefield | TriggerDescription$ Extort",
		"AB$ Extort | Cost$ WB", has)
}

func init() { registerKeyword(kwExtort, "Extort") }
