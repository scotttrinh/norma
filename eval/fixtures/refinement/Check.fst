module Check
open Task
let examples () : Lemma (ensures (clamp (-3) 5 == 0 /\ clamp 3 5 == 3 /\ clamp 9 5 == 5)) = ()
