from playwright.sync_api import sync_playwright
import time
import urllib.request

for attempt in range(30):
    try:
        urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=1)
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError("App unavailable")

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto("http://127.0.0.1:8000/register")
    page.locator("#email").fill("browser@example.com")
    page.locator("#password").fill("browser-password-1234")
    page.locator("#password_confirm").fill("browser-password-1234")
    page.locator("button[type=submit]").click()
    page.wait_for_url("**/workspace")
    page.locator("button", has_text="Выйти").click()
    page.wait_for_url("**/login")
    browser.close()
