"""最后尝试：等更久让数据加载，然后执行JS取数据"""
from selenium import webdriver
from selenium.webdriver.edge.options import Options
import time, json

opts = Options()
opts.add_argument("--headless=new")
opts.add_argument("--no-sandbox")
opts.add_argument("--disable-blink-features=AutomationControlled")
opts.add_argument("--window-size=1920,1080")
opts.add_argument("--disable-extensions")
opts.add_argument("--disable-background-networking")
opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0 Edg/125.0.0.0")

driver = webdriver.Edge(options=opts)
driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
    "source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
})

try:
    # 不设 page_load_timeout，让它慢慢加载
    driver.get("https://mybank.icbc.com.cn/icbc/newperbank/perbank3/frame/frame_index.jsp")
    
    # 等待 20 秒让数据加载
    print("等待 20 秒...")
    time.sleep(20)
    
    driver.save_screenshot(r"D:\1\mimoclaw_workspace\icbc_final.png")
    print("截图已保存")

    # 执行 JS 获取数据
    result = driver.execute_script("""
        var r = {};
        try { r.buyprice = typeof buyprice !== 'undefined' ? JSON.stringify(buyprice).substring(0,2000) : 'undef'; } catch(e) { r.buyprice = 'err:'+e.message; }
        try { r.sellprice = typeof sellprice !== 'undefined' ? JSON.stringify(sellprice).substring(0,2000) : 'undef'; } catch(e) { r.sellprice = 'err:'+e.message; }
        try { r.metalname = typeof metalname !== 'undefined' ? JSON.stringify(metalname).substring(0,2000) : 'undef'; } catch(e) { r.metalname = 'err:'+e.message; }
        try { r.prodcode = typeof prodcode !== 'undefined' ? JSON.stringify(prodcode).substring(0,2000) : 'undef'; } catch(e) { r.prodcode = 'err:'+e.message; }
        try { r.upordown = typeof upordown !== 'undefined' ? JSON.stringify(upordown).substring(0,2000) : 'undef'; } catch(e) { r.upordown = 'err:'+e.message; }
        return r;
    """)
    print("\nJS 变量:")
    for k, v in result.items():
        print(f"  {k}: {v[:500]}")

    # 遍历所有 iframe
    iframes = driver.find_elements(By.TAG_NAME, "iframe")
    print(f"\nIframes: {len(iframes)}")
    for i, f in enumerate(iframes):
        src = f.get_attribute("src") or ""
        try:
            driver.switch_to.frame(f)
            time.sleep(2)
            body = driver.find_element(By.TAG_NAME, "body").text[:500]
            if body.strip() and len(body.strip()) > 10:
                print(f"\niframe[{i}] ({src[:80]}):")
                print(f"  {body[:300]}")
                # 搜索金价
                for kw in ["积存金","Au","买入","卖出","元/克","price"]:
                    if kw in body:
                        print(f"  *** 包含 '{kw}' ***")
            driver.switch_to.default_content()
        except:
            driver.switch_to.default_content()

finally:
    driver.quit()
