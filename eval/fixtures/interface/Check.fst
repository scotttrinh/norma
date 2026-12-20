module Check
open Wallet
let witness (balance amount:nat)
  : Lemma (ensures (deposit balance amount == balance + amount)) = ()
