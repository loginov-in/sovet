"""Browser acceptance check for operator-assisted password recovery on test data."""
import os
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright


BASE = "http://127.0.0.1:8000"
USER = "browser-recovery-user"
OLD_PASSWORD = "browser-old-password-1234"
NEW_PASSWORD = "browser-new-password-1234"


def cli(*args, input=None):
    return subprocess.run((sys.executable, "-m", "flask", "--app", "app:create_app", *args),
                          input=input, text=True, capture_output=True, check=True).stdout.strip()


def sign_in(page, login, password):
    page.goto(BASE + "/login")
    page.locator("#login").fill(login)
    page.locator("#password").fill(password)
    page.locator("button[type=submit]").click()


for attempt in range(25):
    try:
        urllib.request.urlopen(BASE + "/health", timeout=1).close()
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError("App unavailable")

cli("create-account", "--login", USER, input=OLD_PASSWORD + "\n" + OLD_PASSWORD + "\n")
cli("create-organization", "--name", "Recovery test school", "--slug", "recovery-test", "--owner-login", USER)

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.getenv("SOVET_CHROMIUM_BINARY"))
    operator = browser.new_page(viewport={"width": 390, "height": 844})
    sign_in(operator, USER, OLD_PASSWORD)
    operator.wait_for_url("**/workspace")
    operator.locator("button.space").first.click()
    operator.wait_for_url("**/workspace/*")
    workspace = operator.url

    user = browser.new_page(viewport={"width": 320, "height": 844})
    user.goto(BASE + "/login")
    user.get_by_role("link", name="Забыли пароль?").click()
    user.get_by_label("Логин", exact=True).fill(USER)
    user.get_by_role("button", name="Запросить восстановление").click()
    expect(user.get_by_role("status")).to_contain_text("Если такой аккаунт есть")
    assert user.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    operator.goto(workspace + "/members?tab=recovery")
    expect(operator.get_by_role("heading", name="Запросы на восстановление доступа")).to_be_visible()
    expect(operator.locator(".team-invitation").get_by_text(USER).first).to_be_visible()

    code = cli("issue-reset-code", "--login", USER)
    user.get_by_role("link", name="У меня есть код").click()
    user.get_by_label("Логин", exact=True).fill(USER)
    user.get_by_label("Код восстановления").fill(code)
    user.get_by_label("Новый пароль", exact=True).fill(NEW_PASSWORD)
    user.get_by_label("Повторите пароль").fill(NEW_PASSWORD)
    user.get_by_role("button", name="Сохранить новый пароль").click()
    expect(user.get_by_role("heading", name="Пароль изменён")).to_be_visible()
    assert user.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    user.goto(BASE + "/workspace")
    user.wait_for_url("**/login**")
    operator.goto(workspace)
    operator.wait_for_url("**/login**")
    sign_in(user, USER, NEW_PASSWORD)
    user.wait_for_url("**/workspace")
    browser.close()

print("Browser recovery workflow passed")
