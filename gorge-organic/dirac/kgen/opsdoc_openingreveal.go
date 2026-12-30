package kgen

func init() {
	opsCardFields = append(opsCardFields, opsDoc{"card:LeylineReveal", "CardDef.LeylineAb", "The Leyline ask's reveal form (CR 103.6, 603.7; gorge rules/opening_hand.go registerOpeningEffectTriggers): a MayEffectFromOpeningHand whose action reveals the card and makes an Effect with one one-off trigger of its owner's upkeep. A yes leaves the card in hand and registers the latent body LeylineAb-1 for that player's first upkeep. Kernel zone_openingreveal.go. Devourer of Destiny."})
}
