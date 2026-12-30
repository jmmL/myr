package dirac

import "testing"

// TestMarkedDamagePast255: marked damage is exact above one byte (CR 704.5g),
// a record left by damage since removed is not read, and a copy, the hash and
// the end of the turn treat it as damage.
func TestMarkedDamagePast255(t *testing.T) {
	s := NewConfig(testTable(), nil, nil, 1, Config{})
	mark := func(sl Slot, n int) { s.markDamage(sl, &s.perms[sl], n) }
	mark(3, 200)
	mark(3, 54)
	if s.damageAt(3) != 254 || s.g.nbigDmg != 0 {
		t.Fatalf("damage %d with %d records, want 254 and none", s.damageAt(3), s.g.nbigDmg)
	}
	mark(3, 1)
	if s.damageAt(3) != 255 || s.g.nbigDmg != 0 {
		t.Fatalf("damage %d with %d records, want 255 and none", s.damageAt(3), s.g.nbigDmg)
	}
	mark(3, 1)
	mark(4, 1000)
	mark(3, 44)
	if s.damageAt(3) != 300 || s.damageAt(4) != 1000 || s.perms[3].damage != 255 {
		t.Fatalf("damage %d and %d, want 300 and 1000", s.damageAt(3), s.damageAt(4))
	}
	s.perms[3].damage = 0 // healed
	if s.damageAt(3) != 0 {
		t.Fatal("healed damage is still read")
	}
	mark(3, 255)
	if s.damageAt(3) != 255 || s.damageAt(4) != 1000 {
		t.Fatalf("damage %d and %d, want 255 and 1000: an old record is read", s.damageAt(3), s.damageAt(4))
	}
	for sl := Slot(5); s.g.nbigDmg < maxBigDmg; sl++ {
		mark(sl, 256)
	}
	if s.Stalled() {
		t.Fatal("stalled with room left")
	}
	mark(100, 70000)
	if s.damageAt(100) != 255 || s.Stalled() {
		t.Fatal("a small creature needs no exact amount")
	}
	s.perms[101].p1 = 300
	mark(101, 256)
	if s.StallReason() != StallDmgMap {
		t.Fatal("a full table must stop the game, not lose damage")
	}
}
