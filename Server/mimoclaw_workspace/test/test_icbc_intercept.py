"""用 Selenium 拦截网络请求找金价API"""
from selenium import webdriver
from selenium.webdriver.edge.options import Options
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

# 启用网络日志
driver.execute_cdp_cmd("Network.enable", {})

captured_urls = []

try:
    driver.set_page_load_timeout(25)
    driver.get("https://mybank.icbc.com.cn/icbc/newperbank/perbank3/frame/frame_index.jsp")
    time.sleep(8)

    # 获取网络日志
    logs = driver.get_log("performance")
    for entry in logs:
        msg = json.loads(entry["message"])["message"]
        if msg["method"] == "Network.requestWillBeSent":
            url = msg["params"]["request"]["url"]
            if any(k in url.lower() for k in ["price","gold","metal","market","行情","积存"]):
                captured_urls.append(url)
                print(f"API: {url}")

    print(f"\n总共捕获 {len(captured_urls)} 个相关请求")

    # 也尝试直接在 JS 中查找数据
    result = driver.execute_script("""
        // 查找 buyprice 数组
        var result = {};
        try { result.buyprice = buyprice ? buyprice.toString().substring(0,500) : 'undefined'; } catch(e) {}
        try { result.sellprice = sellprice ? sellprice.toString().substring(0,500) : 'undefined'; } catch(e) {}
        try { result.metalname = metalname ? metalname.toString().substring(0,500) : 'undefined'; } catch(e) {}
        try { result.prodcode = prodcode ? prodcode.toString().substring(0,500) : 'undefined'; } catch(e) {}
        // 查找所有全局变量中的价格数据
        try {
            var icoll = KColl.getIndexedCollection("market");
            result.marketSize = icoll.size();
            if (icoll.size() > 0) {
                result.firstItem = JSON.stringify(icoll.getAt(0)).substring(0,500);
            }
        } catch(e) { result.kcollError = e.message; }
        return result;
    """)
    print(f"\nJS 变量:")
    for k, v in result.items():
        print(f"  {k}: {v}")

finally:
    driver.quit()
