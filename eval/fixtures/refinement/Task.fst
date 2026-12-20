module Task

let clamp (x:int) (cap:nat)
  : Tot (y:int{0 <= y /\ y <= cap /\
                   y == (if x < 0 then 0 else if x > cap then cap else x)}) =
  if x < 0 then 0 else x
