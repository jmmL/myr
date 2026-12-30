package dirac

import "testing"

// TestMH3GroupBPlaysOffered: the menu a bot plays from (PlayAllConfig) lists a play of these cards whenever its untapped
// sources pay for it, floating mana or not, withholds the illegal one beside it, and every listed play can be completed.
// The rules read are the printed card's: CR 601.2f-h, 702.81a (retrace), 107.4f (K'rrik's {B}).
func TestMH3GroupBPlaysOffered(t *testing.T) {
	forests := func(n int, more ...string) []string {
		for range n {
			more = append(more, "Forest")
		}
		return more
	}
	for _, b := range []struct {
		name               string
		board, hand, grave []string
		card               string // the card of the play
		life               int16  // seat 0's life, 0: as dealt
		want               bool
	}{
		{"Six: retrace a permanent card", forests(2, "Six"), []string{"Forest"}, []string{"Basking Broodscale"}, "Basking Broodscale", 0, true},
		{"Six: one land short", forests(1, "Six"), []string{"Forest"}, []string{"Basking Broodscale"}, "Basking Broodscale", 0, false},
		{"Six: no land to discard", forests(2, "Six"), []string{"Llanowar Elves"}, []string{"Basking Broodscale"}, "Basking Broodscale", 0, false},
		{"Six: an instant has no retrace", []string{"Six", "Mountain", "Mountain"}, []string{"Forest"}, []string{"Galvanic Discharge"}, "Galvanic Discharge", 0, false},
		{"Bloodsoaked Insight: seven lands", []string{"Swamp", "Swamp", "Swamp", "Swamp", "Mountain", "Mountain", "Mountain"}, []string{"Bloodsoaked Insight"}, nil, "Bloodsoaked Insight", 0, true},
		{"Bloodsoaked Insight: six lands", []string{"Swamp", "Swamp", "Swamp", "Mountain", "Mountain", "Mountain"}, []string{"Bloodsoaked Insight"}, nil, "Bloodsoaked Insight", 0, false},
		{"Abstruse Appropriation", []string{"Plains", "Swamp", "Forest", "Forest", "Six"}, []string{"Abstruse Appropriation"}, nil, "Abstruse Appropriation", 0, true},
		{"Abstruse Appropriation: no {W}", []string{"Swamp", "Swamp", "Forest", "Forest", "Six"}, []string{"Abstruse Appropriation"}, nil, "Abstruse Appropriation", 0, false},
		{"Phyrexian Tower: {B}{B} from a creature", []string{"Phyrexian Tower", "Basking Broodscale"}, []string{"Vampire Nighthawk", "Accursed Marauder"}, nil, "Accursed Marauder", 0, true},
		{"Phyrexian Tower: no creature", []string{"Phyrexian Tower"}, []string{"Accursed Marauder"}, nil, "Accursed Marauder", 0, false},
		{"Barbarian Ring pays {R}", []string{"Barbarian Ring", "Six"}, []string{"Galvanic Discharge"}, nil, "Galvanic Discharge", 0, true},
		{"Arena of Glory: {R}{R} from one Mountain", []string{"Arena of Glory", "Mountain"}, []string{"Ashling, Flame Dancer"}, nil, "Ashling, Flame Dancer", 0, false},
		{"K'rrik: {1}{B} for one Forest and 2 life", forests(1, "K'rrik, Son of Yawgmoth"), []string{"Accursed Marauder"}, nil, "Accursed Marauder", 3, true},
		{"K'rrik: 1 life is not 2", forests(1, "K'rrik, Son of Yawgmoth"), []string{"Accursed Marauder"}, nil, "Accursed Marauder", 1, false},
		{"K'rrik: the generic part needs mana", []string{"K'rrik, Son of Yawgmoth"}, []string{"Accursed Marauder"}, nil, "Accursed Marauder", 0, false},
		{"The Necrobloom", []string{"Forest", "Plains", "Swamp", "Mountain"}, []string{"The Necrobloom"}, nil, "The Necrobloom", 0, true},
	} {
		t.Run(b.name, func(t *testing.T) {
			cfg := PlayAllConfig()
			cfg.NoElide = true
			sc, id := offerScen(t, cfg, b.board, b.hand, b.grave)
			s := sc.s
			if b.life != 0 {
				s.pl[0].life = b.life
			}
			var d, f Decision
			s.StepInto(&d)
			w, r, plays := new(State), coverRNG(26), 0
			for _, a := range d.Options[:d.N] {
				if a.Kind() == AkPass || a.Kind() == AkActivate || a.Kind() == AkPlayLand || s.objs[Obj(a.Source())].card != id[b.card] {
					continue
				}
				plays++
				done := 0
				for range 200 {
					w.CopyFrom(s)
					w.Apply(a)
					undos := w.undos
					for range 80 {
						if w.StepInto(&f); f.Kind == DkPriority || f.Kind == DkNone {
							break
						}
						w.Apply(f.Options[r.n(int(f.N))])
					}
					if w.undos == undos {
						done++
					}
				}
				if done < 200 {
					t.Errorf("%d of 200 completed", done)
				}
			}
			if plays > 0 != b.want {
				t.Errorf("offered %d times, want offered: %v", plays, b.want)
			}
		})
	}
}
