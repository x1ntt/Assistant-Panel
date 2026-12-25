"""绕过工行检测，尝试获取积存金数据"""
from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.common.by import By
import time

opts = Options()
opts.add_argument("--headless=new")
opts.add_argument("--no-sandbox")
opts.add_argument("--disable-blink-features=AutomationControlled")
opts.add_argument("--disable-dev-shm-usage")
opts.add_argument("--window-size=1920,1080")
opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 Edg/125.0.0.0")

driver = webdriver.Edge(options=opts)

# 注入脚本绕过检测
driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
    "source": """
        Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
        Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN','zh','en']});
        Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
        window.chrome = {runtime: {}};
    """
})

try:
    driver.set_page_load_timeout(30)
    driver.get("https://mybank.icbc.com.cn/icbc/newperbank/perbank3/frame/frame_index.jsp")
    time.sleep(10)
    
    driver.save_screenshot(r"D:\1\mimoclaw_workspace\icbc_ss2.png")
    print("截图已保存")
    
    src = driver.page_source
    # 搜索金价关键词
    for kw in ["积存金","金价","黄金","gold","Au","price","买入","牌价","元/克","实时"]:
        idx = src.find(kw)
        if idx >= 0:
            print(f"\n[{kw}] at {idx}:")
            print(f"  {src[max(0,idx-100):idx+200]}")
    
    # 页面文本
    txt = driver.find_element(By.TAG_NAME,"body").text[:3000]
    print(f"\n页面文本:\n{txt}")

finally:
    driver.quit()
