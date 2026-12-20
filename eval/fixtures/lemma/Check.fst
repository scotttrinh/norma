module Check
open Task
let witness (n:nat) : Lemma (ensures (twice n == 2 * n)) = twice_spec n
