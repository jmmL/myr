package oracle

import (
	"path/filepath"
	"slices"
	"testing"

	"github.com/adams-shaun/gorge/dirac"
	"github.com/adams-shaun/gorge/dirac/cardset"
)

// TestMH3MismatchMutations: each recording of exp 299 (testdata/repro, pool
// "custom", replayed clean by the glob) pins its own fix: with that fix's
// switch thrown the kernel leaves gorge again.
func TestMH3MismatchMutations(t *testing.T) {
	if isolate(t) {
		return
	}
	runReproMutations(t, []reproMutation{
		{"emrakul_protection_from_spells_graveyard_ability", &dirac.DebugProtSpellAnyCard, ""},
		{"corrupted_shapeshifter_defender_returns", &dirac.DebugLayer6CopyKw, "Archetype of Courage"},
		{"springheart_nantuko_host_sacrificed_for_payment", &dirac.DebugAttachedNoLinger, ""},
		{"fangs_overload_paid_by_every_target", &dirac.DebugOverloadWitnessTarget, ""},
		{"tricksters_elk_bestow_on_freed_hydra", &dirac.DebugFreedHostUnsettled, ""},
		{"exalted_counter_after_loss_restamps", &dirac.DebugExaltedRestampSkip, ""},
	})
}

// TestCollectiveResistanceSacrificesItsTarget: the cast is paid by its plan, and
// since a window pays an owed colour before generic mana (CR 601.2g) also by the
// manual window it takes with the switch on, which used to spend the {G} dual for
// {W} and reverse the cast. Either way the game follows gorge's to its end.
func TestCollectiveResistanceSacrificesItsTarget(t *testing.T) {
	if isolate(t) {
		return
	}
	defer func() { dirac.DebugModeCostWindow = false }()
	for _, off := range []bool{false, true} {
		dirac.DebugModeCostWindow = off
		r, err := ReadRepro(filepath.Join("testdata", "repro", "collective_resistance_sacrifices_its_target.repro.json"))
		if err != nil {
			t.Fatal(err)
		}
		if res := replayServedValue(t, synthReg(t), cardset.Raw(printedDelveSet(t, r.Cards)), r); res.Div != nil {
			t.Fatalf("manual window %v: %v", off, res.Div)
		}
	}
}

// TestMH3PaymentMutations: the same for the faults the MH3 special
// guests showed (Dismember's {B/P} pips, Solitude's exiled creature's power),
// Solar Transformer's energy colour and the order of triggers a payment queues.
func TestMH3PaymentMutations(t *testing.T) {
	if isolate(t) {
		return
	}
	runReproMutations(t, []reproMutation{
		{"dismember_convoked_from_exile_paid_with_life", &dirac.DebugPhyPoolNoLife, ""},
		{"dismember_energy_source_window_short", &dirac.DebugPhyWindowPlainReach, ""},
		{"dismember_improvise_declined_replans", &dirac.DebugPhyImproviseWindow, ""},
		{"solitude_exiled_creature_counted_power", &dirac.DebugTriggerTgtPrinted, ""},
		{"azlask_paid_past_two_queued_triggers", &dirac.DebugSettleOrderPicks, ""},
		{"convoked_spell_energy_colour_keeps_targets", &dirac.DebugNoEnergyUnit, ""},
	})
}

// TestMH3LastCardsMutations: the same for the faults the last sixteen MH3 cards
// showed.
func TestMH3LastCardsMutations(t *testing.T) {
	if isolate(t) {
		return
	}
	runReproMutations(t, []reproMutation{
		{"noted_players_read_by_the_next_effect", &dirac.DebugNoteNobody, ""},
		{"library_cast_payment_moves_the_library_top", &dirac.DebugLibFloatStrandsOff, ""},
		{"bestow_detach_waits_for_the_legend_choice", &dirac.DebugBestowDetachEarly, ""},
		{"ulalek_paid_by_spawn_past_the_witness_waits", &dirac.DebugWitnessFourWaits, ""},
		{"ulalek_paid_by_five_lands_beside_the_spawn", &dirac.DebugWitnessFourWaits, ""},
		{"emerge_cast_paid_by_a_granted_mana_ability", &dirac.DebugEmergeGrantPrefixOff, ""},
		{"emerge_paid_by_spawn_past_the_witness_waits", &dirac.DebugWitnessFourWaits, ""},
		{"exalted_counter_trigger_listed_before_battle_cry", &dirac.DebugExaltCtrLast, ""},
		{"library_cast_floats_restricted_mana", &dirac.DebugLibFloatPlainOnly, ""},
		{"victimize_returns_a_shapeshifter_tapped", &dirac.DebugEntryTapShown, ""},
		{"satya_token_of_a_copy_mana_value", &dirac.DebugCopyMVPrinted, ""},
		{"library_x_cast_payment_moves_the_library_top", &dirac.DebugLibFloatStrandsOff, ""},
		{"krrik_life_pays_a_planned_emerge", &dirac.DebugPhyPoolNoLife, ""},
		{"krrik_life_pays_an_emerge_from_the_pool", &dirac.DebugPhyPoolNoLife, ""},
		{"krrik_emerge_payment_is_not_planned_again", &dirac.DebugPhyWitnessWhole, ""},
		{"krrik_life_and_pain_for_a_graveyard_ability", &dirac.DebugPhyGraveShared, ""},
		{"x_cast_under_a_late_convoke_pays_through_the_window", &dirac.DebugLateConvokeX, ""},
		{"apprentice_and_nightblade_listed_as_they_entered", &dirac.DebugDiesBeforeLeaves, ""},
	})
}

