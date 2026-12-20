module Check
open Task
let witness (xs:list nat) : Lemma (ensures (sum xs == sum_spec xs)) = ()
let examples () : Lemma (ensures (sum [] == 0 /\ sum [1; 2; 3] == 6)) = ()
