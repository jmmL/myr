package dirac

// StallCopyExceptRebase is no longer raised. A permanent that enters as a copy of
// a card with an as-enters self-Clone choice (Corrupted Shapeshifter) keeps the
// copied choice and the copier's own exceptions (Cursed Mirror's "except it has
// haste") under its own choice: every one is a layer-1 copy exception, applied in
// order (CR 707.2, 707.9b; copy_exceptions.go copyExcAdd). The value stays for old
// recordings.
const StallCopyExceptRebase = 23

func init() { stallNames[StallCopyExceptRebase] = "copyexceptrebase" }
