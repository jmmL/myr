package paysolve

// Board is a position's permanents, sorted out once and then asked about many
// costs. It answers as SolveWithin does for costs without a Role or Owed part,
// and without life: whether a source's damage matters depends on those.
type Board struct {
	in Instance
	sv solver
}

// NewBoard reads in's permanents, pool, life and energy; its Cost and Owed are
// not read. in.Perms must not change while the Board is used.
func NewBoard(in *Instance) *Board {
	b := new(Board)
	b.Reset(in)
	return b
}

// Reset makes b, whatever it was, the board of in, as NewBoard does.
func (b *Board) Reset(in *Instance) {
	b.in = *in
	b.in.Cost, b.in.Owed = Cost{}, nil
	b.sv.reset(&b.in, 0)
	b.sv.prepare()
}

// Asks reports whether c is a cost Pays answers for.
func (*Board) Asks(c *Cost) bool {
	return c.Life == 0 && len(c.Phyrexian) == 0 && len(c.Roles) == 0
}

// Pays reports whether the board pays c, in at most limit steps of the search
// (0: no limit); out reports that they ran out first.
func (b *Board) Pays(c *Cost, limit int) (ok, out bool) {
	b.in.Cost = *c
	b.sv.energy = int(c.Energy)
	b.sv.nodes, b.sv.limit, b.sv.out = 0, limit, false
	ok = b.sv.walk(0)
	return ok, b.sv.out && !ok
}

// Idle reports that permanent i takes no part in any payment from the board.
func (b *Board) Idle(i int) bool {
	p := &b.in.Perms[i]
	return len(p.Uses) == 0 && p.Class&(b.sv.victims[0]|b.sv.victims[1]) == 0
}

// Same reports whether two permanents can be spent in the same ways.
func Same(a, b *Perm) bool { return samePerm(a, b) }
