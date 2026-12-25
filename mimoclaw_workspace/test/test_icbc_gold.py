"""测试爬取工行积存金价格 — 仅供测试（使用 Edge）"""

from selenium import webdriver
from selenium.webdriver.edge.service import Service
from selenium.webdriver.edge.options import Options
from selenium.webdriver.common.by import By
import time

TARGET_URL = "https://mybank.icbc.com.cn/icbc/newperbank/perbank3/frame/frame_index.jsp"
XPATH = "/html/body/div[5]/div[2]/div[1]/div[2]/div/div[4]/div/ul/li[1]"

def main():
    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--window-size=1920,1080")
    opts.add_argument("--ignore-certificate-errors")
    opts.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 Edg/125.0.0.0"
    )

    print("启动 Edge...")
    driver = webdriver.Edge(options=opts)

    try:
        print(f"访问: {TARGET_URL}")
        driver.get(TARGET_URL)
        time.sleep(5)

        print(f"\n当前 URL: {driver.current_url}")
        print(f"页面标题: {driver.title}")

        # 列出 frame
        frames = driver.find_elements(By.TAG_NAME, "frame")
        iframes = driver.find_elements(By.TAG_NAME, "iframe")
        print(f"Frame: {len(frames)}, Iframe: {len(iframes)}")
        for i, f in enumerate(frames):
            print(f"  frame[{i}]: src={f.get_attribute('src')}")
        for i, f in enumerate(iframes):
            print(f"  iframe[{i}]: src={f.get_attribute('src')}")

        # 打印源码
        src = driver.page_source
        print(f"\n源码长度: {len(src)}")
        print("源码前1500字符:")
        print(src[:1500])

        # 主页面找目标
        print(f"\n尝试 XPath: {XPATH}")
        try:
            el = driver.find_element(By.XPATH, XPATH)
            print(f"找到! text={el.text}")
        except Exception as e:
            print(f"主页面未找到: {e}")

        # 遍历 frame
        for i, f in enumerate(frames):
            try:
                driver.switch_to.default_content()
                driver.switch_to.frame(f)
                print(f"\n--- frame[{i}] ---")
                src2 = driver.page_source
                print(f"  长度: {len(src2)}")
                print(f"  前500: {src2[:500]}")
                try:
                    el = driver.find_element(By.XPATH, XPATH)
                    print(f"  找到! text={el.text}")
                except:
                    body = driver.find_element(By.TAG_NAME, "body").text
                    if any(k in body for k in ["积存金", "金价", "黄金", "Au"]):
                        print(f"  发现关键词: {body[:300]}")
                    else:
                        print(f"  未找到目标")
            except Exception as e:
                print(f"  frame[{i}] 失败: {e}")

        # 也遍历 iframe
        driver.switch_to.default_content()
        for i, f in enumerate(iframes):
            try:
                driver.switch_to.frame(f)
                print(f"\n--- iframe[{i}] ---")
                src2 = driver.page_source
                print(f"  长度: {len(src2)}")
                print(f"  前500: {src2[:500]}")
                try:
                    el = driver.find_element(By.XPATH, XPATH)
                    print(f"  找到! text={el.text}")
                except:
                    body = driver.find_element(By.TAG_NAME, "body").text
                    if any(k in body for k in ["积存金", "金价", "黄金", "Au"]):
                        print(f"  发现关键词: {body[:300]}")
                    else:
                        print(f"  未找到目标")
                driver.switch_to.default_content()
            except Exception as e:
                print(f"  iframe[{i}] 失败: {e}")
                driver.switch_to.default_content()

    finally:
        driver.quit()
        print("\n已关闭")

if __name__ == "__main__":
    main()
