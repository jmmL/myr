// Run as an example inside a temporary checkout of the release's pinned kernel.
use mtg_kernel::{
    card_def::CARD_DEFS,
    expanded_deck_training_v1::{load_expanded_inference_v1, ExpandedModelSourceV1},
    ids::PlayerId,
    rl::{ActionSemanticV1, PlayerSeatV1},
    rl_session::{pauper_london_v1::PauperMulliganModeV1, FastActorResponseV1, FastActorSessionV1},
    sideboard::checked_in_pauper_registered_deck_by_id_v1,
};
use serde_json::json;
use std::io::{self, BufWriter, Write};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let source: ExpandedModelSourceV1 =
        serde_json::from_slice(&std::fs::read(std::env::args().nth(1).unwrap())?)?;
    let (mut policy, identity) = load_expanded_inference_v1(&source)?;
    assert_eq!(
        identity.model.weights_sha256,
        "afa151f2700ad8b047fa61bb71d411256759ca626a617e3b9784896d544627ba"
    );
    let decks = [
        "Wildfire", "Rally", "Affinity", "Elves", "Spy", "Burn", "CawGates", "Faeries",
    ];
    let boards: Vec<_> = decks
        .iter()
        .map(|name| {
            checked_in_pauper_registered_deck_by_id_v1(name)
                .unwrap()
                .registered_configuration()
                .mainboard()
                .to_vec()
        })
        .collect();
    let mut out = BufWriter::new(io::stdout().lock());
    for a in 0..decks.len() {
        for i in 0..256 {
            // Walk evenly over the eight opposing lists. Alternate play/draw.
            let b = i % decks.len();
            let seed = 31300 + (256 * a + i) as u64;
            let starter = ((i / decks.len() + a) % 2) as u8;
            let mut session = FastActorSessionV1::reset_pauper_london_v1(
                1,
                seed,
                1000,
                4000,
                [decks[a].into(), decks[b].into()],
                [boards[a].clone(), boards[b].clone()],
                PlayerId(starter),
                [PauperMulliganModeV1::Learned; 2],
            )
            .unwrap();
            policy.reset_sampling_v1([seed ^ 0x946fe2c, seed ^ 0x65d517c]);
            while let Some(public) = session.pauper_london_public_v1() {
                if public.phase == "done" {
                    break;
                }
                let FastActorResponseV1::Decision(decision) = session.current_response() else {
                    panic!("terminal during London opening")
                };
                let seat = match decision.acting_player {
                    PlayerSeatV1::P0 => 0,
                    PlayerSeatV1::P1 => 1,
                };
                let state = session.game_state();
                let is_land = |id: u16| CARD_DEFS[usize::from(id)].is_land;
                let hand = &state.players[seat].hand;
                let lands = hand
                    .iter()
                    .filter(|&&o| is_land(state.objects[o].card_def))
                    .count();
                let scores = policy.score_fast_session_v1(&session)?;
                let masses = policy.deployed_masses_v1(&scores.logits)?;
                let picked = policy.select_fast_session_v1(&session)? as usize;
                let options = session.diagnostic_current_action_semantics().unwrap();
                let flags: Vec<_> = options
                    .iter()
                    .map(|a| match a {
                        ActionSemanticV1::ChooseLondonMulligan { mulligan, .. } => *mulligan,
                        ActionSemanticV1::ChooseLondonBottom { card, .. } => {
                            is_land(card.card_db_id)
                        }
                        _ => panic!("non-London option during pregame"),
                    })
                    .collect();
                assert_eq!(masses.len(), flags.len());
                let p: u128 = masses
                    .iter()
                    .zip(&flags)
                    .filter(|(_, f)| **f)
                    .map(|(p, _)| p)
                    .sum();
                writeln!(
                    out,
                    "{}",
                    json!({
                        "seed": seed, "seat": seat, "on_play": seat as u8 == starter,
                        "phase": public.phase, "mulls": public.mulligans_taken[seat],
                        "deck": decks[if seat == 0 { a } else { b }], "hand": hand.len(),
                        "lands": lands, "p": p as f64 / 18_446_744_073_709_551_616.0,
                        "picked": flags[picked], "menu": flags.len(),
                    })
                )?;
                session
                    .step(decision.episode_id, decision.step, picked as u32)
                    .unwrap();
            }
            out.flush()?;
        }
    }
    Ok(())
}
