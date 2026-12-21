"""Synthetic mobile enrollment from invitation sheet to first sign-in."""
import os
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright


BASE = "http://127.0.0.1:8000"
ADMIN = "enrollment-browser-owner"
PASSWORD = "browser-only-password-456"


def cli(*args, input=None):
    command = (sys.executable, "-m", "flask", "--app", "app:create_app", *args)
    return subprocess.run(command, input=input, text=True, capture_output=True, check=True).stdout


def sign_in(page, name):
    page.goto(BASE + "/login")
    page.locator("#login").fill(name)
    page.locator("#password").fill(PASSWORD)
    page.locator("button[type=submit]").click()
    page.wait_for_url("**/workspace")


for _ in range(25):
    try:
        urllib.request.urlopen(BASE + "/health", timeout=1).close()
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError("App unavailable")

cli("create-account", "--login", ADMIN, input=PASSWORD + "\n" + PASSWORD + "\n")
cli("create-organization", "--name", "Тестовая школа", "--slug", "enrollment-browser", "--owner-login", ADMIN)
cli("shell", input="from sqlalchemy import select\nfrom app import db\nfrom models import Organization,CouncilUnit,CouncilPosition\nfrom council import seed_structure\noid=db.session.scalar(select(Organization.id).where(Organization.slug=='enrollment-browser'))\nseed_structure(oid, 'simple')\nunit=CouncilUnit(organization_id=oid,name='Медиа')\ndb.session.add(unit)\ndb.session.flush()\ndb.session.add(CouncilPosition(organization_id=oid,unit_id=unit.id,name='Редактор'))\ndb.session.commit()\n")

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.getenv("SOVET_CHROMIUM_BINARY"))
    admin = browser.new_page(viewport={"width": 390, "height": 844})
    sign_in(admin, ADMIN)
    admin.locator("button.space").first.click()
    admin.wait_for_url("**/workspace/*")
    workspace = admin.url
    admin.goto(workspace + "/members")
    admin.get_by_role("button", name="Новое приглашение").click()
    admin.get_by_text("По ссылке", exact=True).click()
    expect(admin.get_by_role("button", name="Создать код")).not_to_be_visible()
    admin.get_by_role("button", name="Создать ссылку").click()
    link = admin.locator(".invite-code").inner_text()
    assert link.startswith(BASE + "/enroll/")

    def apply(first_name):
        page = browser.new_page(viewport={"width": 320, "height": 844})
        page.goto(link)
        if os.getenv("SOVET_ENROLLMENT_SCREENSHOTS") and first_name == "Первый":
            page.set_viewport_size({"width":390, "height":844})
            expect(page.get_by_label("Должность", exact=True)).to_be_disabled()
            page.screenshot(path="/tmp/sovet-enroll-form.png", full_page=True)
            page.set_viewport_size({"width":320, "height":844})
        page.get_by_label("Имя", exact=True).fill(first_name)
        page.get_by_label("Фамилия", exact=True).fill("Тестовый")
        role = page.get_by_label("Должность", exact=True)
        unit = page.get_by_label("Министерство", exact=True)
        expect(role).to_be_disabled()
        unit.select_option(label="Медиа")
        role.select_option(label="Редактор")
        unit.select_option(label="Совет")
        expect(role).to_have_value("")
        assert role.locator("option", has_text="Редактор").count() == 0
        role.select_option(label="Участник")
        if first_name == "Первый":
            page.get_by_label("Имя", exact=True).fill("   ")
            page.get_by_role("button", name="Отправить заявку").click()
            expect(page.get_by_role("alert")).to_be_visible()
            expect(role.locator("option:checked")).to_have_text("Участник")
            expect(unit.locator("option:checked")).to_have_text("Совет")
            expect(page.get_by_label("Фамилия", exact=True)).to_have_value("Тестовый")
            page.get_by_label("Имя", exact=True).fill(first_name)
        for width in (320, 390, 1440):
            page.set_viewport_size({"width":width, "height":844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.set_viewport_size({"width":390, "height":844})
        page.get_by_role("button", name="Отправить заявку").click()
        expect(page.get_by_role("heading", name="Заявка на рассмотрении")).to_be_visible()
        expect(page.get_by_text("Открой её позже в том же браузере.")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if os.getenv("SOVET_ENROLLMENT_SCREENSHOTS") and first_name == "Первый":
            page.screenshot(path="/tmp/sovet-enroll-status.png", full_page=True)
        return page

    fallback = browser.new_context(java_script_enabled=False)
    fallback_page = fallback.new_page()
    fallback_page.goto(link)
    expect(fallback_page.get_by_label("Министерство и должность")).to_be_visible()
    fallback_page.get_by_label("Министерство и должность").select_option(label="Совет · Участник")
    fallback.close()
    a, b = apply("Первый"), apply("Второй")
    admin.goto(workspace + "/members?tab=enrollment")
    admin.get_by_label("Выбрать все показанные").check()
    admin.get_by_role("button", name="Одобрить выбранные").click()
    expect(admin.get_by_text("Обработано заявок: 2.")).to_be_visible()
    a.get_by_role("link", name="Проверить статус").click()
    b.reload()
    expect(b.get_by_role("heading", name="Заявка одобрена")).to_be_visible()
    username = a.locator("p > strong").inner_text()
    another = browser.new_page()
    another.goto(link)
    expect(another.get_by_text(username)).to_have_count(0)
    a.get_by_label("Новый пароль", exact=True).fill(PASSWORD)
    a.get_by_label("Повтори пароль", exact=True).fill(PASSWORD)
    a.get_by_role("button", name="Создать пароль").click()
    expect(a.get_by_role("heading", name="Аккаунт готов")).to_be_visible()
    sign_in(a, username)
    a.locator("button.space").first.click()
    a.wait_for_url("**/workspace/*")
    admin.goto(workspace + "/council")
    expect(admin.get_by_text("Первый Тестовый", exact=True).filter(visible=True).first).to_be_visible()
    browser.close()

print("Browser enrollment passed: 390px admin, 320px applicant, bulk review, private activation and first login")
