module Rules
type account = { balance:int; limit:int }
let adjust (x cap:int) : Tot (y:int{y <= cap}) = if x > cap then cap else x
let rule0 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 0 then adjust (x + 0) a.limit else x - 1
let rule1 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule0 a}) = let x = rule0 a in if x < 1 then adjust (x + 1) a.limit else x - 1
let rule2 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule1 a}) = let x = rule1 a in if x < 2 then adjust (x + 2) a.limit else x - 1
let rule3 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule2 a}) = let x = rule2 a in if x < 3 then adjust (x + 3) a.limit else x - 1
let rule4 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule3 a}) = let x = rule3 a in if x < 4 then adjust (x + 4) a.limit else x - 1
let rule5 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule4 a}) = let x = rule4 a in if x < 5 then adjust (x + 5) a.limit else x - 1
let rule6 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule5 a}) = let x = rule5 a in if x < 6 then adjust (x + 6) a.limit else x - 1
let rule7 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule6 a}) = let x = rule6 a in if x < 7 then adjust (x + 7) a.limit else x - 1
let rule8 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule7 a}) = let x = rule7 a in if x < 8 then adjust (x + 8) a.limit else x - 1
let rule9 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule8 a}) = let x = rule8 a in if x < 9 then adjust (x + 9) a.limit else x - 1
let rule10 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 10 then adjust (x + 10) a.limit else x - 1
let rule11 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule10 a}) = let x = rule10 a in if x < 11 then adjust (x + 11) a.limit else x - 1
let rule12 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule11 a}) = let x = rule11 a in if x < 12 then adjust (x + 12) a.limit else x - 1
let rule13 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule12 a}) = let x = rule12 a in if x < 13 then adjust (x + 13) a.limit else x - 1
let rule14 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule13 a}) = let x = rule13 a in if x < 14 then adjust (x + 14) a.limit else x - 1
let rule15 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule14 a}) = let x = rule14 a in if x < 15 then adjust (x + 15) a.limit else x - 1
let rule16 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule15 a}) = let x = rule15 a in if x < 16 then adjust (x + 16) a.limit else x - 1
let rule17 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule16 a}) = let x = rule16 a in if x < 17 then adjust (x + 17) a.limit else x - 1
let rule18 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule17 a}) = let x = rule17 a in if x < 18 then adjust (x + 18) a.limit else x - 1
let rule19 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule18 a}) = let x = rule18 a in if x < 19 then adjust (x + 19) a.limit else x - 1
let rule20 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 20 then adjust (x + 20) a.limit else x - 1
let rule21 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule20 a}) = let x = rule20 a in if x < 21 then adjust (x + 21) a.limit else x - 1
let rule22 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule21 a}) = let x = rule21 a in if x < 22 then adjust (x + 22) a.limit else x - 1
let rule23 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule22 a}) = let x = rule22 a in if x < 23 then adjust (x + 23) a.limit else x - 1
let rule24 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule23 a}) = let x = rule23 a in if x < 24 then adjust (x + 24) a.limit else x - 1
let rule25 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule24 a}) = let x = rule24 a in if x < 25 then adjust (x + 25) a.limit else x - 1
let rule26 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule25 a}) = let x = rule25 a in if x < 26 then adjust (x + 26) a.limit else x - 1
let rule27 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule26 a}) = let x = rule26 a in if x < 27 then adjust (x + 27) a.limit else x - 1
let rule28 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule27 a}) = let x = rule27 a in if x < 28 then adjust (x + 28) a.limit else x - 1
let rule29 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule28 a}) = let x = rule28 a in if x < 29 then adjust (x + 29) a.limit else x - 1
let rule30 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 30 then adjust (x + 30) a.limit else x - 1
let rule31 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule30 a}) = let x = rule30 a in if x < 31 then adjust (x + 31) a.limit else x - 1
let rule32 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule31 a}) = let x = rule31 a in if x < 32 then adjust (x + 32) a.limit else x - 1
let rule33 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule32 a}) = let x = rule32 a in if x < 33 then adjust (x + 33) a.limit else x - 1
let rule34 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule33 a}) = let x = rule33 a in if x < 34 then adjust (x + 34) a.limit else x - 1
let rule35 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule34 a}) = let x = rule34 a in if x < 35 then adjust (x + 35) a.limit else x - 1
let rule36 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule35 a}) = let x = rule35 a in if x < 36 then adjust (x + 36) a.limit else x - 1
let rule37 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule36 a}) = let x = rule36 a in if x < 37 then adjust (x + 37) a.limit else x - 1
let rule38 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule37 a}) = let x = rule37 a in if x < 38 then adjust (x + 38) a.limit else x - 1
let rule39 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule38 a}) = let x = rule38 a in if x < 39 then adjust (x + 39) a.limit else x - 1
let rule40 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 40 then adjust (x + 40) a.limit else x - 1
let rule41 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule40 a}) = let x = rule40 a in if x < 41 then adjust (x + 41) a.limit else x - 1
let rule42 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule41 a}) = let x = rule41 a in if x < 42 then adjust (x + 42) a.limit else x - 1
let rule43 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule42 a}) = let x = rule42 a in if x < 43 then adjust (x + 43) a.limit else x - 1
let rule44 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule43 a}) = let x = rule43 a in if x < 44 then adjust (x + 44) a.limit else x - 1
let rule45 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule44 a}) = let x = rule44 a in if x < 45 then adjust (x + 45) a.limit else x - 1
let rule46 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule45 a}) = let x = rule45 a in if x < 46 then adjust (x + 46) a.limit else x - 1
let rule47 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule46 a}) = let x = rule46 a in if x < 47 then adjust (x + 47) a.limit else x - 1
let rule48 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule47 a}) = let x = rule47 a in if x < 48 then adjust (x + 48) a.limit else x - 1
let rule49 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule48 a}) = let x = rule48 a in if x < 49 then adjust (x + 49) a.limit else x - 1
let rule50 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 50 then adjust (x + 50) a.limit else x - 1
let rule51 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule50 a}) = let x = rule50 a in if x < 51 then adjust (x + 51) a.limit else x - 1
let rule52 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule51 a}) = let x = rule51 a in if x < 52 then adjust (x + 52) a.limit else x - 1
let rule53 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule52 a}) = let x = rule52 a in if x < 53 then adjust (x + 53) a.limit else x - 1
let rule54 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule53 a}) = let x = rule53 a in if x < 54 then adjust (x + 54) a.limit else x - 1
let rule55 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule54 a}) = let x = rule54 a in if x < 55 then adjust (x + 55) a.limit else x - 1
let rule56 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule55 a}) = let x = rule55 a in if x < 56 then adjust (x + 56) a.limit else x - 1
let rule57 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule56 a}) = let x = rule56 a in if x < 57 then adjust (x + 57) a.limit else x - 1
let rule58 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule57 a}) = let x = rule57 a in if x < 58 then adjust (x + 58) a.limit else x - 1
let rule59 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule58 a}) = let x = rule58 a in if x < 59 then adjust (x + 59) a.limit else x - 1
let rule60 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 60 then adjust (x + 60) a.limit else x - 1
let rule61 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule60 a}) = let x = rule60 a in if x < 61 then adjust (x + 61) a.limit else x - 1
let rule62 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule61 a}) = let x = rule61 a in if x < 62 then adjust (x + 62) a.limit else x - 1
let rule63 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule62 a}) = let x = rule62 a in if x < 63 then adjust (x + 63) a.limit else x - 1
let rule64 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule63 a}) = let x = rule63 a in if x < 64 then adjust (x + 64) a.limit else x - 1
let rule65 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule64 a}) = let x = rule64 a in if x < 65 then adjust (x + 65) a.limit else x - 1
let rule66 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule65 a}) = let x = rule65 a in if x < 66 then adjust (x + 66) a.limit else x - 1
let rule67 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule66 a}) = let x = rule66 a in if x < 67 then adjust (x + 67) a.limit else x - 1
let rule68 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule67 a}) = let x = rule67 a in if x < 68 then adjust (x + 68) a.limit else x - 1
let rule69 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule68 a}) = let x = rule68 a in if x < 69 then adjust (x + 69) a.limit else x - 1
let rule70 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 70 then adjust (x + 70) a.limit else x - 1
let rule71 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule70 a}) = let x = rule70 a in if x < 71 then adjust (x + 71) a.limit else x - 1
let rule72 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule71 a}) = let x = rule71 a in if x < 72 then adjust (x + 72) a.limit else x - 1
let rule73 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule72 a}) = let x = rule72 a in if x < 73 then adjust (x + 73) a.limit else x - 1
let rule74 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule73 a}) = let x = rule73 a in if x < 74 then adjust (x + 74) a.limit else x - 1
let rule75 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule74 a}) = let x = rule74 a in if x < 75 then adjust (x + 75) a.limit else x - 1
let rule76 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule75 a}) = let x = rule75 a in if x < 76 then adjust (x + 76) a.limit else x - 1
let rule77 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule76 a}) = let x = rule76 a in if x < 77 then adjust (x + 77) a.limit else x - 1
let rule78 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule77 a}) = let x = rule77 a in if x < 78 then adjust (x + 78) a.limit else x - 1
let rule79 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule78 a}) = let x = rule78 a in if x < 79 then adjust (x + 79) a.limit else x - 1
let rule80 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 80 then adjust (x + 80) a.limit else x - 1
let rule81 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule80 a}) = let x = rule80 a in if x < 81 then adjust (x + 81) a.limit else x - 1
let rule82 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule81 a}) = let x = rule81 a in if x < 82 then adjust (x + 82) a.limit else x - 1
let rule83 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule82 a}) = let x = rule82 a in if x < 83 then adjust (x + 83) a.limit else x - 1
let rule84 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule83 a}) = let x = rule83 a in if x < 84 then adjust (x + 84) a.limit else x - 1
let rule85 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule84 a}) = let x = rule84 a in if x < 85 then adjust (x + 85) a.limit else x - 1
let rule86 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule85 a}) = let x = rule85 a in if x < 86 then adjust (x + 86) a.limit else x - 1
let rule87 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule86 a}) = let x = rule86 a in if x < 87 then adjust (x + 87) a.limit else x - 1
let rule88 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule87 a}) = let x = rule87 a in if x < 88 then adjust (x + 88) a.limit else x - 1
let rule89 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule88 a}) = let x = rule88 a in if x < 89 then adjust (x + 89) a.limit else x - 1
let rule90 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 90 then adjust (x + 90) a.limit else x - 1
let rule91 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule90 a}) = let x = rule90 a in if x < 91 then adjust (x + 91) a.limit else x - 1
let rule92 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule91 a}) = let x = rule91 a in if x < 92 then adjust (x + 92) a.limit else x - 1
let rule93 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule92 a}) = let x = rule92 a in if x < 93 then adjust (x + 93) a.limit else x - 1
let rule94 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule93 a}) = let x = rule93 a in if x < 94 then adjust (x + 94) a.limit else x - 1
let rule95 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule94 a}) = let x = rule94 a in if x < 95 then adjust (x + 95) a.limit else x - 1
let rule96 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule95 a}) = let x = rule95 a in if x < 96 then adjust (x + 96) a.limit else x - 1
let rule97 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule96 a}) = let x = rule96 a in if x < 97 then adjust (x + 97) a.limit else x - 1
let rule98 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule97 a}) = let x = rule97 a in if x < 98 then adjust (x + 98) a.limit else x - 1
let rule99 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule98 a}) = let x = rule98 a in if x < 99 then adjust (x + 99) a.limit else x - 1
let rule100 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 100 then adjust (x + 100) a.limit else x - 1
let rule101 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule100 a}) = let x = rule100 a in if x < 101 then adjust (x + 101) a.limit else x - 1
let rule102 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule101 a}) = let x = rule101 a in if x < 102 then adjust (x + 102) a.limit else x - 1
let rule103 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule102 a}) = let x = rule102 a in if x < 103 then adjust (x + 103) a.limit else x - 1
let rule104 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule103 a}) = let x = rule103 a in if x < 104 then adjust (x + 104) a.limit else x - 1
let rule105 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule104 a}) = let x = rule104 a in if x < 105 then adjust (x + 105) a.limit else x - 1
let rule106 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule105 a}) = let x = rule105 a in if x < 106 then adjust (x + 106) a.limit else x - 1
let rule107 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule106 a}) = let x = rule106 a in if x < 107 then adjust (x + 107) a.limit else x - 1
let rule108 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule107 a}) = let x = rule107 a in if x < 108 then adjust (x + 108) a.limit else x - 1
let rule109 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule108 a}) = let x = rule108 a in if x < 109 then adjust (x + 109) a.limit else x - 1
let rule110 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 110 then adjust (x + 110) a.limit else x - 1
let rule111 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule110 a}) = let x = rule110 a in if x < 111 then adjust (x + 111) a.limit else x - 1
let rule112 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule111 a}) = let x = rule111 a in if x < 112 then adjust (x + 112) a.limit else x - 1
let rule113 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule112 a}) = let x = rule112 a in if x < 113 then adjust (x + 113) a.limit else x - 1
let rule114 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule113 a}) = let x = rule113 a in if x < 114 then adjust (x + 114) a.limit else x - 1
let rule115 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule114 a}) = let x = rule114 a in if x < 115 then adjust (x + 115) a.limit else x - 1
let rule116 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule115 a}) = let x = rule115 a in if x < 116 then adjust (x + 116) a.limit else x - 1
let rule117 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule116 a}) = let x = rule116 a in if x < 117 then adjust (x + 117) a.limit else x - 1
let rule118 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule117 a}) = let x = rule117 a in if x < 118 then adjust (x + 118) a.limit else x - 1
let rule119 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule118 a}) = let x = rule118 a in if x < 119 then adjust (x + 119) a.limit else x - 1
let rule120 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 120 then adjust (x + 120) a.limit else x - 1
let rule121 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule120 a}) = let x = rule120 a in if x < 121 then adjust (x + 121) a.limit else x - 1
let rule122 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule121 a}) = let x = rule121 a in if x < 122 then adjust (x + 122) a.limit else x - 1
let rule123 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule122 a}) = let x = rule122 a in if x < 123 then adjust (x + 123) a.limit else x - 1
let rule124 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule123 a}) = let x = rule123 a in if x < 124 then adjust (x + 124) a.limit else x - 1
let rule125 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule124 a}) = let x = rule124 a in if x < 125 then adjust (x + 125) a.limit else x - 1
let rule126 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule125 a}) = let x = rule125 a in if x < 126 then adjust (x + 126) a.limit else x - 1
let rule127 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule126 a}) = let x = rule126 a in if x < 127 then adjust (x + 127) a.limit else x - 1
let rule128 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule127 a}) = let x = rule127 a in if x < 128 then adjust (x + 128) a.limit else x - 1
let rule129 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule128 a}) = let x = rule128 a in if x < 129 then adjust (x + 129) a.limit else x - 1
let rule130 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 130 then adjust (x + 130) a.limit else x - 1
let rule131 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule130 a}) = let x = rule130 a in if x < 131 then adjust (x + 131) a.limit else x - 1
let rule132 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule131 a}) = let x = rule131 a in if x < 132 then adjust (x + 132) a.limit else x - 1
let rule133 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule132 a}) = let x = rule132 a in if x < 133 then adjust (x + 133) a.limit else x - 1
let rule134 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule133 a}) = let x = rule133 a in if x < 134 then adjust (x + 134) a.limit else x - 1
let rule135 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule134 a}) = let x = rule134 a in if x < 135 then adjust (x + 135) a.limit else x - 1
let rule136 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule135 a}) = let x = rule135 a in if x < 136 then adjust (x + 136) a.limit else x - 1
let rule137 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule136 a}) = let x = rule136 a in if x < 137 then adjust (x + 137) a.limit else x - 1
let rule138 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule137 a}) = let x = rule137 a in if x < 138 then adjust (x + 138) a.limit else x - 1
let rule139 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule138 a}) = let x = rule138 a in if x < 139 then adjust (x + 139) a.limit else x - 1
let rule140 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 140 then adjust (x + 140) a.limit else x - 1
let rule141 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule140 a}) = let x = rule140 a in if x < 141 then adjust (x + 141) a.limit else x - 1
let rule142 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule141 a}) = let x = rule141 a in if x < 142 then adjust (x + 142) a.limit else x - 1
let rule143 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule142 a}) = let x = rule142 a in if x < 143 then adjust (x + 143) a.limit else x - 1
let rule144 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule143 a}) = let x = rule143 a in if x < 144 then adjust (x + 144) a.limit else x - 1
let rule145 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule144 a}) = let x = rule144 a in if x < 145 then adjust (x + 145) a.limit else x - 1
let rule146 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule145 a}) = let x = rule145 a in if x < 146 then adjust (x + 146) a.limit else x - 1
let rule147 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule146 a}) = let x = rule146 a in if x < 147 then adjust (x + 147) a.limit else x - 1
let rule148 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule147 a}) = let x = rule147 a in if x < 148 then adjust (x + 148) a.limit else x - 1
let rule149 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule148 a}) = let x = rule148 a in if x < 149 then adjust (x + 149) a.limit else x - 1
let rule150 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 150 then adjust (x + 150) a.limit else x - 1
let rule151 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule150 a}) = let x = rule150 a in if x < 151 then adjust (x + 151) a.limit else x - 1
let rule152 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule151 a}) = let x = rule151 a in if x < 152 then adjust (x + 152) a.limit else x - 1
let rule153 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule152 a}) = let x = rule152 a in if x < 153 then adjust (x + 153) a.limit else x - 1
let rule154 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule153 a}) = let x = rule153 a in if x < 154 then adjust (x + 154) a.limit else x - 1
let rule155 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule154 a}) = let x = rule154 a in if x < 155 then adjust (x + 155) a.limit else x - 1
let rule156 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule155 a}) = let x = rule155 a in if x < 156 then adjust (x + 156) a.limit else x - 1
let rule157 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule156 a}) = let x = rule156 a in if x < 157 then adjust (x + 157) a.limit else x - 1
let rule158 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule157 a}) = let x = rule157 a in if x < 158 then adjust (x + 158) a.limit else x - 1
let rule159 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule158 a}) = let x = rule158 a in if x < 159 then adjust (x + 159) a.limit else x - 1
let rule160 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 160 then adjust (x + 160) a.limit else x - 1
let rule161 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule160 a}) = let x = rule160 a in if x < 161 then adjust (x + 161) a.limit else x - 1
let rule162 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule161 a}) = let x = rule161 a in if x < 162 then adjust (x + 162) a.limit else x - 1
let rule163 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule162 a}) = let x = rule162 a in if x < 163 then adjust (x + 163) a.limit else x - 1
let rule164 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule163 a}) = let x = rule163 a in if x < 164 then adjust (x + 164) a.limit else x - 1
let rule165 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule164 a}) = let x = rule164 a in if x < 165 then adjust (x + 165) a.limit else x - 1
let rule166 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule165 a}) = let x = rule165 a in if x < 166 then adjust (x + 166) a.limit else x - 1
let rule167 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule166 a}) = let x = rule166 a in if x < 167 then adjust (x + 167) a.limit else x - 1
let rule168 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule167 a}) = let x = rule167 a in if x < 168 then adjust (x + 168) a.limit else x - 1
let rule169 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule168 a}) = let x = rule168 a in if x < 169 then adjust (x + 169) a.limit else x - 1
let rule170 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 170 then adjust (x + 170) a.limit else x - 1
let rule171 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule170 a}) = let x = rule170 a in if x < 171 then adjust (x + 171) a.limit else x - 1
let rule172 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule171 a}) = let x = rule171 a in if x < 172 then adjust (x + 172) a.limit else x - 1
let rule173 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule172 a}) = let x = rule172 a in if x < 173 then adjust (x + 173) a.limit else x - 1
let rule174 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule173 a}) = let x = rule173 a in if x < 174 then adjust (x + 174) a.limit else x - 1
let rule175 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule174 a}) = let x = rule174 a in if x < 175 then adjust (x + 175) a.limit else x - 1
let rule176 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule175 a}) = let x = rule175 a in if x < 176 then adjust (x + 176) a.limit else x - 1
let rule177 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule176 a}) = let x = rule176 a in if x < 177 then adjust (x + 177) a.limit else x - 1
let rule178 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule177 a}) = let x = rule177 a in if x < 178 then adjust (x + 178) a.limit else x - 1
let rule179 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule178 a}) = let x = rule178 a in if x < 179 then adjust (x + 179) a.limit else x - 1
let rule180 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 180 then adjust (x + 180) a.limit else x - 1
let rule181 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule180 a}) = let x = rule180 a in if x < 181 then adjust (x + 181) a.limit else x - 1
let rule182 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule181 a}) = let x = rule181 a in if x < 182 then adjust (x + 182) a.limit else x - 1
let rule183 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule182 a}) = let x = rule182 a in if x < 183 then adjust (x + 183) a.limit else x - 1
let rule184 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule183 a}) = let x = rule183 a in if x < 184 then adjust (x + 184) a.limit else x - 1
let rule185 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule184 a}) = let x = rule184 a in if x < 185 then adjust (x + 185) a.limit else x - 1
let rule186 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule185 a}) = let x = rule185 a in if x < 186 then adjust (x + 186) a.limit else x - 1
let rule187 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule186 a}) = let x = rule186 a in if x < 187 then adjust (x + 187) a.limit else x - 1
let rule188 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule187 a}) = let x = rule187 a in if x < 188 then adjust (x + 188) a.limit else x - 1
let rule189 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule188 a}) = let x = rule188 a in if x < 189 then adjust (x + 189) a.limit else x - 1
let rule190 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 190 then adjust (x + 190) a.limit else x - 1
let rule191 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule190 a}) = let x = rule190 a in if x < 191 then adjust (x + 191) a.limit else x - 1
let rule192 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule191 a}) = let x = rule191 a in if x < 192 then adjust (x + 192) a.limit else x - 1
let rule193 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule192 a}) = let x = rule192 a in if x < 193 then adjust (x + 193) a.limit else x - 1
let rule194 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule193 a}) = let x = rule193 a in if x < 194 then adjust (x + 194) a.limit else x - 1
let rule195 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule194 a}) = let x = rule194 a in if x < 195 then adjust (x + 195) a.limit else x - 1
let rule196 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule195 a}) = let x = rule195 a in if x < 196 then adjust (x + 196) a.limit else x - 1
let rule197 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule196 a}) = let x = rule196 a in if x < 197 then adjust (x + 197) a.limit else x - 1
let rule198 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule197 a}) = let x = rule197 a in if x < 198 then adjust (x + 198) a.limit else x - 1
let rule199 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule198 a}) = let x = rule198 a in if x < 199 then adjust (x + 199) a.limit else x - 1
let rule200 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 200 then adjust (x + 200) a.limit else x - 1
let rule201 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule200 a}) = let x = rule200 a in if x < 201 then adjust (x + 201) a.limit else x - 1
let rule202 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule201 a}) = let x = rule201 a in if x < 202 then adjust (x + 202) a.limit else x - 1
let rule203 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule202 a}) = let x = rule202 a in if x < 203 then adjust (x + 203) a.limit else x - 1
let rule204 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule203 a}) = let x = rule203 a in if x < 204 then adjust (x + 204) a.limit else x - 1
let rule205 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule204 a}) = let x = rule204 a in if x < 205 then adjust (x + 205) a.limit else x - 1
let rule206 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule205 a}) = let x = rule205 a in if x < 206 then adjust (x + 206) a.limit else x - 1
let rule207 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule206 a}) = let x = rule206 a in if x < 207 then adjust (x + 207) a.limit else x - 1
let rule208 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule207 a}) = let x = rule207 a in if x < 208 then adjust (x + 208) a.limit else x - 1
let rule209 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule208 a}) = let x = rule208 a in if x < 209 then adjust (x + 209) a.limit else x - 1
let rule210 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 210 then adjust (x + 210) a.limit else x - 1
let rule211 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule210 a}) = let x = rule210 a in if x < 211 then adjust (x + 211) a.limit else x - 1
let rule212 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule211 a}) = let x = rule211 a in if x < 212 then adjust (x + 212) a.limit else x - 1
let rule213 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule212 a}) = let x = rule212 a in if x < 213 then adjust (x + 213) a.limit else x - 1
let rule214 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule213 a}) = let x = rule213 a in if x < 214 then adjust (x + 214) a.limit else x - 1
let rule215 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule214 a}) = let x = rule214 a in if x < 215 then adjust (x + 215) a.limit else x - 1
let rule216 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule215 a}) = let x = rule215 a in if x < 216 then adjust (x + 216) a.limit else x - 1
let rule217 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule216 a}) = let x = rule216 a in if x < 217 then adjust (x + 217) a.limit else x - 1
let rule218 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule217 a}) = let x = rule217 a in if x < 218 then adjust (x + 218) a.limit else x - 1
let rule219 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule218 a}) = let x = rule218 a in if x < 219 then adjust (x + 219) a.limit else x - 1
let rule220 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 220 then adjust (x + 220) a.limit else x - 1
let rule221 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule220 a}) = let x = rule220 a in if x < 221 then adjust (x + 221) a.limit else x - 1
let rule222 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule221 a}) = let x = rule221 a in if x < 222 then adjust (x + 222) a.limit else x - 1
let rule223 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule222 a}) = let x = rule222 a in if x < 223 then adjust (x + 223) a.limit else x - 1
let rule224 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule223 a}) = let x = rule223 a in if x < 224 then adjust (x + 224) a.limit else x - 1
let rule225 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule224 a}) = let x = rule224 a in if x < 225 then adjust (x + 225) a.limit else x - 1
let rule226 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule225 a}) = let x = rule225 a in if x < 226 then adjust (x + 226) a.limit else x - 1
let rule227 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule226 a}) = let x = rule226 a in if x < 227 then adjust (x + 227) a.limit else x - 1
let rule228 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule227 a}) = let x = rule227 a in if x < 228 then adjust (x + 228) a.limit else x - 1
let rule229 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule228 a}) = let x = rule228 a in if x < 229 then adjust (x + 229) a.limit else x - 1
let rule230 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 230 then adjust (x + 230) a.limit else x - 1
let rule231 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule230 a}) = let x = rule230 a in if x < 231 then adjust (x + 231) a.limit else x - 1
let rule232 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule231 a}) = let x = rule231 a in if x < 232 then adjust (x + 232) a.limit else x - 1
let rule233 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule232 a}) = let x = rule232 a in if x < 233 then adjust (x + 233) a.limit else x - 1
let rule234 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule233 a}) = let x = rule233 a in if x < 234 then adjust (x + 234) a.limit else x - 1
let rule235 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule234 a}) = let x = rule234 a in if x < 235 then adjust (x + 235) a.limit else x - 1
let rule236 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule235 a}) = let x = rule235 a in if x < 236 then adjust (x + 236) a.limit else x - 1
let rule237 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule236 a}) = let x = rule236 a in if x < 237 then adjust (x + 237) a.limit else x - 1
let rule238 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule237 a}) = let x = rule237 a in if x < 238 then adjust (x + 238) a.limit else x - 1
let rule239 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule238 a}) = let x = rule238 a in if x < 239 then adjust (x + 239) a.limit else x - 1
let rule240 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 240 then adjust (x + 240) a.limit else x - 1
let rule241 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule240 a}) = let x = rule240 a in if x < 241 then adjust (x + 241) a.limit else x - 1
let rule242 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule241 a}) = let x = rule241 a in if x < 242 then adjust (x + 242) a.limit else x - 1
let rule243 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule242 a}) = let x = rule242 a in if x < 243 then adjust (x + 243) a.limit else x - 1
let rule244 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule243 a}) = let x = rule243 a in if x < 244 then adjust (x + 244) a.limit else x - 1
let rule245 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule244 a}) = let x = rule244 a in if x < 245 then adjust (x + 245) a.limit else x - 1
let rule246 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule245 a}) = let x = rule245 a in if x < 246 then adjust (x + 246) a.limit else x - 1
let rule247 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule246 a}) = let x = rule246 a in if x < 247 then adjust (x + 247) a.limit else x - 1
let rule248 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule247 a}) = let x = rule247 a in if x < 248 then adjust (x + 248) a.limit else x - 1
let rule249 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule248 a}) = let x = rule248 a in if x < 249 then adjust (x + 249) a.limit else x - 1
let rule250 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 250 then adjust (x + 250) a.limit else x - 1
let rule251 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule250 a}) = let x = rule250 a in if x < 251 then adjust (x + 251) a.limit else x - 1
let rule252 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule251 a}) = let x = rule251 a in if x < 252 then adjust (x + 252) a.limit else x - 1
let rule253 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule252 a}) = let x = rule252 a in if x < 253 then adjust (x + 253) a.limit else x - 1
let rule254 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule253 a}) = let x = rule253 a in if x < 254 then adjust (x + 254) a.limit else x - 1
let rule255 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule254 a}) = let x = rule254 a in if x < 255 then adjust (x + 255) a.limit else x - 1
let rule256 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule255 a}) = let x = rule255 a in if x < 256 then adjust (x + 256) a.limit else x - 1
let rule257 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule256 a}) = let x = rule256 a in if x < 257 then adjust (x + 257) a.limit else x - 1
let rule258 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule257 a}) = let x = rule257 a in if x < 258 then adjust (x + 258) a.limit else x - 1
let rule259 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule258 a}) = let x = rule258 a in if x < 259 then adjust (x + 259) a.limit else x - 1
let rule260 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 260 then adjust (x + 260) a.limit else x - 1
let rule261 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule260 a}) = let x = rule260 a in if x < 261 then adjust (x + 261) a.limit else x - 1
let rule262 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule261 a}) = let x = rule261 a in if x < 262 then adjust (x + 262) a.limit else x - 1
let rule263 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule262 a}) = let x = rule262 a in if x < 263 then adjust (x + 263) a.limit else x - 1
let rule264 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule263 a}) = let x = rule263 a in if x < 264 then adjust (x + 264) a.limit else x - 1
let rule265 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule264 a}) = let x = rule264 a in if x < 265 then adjust (x + 265) a.limit else x - 1
let rule266 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule265 a}) = let x = rule265 a in if x < 266 then adjust (x + 266) a.limit else x - 1
let rule267 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule266 a}) = let x = rule266 a in if x < 267 then adjust (x + 267) a.limit else x - 1
let rule268 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule267 a}) = let x = rule267 a in if x < 268 then adjust (x + 268) a.limit else x - 1
let rule269 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule268 a}) = let x = rule268 a in if x < 269 then adjust (x + 269) a.limit else x - 1
let rule270 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 270 then adjust (x + 270) a.limit else x - 1
let rule271 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule270 a}) = let x = rule270 a in if x < 271 then adjust (x + 271) a.limit else x - 1
let rule272 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule271 a}) = let x = rule271 a in if x < 272 then adjust (x + 272) a.limit else x - 1
let rule273 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule272 a}) = let x = rule272 a in if x < 273 then adjust (x + 273) a.limit else x - 1
let rule274 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule273 a}) = let x = rule273 a in if x < 274 then adjust (x + 274) a.limit else x - 1
let rule275 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule274 a}) = let x = rule274 a in if x < 275 then adjust (x + 275) a.limit else x - 1
let rule276 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule275 a}) = let x = rule275 a in if x < 276 then adjust (x + 276) a.limit else x - 1
let rule277 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule276 a}) = let x = rule276 a in if x < 277 then adjust (x + 277) a.limit else x - 1
let rule278 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule277 a}) = let x = rule277 a in if x < 278 then adjust (x + 278) a.limit else x - 1
let rule279 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule278 a}) = let x = rule278 a in if x < 279 then adjust (x + 279) a.limit else x - 1
let rule280 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 280 then adjust (x + 280) a.limit else x - 1
let rule281 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule280 a}) = let x = rule280 a in if x < 281 then adjust (x + 281) a.limit else x - 1
let rule282 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule281 a}) = let x = rule281 a in if x < 282 then adjust (x + 282) a.limit else x - 1
let rule283 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule282 a}) = let x = rule282 a in if x < 283 then adjust (x + 283) a.limit else x - 1
let rule284 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule283 a}) = let x = rule283 a in if x < 284 then adjust (x + 284) a.limit else x - 1
let rule285 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule284 a}) = let x = rule284 a in if x < 285 then adjust (x + 285) a.limit else x - 1
let rule286 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule285 a}) = let x = rule285 a in if x < 286 then adjust (x + 286) a.limit else x - 1
let rule287 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule286 a}) = let x = rule286 a in if x < 287 then adjust (x + 287) a.limit else x - 1
let rule288 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule287 a}) = let x = rule287 a in if x < 288 then adjust (x + 288) a.limit else x - 1
let rule289 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule288 a}) = let x = rule288 a in if x < 289 then adjust (x + 289) a.limit else x - 1
let rule290 (a:account) : Tot (r:int{r <= a.limit \/ r <= a.balance}) = let x = a.balance in if x < 290 then adjust (x + 290) a.limit else x - 1
let rule291 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule290 a}) = let x = rule290 a in if x < 291 then adjust (x + 291) a.limit else x - 1
let rule292 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule291 a}) = let x = rule291 a in if x < 292 then adjust (x + 292) a.limit else x - 1
let rule293 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule292 a}) = let x = rule292 a in if x < 293 then adjust (x + 293) a.limit else x - 1
let rule294 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule293 a}) = let x = rule293 a in if x < 294 then adjust (x + 294) a.limit else x - 1
let rule295 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule294 a}) = let x = rule294 a in if x < 295 then adjust (x + 295) a.limit else x - 1
let rule296 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule295 a}) = let x = rule295 a in if x < 296 then adjust (x + 296) a.limit else x - 1
let rule297 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule296 a}) = let x = rule296 a in if x < 297 then adjust (x + 297) a.limit else x - 1
let rule298 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule297 a}) = let x = rule297 a in if x < 298 then adjust (x + 298) a.limit else x - 1
let rule299 (a:account) : Tot (r:int{r <= a.limit \/ r <= rule298 a}) = let x = rule298 a in if x < 311 then adjust (x + 311) a.limit else x - 1
