package organic

import "fmt"

// KeepRows (exp 217) copies ref's exported card programs over this table's first ref.N rows, after checking that
// those rows hold the same cards (a pool that grows only appends). It returns how many rows changed. Used for a union
// pool: an FDN-trained network then reads every FDN card exactly as on the FDN pool, while new cards keep their own
// export (whose table-index operands follow the union pool's numbering).
func (ct *CardTables) KeepRows(ref *CardTables) (int, error) {
	if ref.N > ct.N {
		return 0, fmt.Errorf("organic: compat pool has %d rows, more than this pool's %d", ref.N, ct.N)
	}
	changed := 0
	A, I := MaxAb, MaxIns
	for c := 0; c < ref.N; c++ {
		if ref.Names[c] != ct.Names[c] {
			return 0, fmt.Errorf("organic: compat pool row %d is %q, this pool's is %q", c, ref.Names[c], ct.Names[c])
		}
		diff := false
		cpf := func(dst, src []float32, lo, hi int) {
			for i := lo; i < hi; i++ {
				if dst[i] != src[i] {
					dst[i], diff = src[i], true
				}
			}
		}
		cpi := func(dst, src []int32, lo, hi int) {
			for i := lo; i < hi; i++ {
				if dst[i] != src[i] {
					dst[i], diff = src[i], true
				}
			}
		}
		cpf(ct.CardF, ref.CardF, c*CardNF, (c+1)*CardNF)
		cpi(ct.AbI, ref.AbI, c*A*AbNI, (c+1)*A*AbNI)
		cpf(ct.AbF, ref.AbF, c*A*AbNF, (c+1)*A*AbNF)
		cpi(ct.InsI, ref.InsI, c*A*I*InsNI, (c+1)*A*I*InsNI)
		cpf(ct.InsF, ref.InsF, c*A*I*InsNF, (c+1)*A*I*InsNF)
		if diff {
			changed++
		}
	}
	return changed, nil
}
