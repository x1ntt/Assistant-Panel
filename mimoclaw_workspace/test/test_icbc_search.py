"""直接请求工行页面搜索金价API"""
import urllib.request, ssl, re

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

req = urllib.request.Request(
    'https://mybank.icbc.com.cn/icbc/newperbank/perbank3/frame/frame_index.jsp',
    headers={'User-Agent': 'Mozilla/5.0 Chrome/125.0.0.0'}
)
r = urllib.request.urlopen(req, context=ctx, timeout=15)
src = r.read().decode('utf-8', errors='ignore')
print(f"源码长度: {len(src)}")

# 搜索 buyprice/metalname/sellprice
for m in re.finditer(r'buyprice\s*=\s*new\s+Array\(([^)]*)\)', src):
    print(f"buyprice: {m.group(1)[:300]}")
for m in re.finditer(r'metalname\s*=\s*new\s+Array\(([^)]*)\)', src):
    print(f"metalname: {m.group(1)[:300]}")
for m in re.finditer(r'sellprice\s*=\s*new\s+Array\(([^)]*)\)', src):
    print(f"sellprice: {m.group(1)[:300]}")

# 搜索 AJAX URL
for m in re.finditer(r'["\']([^"\']*(?:getGold|getPrice|getMarket|goldprice|metal)[^"\']*)["\']', src, re.I):
    print(f"URL: {m.group(1)}")

# 搜索积存金相关 JSP
urls = set(re.findall(r'["\'](/icbc/[^"\']*\.jsp[^"\']*)["\']', src))
for u in sorted(urls):
    if any(k in u.lower() for k in ['gold','metal','price','market']):
        print(f"JSP: {u}")

# KColl
idx = src.find('KColl')
if idx >= 0:
    print(f"\nKColl:")
    print(src[idx:idx+500])
