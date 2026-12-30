package dirac

import (
	"reflect"
	"testing"
)

// TestRawHoldsNoPointers: AppendRaw writes memory as it lies, so nothing in it may point anywhere. (The cold buffer's
// element types are checked by TestColdArraysHoldNoPointers.)
func TestRawHoldsNoPointers(t *testing.T) {
	var walk func(path string, x reflect.Type)
	walk = func(path string, x reflect.Type) {
		switch x.Kind() {
		case reflect.Struct:
			for i := range x.NumField() {
				walk(path+"."+x.Field(i).Name, x.Field(i).Type)
			}
		case reflect.Array:
			walk(path+"[]", x.Elem())
		case reflect.Bool, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64, reflect.Uint8, reflect.Uint16,
			reflect.Uint32, reflect.Uint64, reflect.Float32, reflect.Float64:
		default:
			t.Errorf("%s is a %v", path, x)
		}
	}
	walk("core", reflect.TypeFor[stateCore]())
	walk("perm", reflect.TypeFor[perm]())
}
