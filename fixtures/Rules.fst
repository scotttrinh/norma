module Rules
let adjust (x cap:int) : Tot (y:int{y <= cap}) =
  if x > cap then cap else x
