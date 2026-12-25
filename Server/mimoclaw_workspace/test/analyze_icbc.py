import re

with open(r'D:\1\mimoclaw_workspace\icbc_src.html', encoding='utf-8', errors='ignore') as f:
    src = f.read()
print(f'Length: {len(src)}')

# buyprice/metalname/sellprice
for m in re.finditer(r'buyprice\s*=\s*new\s+Array\(([^)]*)\)', src):
    print(f'buyprice: {m.group(1)[:300]}')
for m in re.finditer(r'metalname\s*=\s*new\s+Array\(([^)]*)\)', src):
    print(f'metalname: {m.group(1)[:300]}')
for m in re.finditer(r'sellprice\s*=\s*new\s+Array\(([^)]*)\)', src):
    print(f'sellprice: {m.group(1)[:300]}')

# KColl
idx = src.find('KColl')
if idx >= 0:
    print(f'\nKColl:\n{src[idx:idx+800]}')

# 积存金
for m in re.finditer(r'.{0,80}积存金.{0,80}', src):
    print(f'\n积存金: {m.group()[:200]}')
