"""Exercise both school sheets with real HTTP on a disposable database."""
import re
import subprocess
import sys

from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:8000"
FIXTURE = """
from sqlalchemy import select
from app import create_app, db
from models import User, Organization, Membership
app = create_app()
with app.app_context():
    user = db.session.scalar(select(User).where(User.email == "browser-user"))
    org = Organization(slug="browser-sheets", name="Тестовая школа", public_ideas_enabled=True)
    db.session.add(org)
    db.session.flush()
    db.session.add(Membership(organization_id=org.id, user_id=user.id, role="owner"))
    db.session.commit()
    print(org.id)
"""
org_id = subprocess.check_output([sys.executable, "-c", FIXTURE], text=True).strip()
editor_url = f"{BASE}/workspace/{org_id}/website"
public_url = BASE + "/website/school/browser-sheets"

with sync_playwright() as p:
    browser = p.chromium.launch()
    admin = browser.new_page(viewport={"width": 1440, "height": 900})
    admin.goto(BASE + "/login")
    admin.locator("#login").fill("browser-user")
    admin.locator("#password").fill("browser-password-1234")
    admin.locator("button[type=submit]").click()
    admin.wait_for_url(re.compile(r".*/workspace(?:/\d+)?$"))
    assert admin.goto(editor_url).status == 200
    row = admin.locator('[data-sw-row][data-section="buttons"]').last
    row.locator("summary").click()
    row.get_by_label("Действие кнопки").select_option("join")
    expect(row.get_by_label("Ссылка", exact=True)).to_be_hidden()
    row.get_by_label("Заголовок окна").fill("Заявка в тестовый совет")
    admin.get_by_role("button", name="Обновить предпросмотр").click()
    frame = admin.frame_locator("iframe[name=school-preview]")
    frame.get_by_role("button", name="Стать участником", exact=True).click()
    preview = frame.get_by_role("dialog", name="Заявка в тестовый совет")
    expect(preview.get_by_role("button", name="Отправить заявку")).to_be_disabled()
    preview.get_by_role("button", name="Закрыть").click()
    frame.get_by_role("button", name="Показать подтверждение").click()
    expect(frame.get_by_role("dialog", name="Идея отправлена в Банк инициатив")).to_be_visible()
    frame.get_by_role("button", name="Готово").click()
    expect(admin.get_by_role("heading", name="Редактор сайта")).to_be_visible()
    admin.get_by_role("button", name="Опубликовать", exact=True).click()
    expect(admin.get_by_text("Сайт опубликован.")).to_be_visible()

    phone = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True,
                             has_touch=True, reduced_motion="reduce")
    assert phone.goto(public_url).status == 200
    expect(phone.get_by_role("link", name="Состав ШУС")).to_have_attribute("href", "#team")
    join_link = phone.get_by_role("link", name="Стать участником", exact=True)
    join_link.click()
    join_sheet = phone.get_by_role("dialog", name="Заявка в тестовый совет")
    join_sheet.get_by_label("Имя", exact=True).fill("Тест")
    join_sheet.get_by_label("Фамилия").fill("Примеров")
    join_sheet.get_by_label("Класс").fill("8Т")
    user = join_sheet.get_by_label("Юзернейм для связи")
    user.fill("https://example.org/")
    join_sheet.get_by_role("button", name="Отправить заявку").click()
    expect(join_sheet.get_by_role("alert")).to_contain_text("Проверь")
    expect(user).to_have_value("https://example.org/")
    user.fill("@test_member")
    join_sheet.get_by_role("button", name="Отправить заявку").click()
    sent_join = phone.get_by_role("dialog", name="Заявка на вступление отправлена")
    expect(sent_join).to_be_visible()
    expect(phone.locator("#idea-sheet")).to_be_hidden()
    sent_join.get_by_role("button", name="Готово").click()
    expect(join_link).to_be_focused()
    expect(phone).to_have_url(public_url)

    phone.get_by_role("textbox", name="Название идеи").fill("Тестовая инициатива")
    phone.get_by_role("textbox", name="Описание идеи").fill("Больше настольных игр в библиотеке.")
    phone.get_by_role("button", name="Отправить", exact=True).click()
    idea_sheet = phone.get_by_role("dialog", name="Идея отправлена в Банк инициатив")
    expect(idea_sheet).to_be_visible()
    expect(phone.locator("#join-sheet-2")).to_be_hidden()
    expect(idea_sheet.locator(".school-sheet-check")).to_have_css("animation-name", "none")
    idea_sheet.get_by_role("button", name="Готово").click()
    expect(phone).to_have_url(public_url)

    admin.goto(editor_url + "/applications")
    expect(admin.get_by_text("Тест Примеров", exact=True)).to_be_visible()
    expect(admin.get_by_text("Тестовая инициатива", exact=True)).to_have_count(0)
    admin.goto(f"{BASE}/workspace/{org_id}/initiatives")
    expect(admin.get_by_text("Тестовая инициатива", exact=True)).to_be_visible()
    expect(admin.get_by_text("Тест Примеров", exact=True)).to_have_count(0)
    browser.close()
