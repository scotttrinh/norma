module Task

let rec sum_spec (xs:list nat) : Tot nat =
  match xs with [] -> 0 | x::tl -> x + sum_spec tl

let sum (xs:list nat) : Tot (r:nat{r == sum_spec xs}) = sum_spec xs
