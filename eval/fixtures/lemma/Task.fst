module Task

let rec twice (n:nat) : Tot nat =
  if n = 0 then 0 else 2 + twice (n - 1)

let twice_spec (n:nat) : Lemma (ensures (twice n == 2 * n)) = ()
