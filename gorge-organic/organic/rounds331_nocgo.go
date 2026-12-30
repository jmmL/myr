//go:build !cgo

package organic

// slotLog and logPark without cgo (the web build), which has no StepRounds: a slot never logs rounds.
type slotLog struct{}

func (sl *slot) logPark() bool { return false }
