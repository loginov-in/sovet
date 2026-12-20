"""Exercise editor controls and the published school page with synthetic data."""
import io
import re

from PIL import Image
from school_media_fixtures import WEBM

from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:8000"

with sync_playwright() as p:
    browser = p.chromium.launch()
    owner = browser.new_page(viewport={"width": 1440, "height": 900})
    owner.goto(BASE + "/login")
    owner.locator("#login").fill("browser-user")
    owner.locator("#password").fill("browser-password-1234")
    owner.locator("button[type=submit]").click()
    owner.wait_for_url("**/workspace")
    owner.locator("button.space").first.click()
    owner.wait_for_url(re.compile(r"/workspace/\d+$"))
    workspace = owner.url
    owner.goto(workspace + "/website")
    expect(owner.get_by_role("heading", name="Редактор сайта")).to_be_visible()
    owner.locator("summary").filter(has_text="Команда ШУС").click()
    owner.get_by_role("button", name="Добавить участника").click()
    owner.get_by_label("Имя на сайте").fill("Синтетический участник")
    owner.get_by_label("Должность на сайте").fill("Председатель")
    owner.get_by_label("Ссылка на фото").fill("/static/school-media/demo.webp")
    owner.get_by_role("button", name="Проверить ссылку").click()
    expect(owner.get_by_text("Ссылка принята.", exact=False)).to_be_visible()
    portrait = io.BytesIO()
    Image.new("RGB", (32, 32), "purple").save(portrait, format="PNG")
    owner.get_by_label("Загрузить фото участника").set_input_files(
        {"name": "portrait.png", "mimeType": "image/png", "buffer": portrait.getvalue()}
    )
    expect(owner.get_by_text("Файл загружен.", exact=False)).to_have_count(1)
    photo_url = owner.get_by_label("Ссылка на фото").input_value()
    owner.get_by_role("button", name="Добавить медиа").click()
    owner.get_by_label("Загрузить фото или видео").set_input_files(
        {"name": "school.webm", "mimeType": "video/webm", "buffer": WEBM}
    )
    expect(owner.get_by_text("Файл загружен.", exact=False)).to_have_count(2)
    video_url = owner.locator('input[name="media.url"]').input_value()
    with owner.expect_response(lambda response: response.url.endswith("/website/preview") and response.request.method == "POST") as result:
        owner.get_by_role("button", name="Обновить предпросмотр").click()
    assert result.value.status == 200, (result.value.status, result.value.text()[:400])
    frame = owner.frame_locator("iframe[name=school-preview]")
    expect(frame.get_by_role("heading", name="Синтетический участник")).to_be_visible()
    frame.locator("#team img").scroll_into_view_if_needed()
    expect(frame.locator("#team img")).to_be_visible()
    assert frame.locator("#team img").evaluate("(el) => el.decode().then(() => el.naturalWidth > 0)")
    expect(frame.locator(".school-hero video")).to_have_attribute("src", video_url)
    assert frame.locator("main").evaluate("(el) => [...el.children].map(n => n.id)") == ["top", "idea", "news", "team", "footer"]
    site = browser.new_page(viewport={"width": 320, "height": 820})
    public = BASE + "/website/school/browser-test"
    assert site.goto(public).status == 404
    assert site.request.get(BASE + photo_url).status == 404
    owner.get_by_role("button", name="Сохранить черновик").click()
    expect(owner.get_by_text("Черновик сохранён.")).to_be_visible()
    assert site.goto(public).status == 404
    owner.get_by_role("button", name="Опубликовать", exact=True).click()
    expect(owner.get_by_text("Сайт опубликован.")).to_be_visible()
    assert site.goto(public).status == 200
    expect(site.get_by_role("heading", name="Синтетический участник")).to_be_visible()
    assert site.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert site.request.get(BASE + photo_url).status == 200
    assert site.request.get(BASE + video_url, headers={"Range": "bytes=0-15"}).status == 206
    assert site.locator(".school-hero video").evaluate("""(el) => el.readyState >= 1 || new Promise((resolve) => {
        el.addEventListener('loadedmetadata', () => resolve(true), {once: true});
        el.addEventListener('error', () => resolve(false), {once: true});
        setTimeout(() => resolve(false), 3000);
    })""")
    owner.set_viewport_size({"width": 390, "height": 844})
    assert owner.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    browser.close()
