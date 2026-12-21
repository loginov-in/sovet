from playwright.sync_api import expect, sync_playwright
import os
import re
import time
import urllib.request
from zipfile import ZipFile

for attempt in range(30):
    try:
        urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=1)
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError("App unavailable")

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.getenv("SOVET_CHROMIUM_BINARY"))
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
            expected = ("rgb(255, 255, 255)" if selected == "light" else "rgb(30, 30, 37)") if section == "settings" else ("rgb(246, 247, 249)" if selected == "light" else "rgb(20, 20, 25)")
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
    for width in (320, 390, 430, 768):
        page.set_viewport_size({"width": width, "height": 844})
        for path in ("", "/inbox", "/tasks", "/boards", "/more", "/settings", "/organization"):
            page.goto(base + path)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (width, path)
        page.goto(base + "/more")
        assert page.get_by_role("link", name="Безопасность и вход").is_visible()
        assert page.get_by_role("link", name="Моя организация", exact=True).last.is_visible()
    page.set_viewport_size({"width":390,"height":844})
    page.goto(base + "/members")
    page.locator("#team-search").fill("no matching participant")
    assert page.locator("#team-no-results").is_visible()
    page.locator("#team-search").fill("")
    page.get_by_role("button",name="Новое приглашение",exact=True).click()
    assert page.locator("#create-invite").is_visible()
    page.keyboard.press("Escape")
    assert not page.locator("#create-invite").is_visible()
    page.goto(base + "/members?tab=invites")
    assert page.locator(".team-tabs a[aria-current=page]").inner_text().startswith("Приглашения")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    # The initiative inbox remains usable on a phone and by keyboard.
    bank = base + "/initiatives"
    page.goto(bank)
    expect(page.get_by_role("heading", name="Предложений пока нет")).to_be_visible()
    page.get_by_role("button", name="Открыть приём идей").click()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.get_by_role("button", name="Скопировать ссылку на форму").click()
    expect(page.locator("[data-idea-copy-status]")).to_have_text("Ссылка скопирована.")
    public_url = page.evaluate("navigator.clipboard.readText()")
    visitor = browser.new_page()
    visitor.goto(public_url)
    idea_title = "Уголок для чтения в школьной библиотеке"
    visitor.locator("[name=title]").fill(idea_title)
    visitor.locator("[name=description]").fill("Тестовое предложение для проверки списка.")
    visitor.locator("button[type=submit]").click()
    expect(visitor.get_by_text("Идея отправлена")).to_be_visible()
    visitor.close()
    for width in (320, 390, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        page.goto(bank)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
        expect(page.get_by_role("link", name=re.compile(idea_title))).to_be_visible()
    page.get_by_role("link", name="Принятые 0").click()
    expect(page.get_by_text("Нет предложений с этим статусом")).to_be_visible()
    page.get_by_role("link", name="Показать все предложения").click()
    page.get_by_role("link", name=re.compile(idea_title)).focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", name=idea_title)).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})

    # Guests with no SOVET session can apply from the chat link.
    page.goto(base + "/events/new")
    page.get_by_label("Название", exact=True).fill("Волонтёрская встреча")
    page.get_by_label("Описание", exact=True).fill("Актовый зал")
    page.get_by_label("Начало по Москве").fill("2099-12-20T14:30")
    page.get_by_label("Запись до (по Москве)").fill("2099-12-20T13:00")
    page.get_by_label("Принимать заявки без аккаунта").check()
    page.get_by_role("button", name="Создать и открыть запись").click()
    invitation_preview = page.locator("[data-invitation-text]")
    button = page.get_by_role("button", name="Скопировать приглашение")
    assert button.is_visible()
    assert not invitation_preview.is_visible()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    button.click()
    expect(page.locator("[data-copy-status]")).to_have_text("Приглашение скопировано.")
    invite = page.evaluate("navigator.clipboard.readText()")
    assert not invitation_preview.is_visible()
    page.get_by_text("Посмотреть текст", exact=True).click()
    assert invitation_preview.is_visible()
    assert invite == invitation_preview.text_content()
    for width in (320, 390, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), width
    page.set_viewport_size({"width": 390, "height": 844})
    link = re.search(r"http://127\.0\.0\.1:8000/events/guest/[A-Za-z0-9_-]+", invite).group(0)
    guest = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    guest.emulate_media(color_scheme="dark")
    guest.goto(link)
    assert guest.get_by_role("heading", name="Волонтёрская встреча").is_visible()
    for width in (320, 390):
        guest.set_viewport_size({"width": width, "height": 844})
        assert guest.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    guest.emulate_media(color_scheme="light")
    guest.get_by_label("Имя и фамилия").fill("Анна Примерова")
    guest.get_by_role("button", name="Подать заявку").click()
    assert "ждёт подтверждения" in guest.locator("[role=status]").inner_text()
    page.reload()
    confirmed = page.get_by_role("tab", name="Записались (0)")
    applications = page.get_by_role("tab", name="Заявки гостей")
    assert confirmed.get_attribute("aria-selected") == "true"
    assert applications.get_attribute("aria-selected") == "false"
    confirmed.focus()
    page.keyboard.press("ArrowRight")
    assert applications.get_attribute("aria-selected") == "true"
    assert page.get_by_role("tabpanel", name="Заявки гостей").is_visible()
    page.get_by_role("button", name="Подтвердить", exact=True).click()
    assert page.get_by_role("tab", name="Записались (1)").get_attribute("aria-selected") == "true"
    guest.reload()
    expect(guest.get_by_role("status")).to_contain_text("Ты записан")
    assert guest.locator(".guest-event-state--confirmed").is_visible()
    with page.expect_download() as downloaded:
        page.get_by_role("link", name="Скачать Excel").click()
    with ZipFile(downloaded.value.path()) as workbook:
        assert "Анна Примерова" in workbook.read("xl/sharedStrings.xml").decode()
    guest.close()

    # Winter opens over the current workspace and restores focus on Escape.
    page.emulate_media(reduced_motion="reduce")
    page.goto(base)
    page.locator("html").evaluate("(el) => el.classList.add('identity-winter')")
    page.locator(".winter-top-link").click()
    page.locator("#winter-dialog[open]").wait_for()
    assert page.url == base
    page.locator("#winter-dialog [data-we-gift]").click()
    assert page.locator("#winter-dialog [data-we-wish]").is_visible()
    page.locator("#winter-dialog .we-dot").nth(1).click()
    page.locator("#winter-dialog [data-we-scene='1']").wait_for()
    page.locator('#winter-dialog .egg-vi').click()
    assert 'Пасхалка найдена' in page.locator('#winter-dialog [data-we-toast]').inner_text()
    page.locator('#winter-dialog .we-dot').nth(4).click()
    page.locator('#winter-dialog [data-we-scene="4"]').wait_for()
    assert '1 из 3' in page.locator('#winter-dialog [data-we-progress]').inner_text()
    page.keyboard.press("Escape")
    page.locator("#winter-dialog").wait_for(state="hidden")

    page.goto("http://127.0.0.1:8000/workspace")
    page.locator("button", has_text="Выйти").click()
    page.wait_for_url("**/login")
    browser.close()
