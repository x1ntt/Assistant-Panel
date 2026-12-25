"""深度探测工行页面积存金数据"""

from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.common.by import By
import time, os

TARGET_URL = "https://mybank.icbc.com.cn/icbc/newperbank/perbank3/frame/frame_index.jsp"
OUT_DIR = r"D:\1\mimoclaw_workspace"

def main():
    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1920,1080")
    opts.add_argument("--ignore-certificate-errors")
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 Edg/125.0.0.0")

    driver = webdriver.Edge(options=opts)

    try:
        driver.get(TARGET_URL)
        time.sleep(8)

        # 截图
        ss_path = os.path.join(OUT_DIR, "icbc_screenshot.png")
        driver.save_screenshot(ss_path)
        print(f"截图已保存: {ss_path}")

        # 搜索整个源码中的金价关键词
        src = driver.page_source
        keywords = ["积存金", "金价", "黄金", "Au", "gold", "price", "买入", "卖出", "实时"]
        print(f"\n页面源码长度: {len(src)}")
        for kw in keywords:
            idx = src.lower().find(kw.lower())
            if idx >= 0:
                snippet = src[max(0, idx-100):idx+200]
                print(f"\n找到 '{kw}' at {idx}:")
                print(f"  ...{snippet}...")

        # 搜索所有 AJAX/fetch URL
        print("\n--- 搜索 AJAX URL ---")
        import re
        urls = re.findall(r'(https?://[^\s"\'<>]+(?:gold|price|au|rate|牌价|积存)[^\s"\'<>]*)', src, re.IGNORECASE)
        for u in urls:
            print(f"  {u}")

        # 搜索 script 标签中的金价相关代码
        scripts = driver.find_elements(By.TAG_NAME, "script")
        print(f"\n--- Script 标签: {len(scripts)} ---")
        for i, s in enumerate(scripts):
            text = s.get_attribute("innerHTML") or ""
            if any(k in text for k in ["积存金", "金价", "黄金", "gold", "Au", "price", "牌价"]):
                print(f"\nscript[{i}] 包含关键词:")
                print(text[:500])

        # 查看所有可见文本
        print("\n--- 页面可见文本 (前3000字符) ---")
        body_text = driver.find_element(By.TAG_NAME, "body").text
        print(body_text[:3000])

        # 检查所有 div 的 id 和 class
        print("\n--- 有 id 的 div (前50个) ---")
        divs = driver.find_elements(By.CSS_SELECTOR, "div[id]")
        for d in divs[:50]:
            did = d.get_attribute("id")
            dcls = d.get_attribute("class")
            dtext = d.text[:80] if d.text else ""
            if dtext.strip():
                print(f"  #{did} .{dcls}: {dtext}")

    finally:
        driver.quit()

if __name__ == "__main__":
    main()