// TestInstantWitnessWaitsReplay replays Kozilek's Command paid by Eldrazi Spawns
// whose triggers outnumber the four waits a witness had when it was recorded. A
// witness now waits for two more per source, so the game no longer tells an
// instant from a sorcery-speed cast: nothing pins DebugInstantWitnessWaits.
func TestInstantWitnessWaitsReplay(t *testing.T) {
	r, err := ReadRepro(filepath.Join("testdata", "repro", "kozileks_command_paid_past_the_witness_waits.repro.json"))
	if err != nil {
		t.Fatal(err)
	}
	if res := replayServedValue(t, synthReg(t), cardset.Raw(printedDelveSet(t, r.Cards)), r); res.Div != nil {
		t.Error(res.Div)
	}
}

// TestMH3GroupBMutations: the same for the cards of the second MH3 group
// (K'rrik, Six, Phyrexian Tower, Abstruse Appropriation) and the payments
// their games reached.
func TestMH3GroupBMutations(t *testing.T) {
	if isolate(t) {
		return
	}
	runReproMutations(t, []reproMutation{
		{"krrik_life_and_a_painful_land_share_one_life_total", &dirac.DebugPhyPainApart, ""},
		{"krrik_pays_life_for_black_pips", &dirac.DebugNoPayLifeBlack, ""},
		{"phyrexian_pips_life_cannot_pay_are_mana", &dirac.DebugPhyWitnessWhole, ""},
		{"phyrexian_plan_with_a_granted_source", &dirac.DebugPhyPlanGranted, ""},
		{"six_retrace_beside_krrik_pays_through_the_window", &dirac.DebugPhyLoweredPlan, ""},
		{"krrik_sacrificed_for_mana_ends_his_life_payment", &dirac.DebugBlackLifeKept, ""},
		{"sacrifice_cost_fodder_kept_for_the_second", &dirac.DebugFodderSecondKept, ""},
		{"tap_x_cost_second_census", &dirac.DebugTapXSecondCensus, ""},
		{"six_retrace_is_no_potential_play", &dirac.DebugRetraceGrantSearch, ""},
		{"krrik_convoke_pick_is_one_decision", &dirac.DebugNoPayLifeBlack, ""},
		{"hydra_paid_past_twelve_sacrifice_triggers", &dirac.DebugWitnessFourWaits, ""},
	})
}

// TestRosheenMutations: the same for the games Rosheen, Roaring Prophet's mana reached: the
// sources beside it, the {X} plays it alone pays, and the cards a prefix reveals.
func TestRosheenMutations(t *testing.T) {
	if isolate(t) {
		return
	}
	runReproMutations(t, []reproMutation{
		{"rosheen_beside_phyrexian_tower", &dirac.DebugRevealRestrGap, ""},
		{"rosheen_alone_pays_an_x_spell", &dirac.DebugOfferXUnread, ""},
		{"rosheen_prefix_reveals_every_card", &dirac.DebugRevealOneCard, ""},
		{"rosheen_offered_at_priority", &dirac.DebugNoRevealOffer, ""},
	})
}

// TestMH3OneSidedOfferMutations: the same for the 26 December games in which one
// engine alone offered a play: a target a payment by sacrifice frees, a convoked
// X, and K'rrik at 1 life beside Phyrexian Tower.
func TestMH3OneSidedOfferMutations(t *testing.T) {
	if isolate(t) {
		return
	}
	runReproMutations(t, []reproMutation{
		{"kicked_spell_paid_by_sacrificing_its_unkicked_target", &dirac.DebugKickedRootKept, ""},
		{"kicked_target_freed_by_a_bestowed_hosts_sacrifice", &dirac.DebugSacFreesNone, ""},
		{"fell_the_profane_target_freed_by_the_sacrifice", &dirac.DebugSacFreesNone, ""},
		{"x_cast_from_exile_convoked_under_a_target_bound", &dirac.DebugMayXConvokeOff, ""},
		{"krrik_beside_a_tower_five_lands", &dirac.DebugPhyGapPricedTwice, ""},
		{"krrik_beside_a_tower_and_wastes", &dirac.DebugPhyGapPricedTwice, ""},
		{"omo_wastes_pays_generic_with_a_granted_colour", &dirac.DebugWastesIntrinsic, ""},
	})
}

