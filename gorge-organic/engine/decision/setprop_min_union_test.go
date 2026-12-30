package decision

import "testing"

func TestSetPropMinUnion(t *testing.T) {
	d := &Decision{
		Kind:        KChoose,
		Min:         0,
		Max:         4,
		MinSum:      4,
		SetPropMode: SetPropMinUnion,
		Options: []Option{
			{Index: 0, Label: "Ornithopter", SetProps: []string{"Artifact", "Creature"}},
			{Index: 1, Label: "Island", SetProps: []string{"Land"}},
			{Index: 2, Label: "Lightning Bolt", SetProps: []string{"Instant"}},
			{Index: 3, Label: "Grizzly Bears", SetProps: []string{"Creature"}},
		},
	}
	if err := d.Validate(Intent{Choices: []int{0, 1, 2}}); err != nil {
		t.Fatalf("3 cards covering 4 types rejected: %v", err)
	}
	if err := d.Validate(Intent{Choices: []int{0, 1, 3}}); err == nil {
		t.Fatal("3 cards covering only 3 types accepted")
	}
	creatures := &Decision{
		Kind:        KChoose,
		Min:         0,
		Max:         4,
		MinSum:      4,
		SetPropMode: SetPropMinUnion,
		Options: []Option{
			{Index: 0, Value: 1, SetProps: []string{"Creature"}},
			{Index: 1, Value: 1, SetProps: []string{"Creature"}},
			{Index: 2, Value: 1, SetProps: []string{"Creature"}},
			{Index: 3, Value: 1, SetProps: []string{"Creature"}},
		},
	}
	if err := creatures.Validate(Intent{Choices: []int{0, 1, 2, 3}}); err == nil {
		t.Fatal("4 Creatures (1 distinct type) accepted")
	}
	repaired := d.FitRequired([]int{3})
	if err := d.Validate(Intent{Choices: repaired}); err != nil {
		t.Fatalf("FitRequired(%v) failed Validate: %v", repaired, err)
	}
}
