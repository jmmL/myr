package canon

// Ref is a canonical reference (canon.go): nine bits in a uint16, as
// dirac.TCode.
type Ref = uint16

// Canon is a canonical option tuple (canon.go): kind 8 | source 9 |
// target 9 | mode 8 bits, kind<<26 | source<<17 | target<<8 | mode, which
// needs 34 bits; the tenth bits of a high stack reference (StackRef) stand
// above them, the target's lower, as dirac's Action keeps its one.
type Canon uint64

const (
	canonKindShift = 26
	canonSrcShift  = 17
	canonTgtShift  = 8
	canonRefBits   = 9
	canonRefMask   = 1<<canonRefBits - 1
	canonKindMask  = 0xff

	canonTgtHiShift = 34
	canonSrcHiShift = 35
)