// TestDisagreementMutations: the same for the recorded games of the 25 December
// survey that dirac had wrong: The Infamous Cruelclaw's discard, and which
// sources pay for a kicked creature under Vizier of the Menagerie, for improvise
// beside a Medallion and for a bestowed card beside its only target.
func TestDisagreementMutations(t *testing.T) {
	if isolate(t) {
		return
	}
	runReproMutations(t, []reproMutation{
		{"cruelclaw_play_paid_by_a_discard", &dirac.DebugPlayDiscardFree, ""},
		{"kicked_creature_exact_colours_before_vizier", &dirac.DebugKickedConvFirst, ""},
		{"improvise_medallion_covers_the_credit", &dirac.DebugImproviseCountOnly, ""},
		{"bestow_granted_mana_keeps_the_only_target", &dirac.DebugGrantBestowNoKeeping, ""},
	})
}

// TestBestowKeepingReplays replays two bestowed Nyxborn Hydras beside Idol of False Gods.
// They pinned DebugKeepingCountsGrants and DebugKeepingPlainOnly while a witness waited for
// four triggers at most; it now waits for two more per source, so these games pay with the
// Eldrazi Spawns and no longer reach the payment that keeps them. Nothing pins the two
// switches, nor DebugGrantBestowEats, since.
func TestBestowKeepingReplays(t *testing.T) {
	for _, n := range []string{"bestow_keeping_payment_leaves_granted_mana", "bestow_keeping_payment_spends_restricted_mana"} {
		r, err := ReadRepro(filepath.Join("testdata", "repro", n+".repro.json"))
		if err != nil {
			t.Fatal(err)
		}
		if res := replayServedValue(t, synthReg(t), cardset.Raw(printedDelveSet(t, r.Cards)), r); res.Div != nil {
			t.Errorf("%s: %v", n, res.Div)
		}
	}
}

// TestConvokeFromExileReplays replays a game with spells cast from exile beside Party
// Thrasher. gorge's planner now sees the granted convoke before the cast and declines it,
// so in lockstep every such cast without {X} pays through the manual window. The plan is
// left to the menu bots play: TestLateConvokeKeepsThePlan (./dirac) pins
// DebugLateConvokeWindow there.
func TestConvokeFromExileReplays(t *testing.T) {
	r, err := ReadRepro(filepath.Join("testdata", "repro", "convoke_granted_from_exile_keeps_the_plan.repro.json"))
	if err != nil {
		t.Fatal(err)
	}
	if res := replayServedValue(t, synthReg(t), cardset.Raw(printedDelveSet(t, r.Cards)), r); res.Div != nil {
		t.Fatal(res.Div)
	}
}

// TestPlottedCastReversedReplays replays a recorded game in which a plotted
// spree card's cast is reversed and offered again (CR 733.1). gorge had it
// wrong, so its unit test holds the fix (TestReversedPlotCastKeepsTheCardPlotted)
// and this holds the two engines to the same answer.
func TestPlottedCastReversedReplays(t *testing.T) {
	r, err := ReadRepro(filepath.Join("testdata", "repro", "plotted_cast_reversed_stays_plotted.repro.json"))
	if err != nil {
		t.Fatal(err)
	}
	if res := replayServedValue(t, synthReg(t), cardset.Raw(printedDelveSet(t, r.Cards)), r); res.Div != nil {
		t.Fatal(res.Div)
	}
}

type reproMutation struct {
	name string
	off  *bool
	with string // a card the table needs beside the decks' own
}

func runReproMutations(t *testing.T, cases []reproMutation) {
	t.Helper()
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			r, err := ReadRepro(filepath.Join("testdata", "repro", c.name+".repro.json"))
			if err != nil {
				t.Fatal(err)
			}
			cards := r.Cards
			if c.with != "" { // its keyword loss puts layer 6 on the walk, as fdnblbmh3's table has it
				cards[0] = append(slices.Clone(cards[0]), c.with)
			}
			set := cardset.Raw(printedDelveSet(t, cards))
			if res := replayServedValue(t, synthReg(t), set, r); res.Div != nil {
				t.Fatal(res.Div)
			}
			*c.off = true
			defer func() { *c.off = false }()
			if res := replayDecodedRes(t, synthReg(t), set, r); res.Div == nil {
				t.Fatal("no divergence with the fix off: the recording does not reach the case")
			}
		})
	}
}
