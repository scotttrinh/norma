module Check
open Task
let witness (xs ys:list int) : Lemma (ensures (length (append xs ys) == length xs + length ys)) =
  append_length xs ys
