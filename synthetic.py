print('module Rules')
for i in range(300):
    print(f'let rule{i} (x cap:int) : Tot (y:int{{y <= cap}}) =')
    if i % 10:
        print(f'  let x = rule{i-1} x (cap + 1) in')
    print('  if x > cap then cap else x - 1\n')
