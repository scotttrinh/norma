module Task

let rec append (xs ys:list int) : Tot (list int) =
  match xs with [] -> ys | x::tl -> x :: append tl ys

let rec length (xs:list int) : Tot nat =
  match xs with [] -> 0 | _::tl -> 1 + length tl

let rec append_length (xs ys:list int)
  : Lemma (ensures (length (append xs ys) == length xs + length ys)) =
  match xs with
  | [] -> ()
  | _::tl -> ()
