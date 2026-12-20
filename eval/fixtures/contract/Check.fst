module Check
open Task
let witness (x y:int) : Lemma (ensures (maximum x y == (if x >= y then x else y))) = ()
