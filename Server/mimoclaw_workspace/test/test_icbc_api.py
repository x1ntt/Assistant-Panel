"""搜索工行页面中的金价数据接口"""
from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.common.by import By
import time, re, json

opts = Options()
opts.add_argument("--headless=new")
opts.add_argument("--no-sandbox")
opts.add_argument("--disable-blink-features=AutomationControlled")
opts.add_argument("--window-size=1920,1080")
opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0 Edg/125.0.0.0")

driver = webdriver.Edge(options=opts)
driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
    "source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
})

try:
    driver.set_page_load_timeout(30)
    driver.get("https://mybank.icbc.com.cn/icbc/newperbank/perbank3/frame/frame_index.jsp")
    time.sleep(10)

    src = driver.page_source

    # 1. 找 buyprice/sellprice/metalname 的赋值
    print("=== buyprice/sellprice/metalname ===")
    for pattern in [r'buyprice\s*[=\[]', r'sellprice\s*[=\[]', r'metalname\s*[=\[]']:
        for m in re.finditer(pattern, src):
            snippet = src[m.start():m.start()+300]
            print(f"  {snippet[:300]}")
            print()

    # 2. 找 AJAX URL
    print("=== AJAX/fetch URL ===")
    for m in re.finditer(r'["\']([^"\']*(?:gold|metal|price|market|行情|贵金属)[^"\']*)["\']', src, re.IGNORECASE):
        print(f"  {m.group(1)}")

    # 3. 找所有 /icbc/ 开头的 URL
    print("\n=== /icbc/ URLs (前20) ===")
    urls = set(re.findall(r'["\'](/icbc/[^"\']+)["\']', src))
    for u in sorted(urls)[:20]:
        print(f"  {u}")

    # 4. 搜索 KColl / market 相关代码
    print("\n=== KColl/market 代码 ===")
    for m in re.finditer(r'(KColl|market|getIndexedCollection)', src):
        snippet = src[max(0,m.start()-50):m.start()+200]
        print(f"  {snippet[:250]}")
        print()

    # 5. 搜索积存金页面 URL
    print("\n=== 积存金相关 URL ===")
    for m in re.finditer(r'["\']([^"\']*(?:gold|mygold|积存)[^"\']*)["\']', src, re.IGNORECASE):
        print(f"  {m.group(1)}")

    # 6. 尝试访问积存金页面
    print("\n=== 尝试访问积存金页面 ===")
    gold_url = "https://mybank.icbc.com.cn/icbc/newperbank/perbank3/financialproducts/finance_mygold.jsp"
    driver.get(gold_url)
    time.sleep(8)
    driver.save_screenshot(r"D:\1\mimoclaw_workspace\icbc_gold_page.png")
    gold_src = driver.page_source
    print(f"积存金页面长度: {len(gold_src)}")
    
    # 搜索价格数据
    for kw in ["积存金","金价","买入价","卖出价","实时","元/克","price","gold"]:
        idx = gold_src.find(kw)
        if idx >= 0:
            print(f"\n[{kw}] at {idx}:")
            print(f"  {gold_src[max(0,idx-100):idx+200]}")

    # 搜索数字模式（可能是价格）
    prices = re.findall(r'(\d{3,4}\.\d{2})', gold_src)
    if prices:
        print(f"\n=== 可能的价格数字: {prices[:20]} ===")

finally:
    driver.quit()
