"""精确获取工行贵金属数据"""
from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.common.by import By
import time, json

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
    # 直接访问带 serviceId 的 URL
    url = "https://mybank.icbc.com.cn/icbc/newperbank/perbank3/frame/frame_index.jsp?serviceId=PBL200603"
    driver.set_page_load_timeout(25)
    driver.get(url)
    time.sleep(12)

    driver.save_screenshot(r"D:\1\mimoclaw_workspace\icbc_gold.png")
    print("截图已保存")

    # 尝试在 JS 中获取数据
    result = driver.execute_script("""
        var r = {};
        try { r.buyprice = typeof buyprice !== 'undefined' ? buyprice.toString().substring(0,1000) : 'undef'; } catch(e) { r.buyprice = 'err:'+e.message; }
        try { r.sellprice = typeof sellprice !== 'undefined' ? sellprice.toString().substring(0,1000) : 'undef'; } catch(e) { r.sellprice = 'err:'+e.message; }
        try { r.metalname = typeof metalname !== 'undefined' ? metalname.toString().substring(0,1000) : 'undef'; } catch(e) { r.metalname = 'err:'+e.message; }
        try { r.prodcode = typeof prodcode !== 'undefined' ? prodcode.toString().substring(0,1000) : 'undef'; } catch(e) { r.prodcode = 'err:'+e.message; }
        return r;
    """)
    print("\nJS 变量:")
    for k, v in result.items():
        print(f"  {k}: {v[:300]}")

    # 遍历 iframe 找积存金
    iframes = driver.find_elements(By.TAG_NAME, "iframe")
    print(f"\nIframes: {len(iframes)}")
    for i, f in enumerate(iframes):
        src = f.get_attribute("src") or ""
        if "PBL200603" in src or "gold" in src.lower() or "积存" in src:
            print(f"  iframe[{i}] 匹配! src={src[:200]}")
            try:
                driver.switch_to.frame(f)
                time.sleep(3)
                body = driver.find_element(By.TAG_NAME, "body").text[:1000]
                print(f"  内容: {body}")
                # 尝试找价格元素
                els = driver.find_elements(By.CSS_SELECTOR, "[class*=price],[class*=gold],[id*=price],[id*=gold]")
                for el in els:
                    print(f"  元素: tag={el.tag_name} text={el.text[:100]}")
                driver.switch_to.default_content()
            except Exception as e:
                print(f"  失败: {e}")
                driver.switch_to.default_content()

    # 也搜索整个页面文本
    txt = driver.find_element(By.TAG_NAME, "body").text
    for kw in ["积存金", "Au99.99", "买入", "卖出", "元/克"]:
        idx = txt.find(kw)
        if idx >= 0:
            print(f"\n文本中找到 '{kw}': {txt[max(0,idx-50):idx+100]}")

finally:
    driver.quit()
