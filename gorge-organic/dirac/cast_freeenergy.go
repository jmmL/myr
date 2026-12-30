package dirac

// A Play whose PlayCost$ is PayEnergy<ConvertedManaCost> (Amped Raptor: "you
// may cast that card by paying an amount of {E} equal to its mana value
// rather than paying its mana cost"). gorge's beginPlay prices the token for
// the chosen card (pricePlayCost: the face's mana value, an {X} as 0),
// declines a YES its energy cannot cover (pay.NonManaCastable, a Note, the
// card left in exile), and otherwise begins the ordinary cast with that cost
// in place of the mana cost: additional costs and cost modifiers ride as on
// any cast (CR 118.9, 601.2f), and the energy goes at the payment (CR 601.2h).
// The kernel begins the pick as a free cast (mana cost replaced by nothing,
// the same rides) whose payment also takes the energy (the builder's
// payEnergy, paid in cast.go's finish beside a may-play's energy alternative).
// The pick is refused, and the card left in exile, by freeWays (cast_freeface.go).
