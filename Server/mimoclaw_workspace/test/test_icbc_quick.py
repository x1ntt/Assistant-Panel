"""快速探测工行页面"""
from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.common.by import By
import time

opts = Options()
opts.add_argument("--headless=new")
opts.add_argument("--no-sandbox")
opts.add_argument("--window-size=1920,1080")
opts.add_argument("--disable-gpu")
opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0")

driver = webdriver.Edge(options=opts)
try:
    driver.set_page_load_timeout(30)
    driver.get("https://mybank.icbc.com.cn/icbc/newperbank/perbank3/frame/frame_index.jsp")
    time.sleep(10)
    driver.save_screenshot(r"D:\1\mimoclaw_workspace\icbc_ss.png")
    print("截图已保存")
    
    # 只看主页面源码中的关键词
    src = driver.page_source
    for kw in ["积存金","金价","黄金","gold","Au","price","买入","牌价","实时","元/克"]:
        idx = src.find(kw)
        if idx >= 0:
            print(f"\n[{kw}] at {idx}: ...{src[max(0,idx-80):idx+120]}...")
    
    # 页面文本
    txt = driver.find_element(By.TAG_NAME,"body").text[:2000]
    print(f"\n页面文本:\n{txt}")
finally:
    driver.quit()
