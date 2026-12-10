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
    page.goto("http://127.0.0.1:8000/login")
    page.locator("#login").fill("browser-user")
    page.locator("#password").fill("browser-password-1234")
    page.locator("button[type=submit]").click()
    page.wait_for_url("**/workspace")
    page.locator("form").filter(has=page.locator("button.space")).locator("button.space").first.click()
    page.wait_for_url("**/workspace/*")
    base = page.url
    # Hold the deferred UI script to verify the theme is already correct before it runs.
    page.route("**/static/panel.js", lambda route: route.abort())
    for selected, system in [("light", "dark"), ("dark", "light")]:
        page.emulate_media(color_scheme=system)
        page.evaluate("(theme) => localStorage.setItem('sovet-theme', theme)", selected)
        for section in ("settings", "inbox", "tasks", "boards", "more"):
            page.goto(base + "/" + section)
            assert page.locator("html").get_attribute("data-theme") == selected
            expected = "rgb(246, 247, 249)" if selected == "light" else "rgb(20, 20, 25)"
            assert page.locator("body").evaluate("(el) => getComputedStyle(el).backgroundColor") == expected
    page.unroute("**/static/panel.js")
    page.goto(base + "/settings?tab=appearance")
    page.locator("[data-theme-picker]").select_option("light")
    page.goto(base + "/inbox")
    assert page.locator("html").get_attribute("data-theme") == "light"
    page.goto(base + "/organization")
    assert page.locator(".settings-sidebar").count() == 1
    assert page.locator(".sidebar, .topbar, .tabbar").count() == 0
    page.get_by_role("button", name="Изменить название", exact=True).click()
    assert page.locator("#edit-org-name").is_visible()
    page.keyboard.press("Escape")
    assert not page.locator("#edit-org-name").is_visible()
    page.locator(".settings-return").click()
    page.wait_for_url(base)
    page.goto("http://127.0.0.1:8000/workspace")
    page.locator("button", has_text="Выйти").click()
    page.wait_for_url("**/login")
    browser.close()
