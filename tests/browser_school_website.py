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
    tabs = owner.get_by_role("tablist", name="Разделы сайта")
    cover = tabs.get_by_role("tab", name="Обложка")
    team_tab = tabs.get_by_role("tab", name="Команда ШУС")
    expect(cover).to_have_attribute("aria-selected", "true")
    expect(owner.get_by_label("Подпись").first).to_be_hidden()
    cover.press("ArrowRight")
    expect(tabs.get_by_role("tab", name="Идеи")).to_be_focused()
    expect(owner.get_by_role("tabpanel", name="Идеи")).to_be_visible()
    expect(owner.get_by_role("tabpanel", name="Обложка")).to_be_hidden()
    team_tab.click()
    owner.get_by_role("button", name="Добавить участника").click()
    owner.get_by_label("Имя на сайте").fill("Синтетический участник")
    owner.get_by_label("Должность на сайте").fill("Председатель")
    owner.get_by_role("button", name="По ссылке", exact=True).click()
    owner.get_by_label("Ссылка на фото").fill("/static/school-media/demo.webp")
    owner.get_by_role("button", name="Проверить ссылку").click()
    expect(owner.get_by_text("Ссылка принята.", exact=False)).to_be_visible()
    portrait = io.BytesIO()
    Image.new("RGB", (32, 32), "purple").save(portrait, format="PNG")
    owner.get_by_role("button", name="Файл", exact=True).click()
    expect(owner.get_by_label("Ссылка на фото")).to_be_hidden()
    owner.get_by_label("Загрузить фото участника").set_input_files(
        {"name": "portrait.png", "mimeType": "image/png", "buffer": portrait.getvalue()}
    )
    expect(owner.get_by_text("Файл загружен.", exact=False)).to_have_count(1)
    photo_url = owner.get_by_label("Ссылка на фото").input_value()
    cover.click()
    owner.get_by_role("button", name="Добавить медиа").click()
    owner.get_by_label("Загрузить фото или видео").set_input_files(
        {"name": "school.webm", "mimeType": "video/webm", "buffer": WEBM}
    )
    expect(owner.get_by_text("Файл загружен.", exact=False).filter(visible=True)).to_have_count(1)
    video_url = owner.locator('input[name="media.url"]').input_value()
    publications = tabs.get_by_role("tab", name="Публикации")
    publications.click()
    news = owner.get_by_role("tabpanel", name="Публикации")
    short_title = "Новости школы"
    long_title = "Поздравляем школьную команду с победой на зимнем фестивале по бесконтактному регби и благодарим всех болельщиков"
    for title in (short_title, long_title):
        news.get_by_role("button", name="Добавить карточку").click()
        row = news.locator("[data-sw-row]").last
        row.get_by_label("Заголовок карточки").fill(title)
    row.get_by_label("Загрузить фото или видео").set_input_files(
        {"name": "news.png", "mimeType": "image/png", "buffer": portrait.getvalue()}
    )
    row.get_by_label("Описание фотографии").fill("Тестовая фотография новости")
    expect(row.get_by_role("status")).to_contain_text("Файл загружен")

    def assert_news_cards(scope):
        cards = scope.locator(".school-news-card")
        expect(cards).to_have_count(2)
        expect(cards.first.locator("img, video")).to_have_count(0)
        expect(cards.last.get_by_role("heading", name=long_title, exact=True)).to_be_attached()
        image = cards.last.locator("img")
        assert image.evaluate("(el) => el.decode().then(() => el.naturalWidth > 0)")
        boxes = [card.bounding_box() for card in cards.all()]
        assert abs(boxes[0]["y"] - boxes[1]["y"]) < 2, boxes
        assert boxes[0]["height"] < boxes[1]["height"] / 2, boxes
        assert cards.last.locator("h3").evaluate("(el) => el.scrollWidth <= el.clientWidth")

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
    assert_news_cards(frame)
    owner.get_by_role("button", name="Компьютер", exact=True).click()
    assert_news_cards(frame)
    owner.get_by_role("button", name="Телефон", exact=True).click()
    cover.click()
    site = browser.new_page(viewport={"width": 320, "height": 820})
    public = BASE + "/website/school/browser-test"
    assert site.goto(public).status == 404
    assert site.request.get(BASE + photo_url).status == 404
    owner.get_by_role("button", name="Сохранить черновик").click()
    expect(owner.get_by_text("Черновик сохранён.")).to_be_visible()
    expect(cover).to_have_attribute("aria-selected", "true")
    team_tab.click()
    expect(owner.locator("[data-sw-card-title]", has_text="Синтетический участник")).to_be_visible()
    expect(owner.get_by_label("Имя на сайте")).to_be_hidden()
    cover.click()
    assert site.goto(public).status == 404
    owner.get_by_role("button", name="Опубликовать", exact=True).click()
    expect(owner.get_by_text("Сайт опубликован.")).to_be_visible()
    assert site.goto(public).status == 200
    expect(site.get_by_role("heading", name="Синтетический участник")).to_be_visible()
    assert site.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for width in (320, 390, 768, 900, 1440):
        site.set_viewport_size({"width": width, "height": 820})
        assert_news_cards(site)
    assert site.request.get(BASE + photo_url).status == 200
    assert site.request.get(BASE + video_url, headers={"Range": "bytes=0-15"}).status == 206
    assert site.locator(".school-hero video").evaluate("""(el) => el.readyState >= 1 || new Promise((resolve) => {
        el.addEventListener('loadedmetadata', () => resolve(true), {once: true});
        el.addEventListener('error', () => resolve(false), {once: true});
        setTimeout(() => resolve(false), 3000);
    })""")
    owner.set_viewport_size({"width": 390, "height": 844})
    assert owner.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    # Two loaded photos overlap only each other, never the title or the links.
    owner.set_viewport_size({"width": 1440, "height": 900})
    owner.goto(workspace + "/website")
    hero = owner.get_by_role("tabpanel", name="Обложка")
    old_media = hero.locator('[data-sw-list]').first.locator('[data-sw-row]').first
    old_media.locator("summary").click()
    old_media.locator('[data-sw-remove]').click()
    for color in ("darkviolet", "tomato"):
        hero.get_by_role("button", name="Добавить медиа").click()
        row = hero.locator('[data-sw-list]').first.locator('[data-sw-row]').last
        image = io.BytesIO()
        Image.new("RGB", (320, 230), color).save(image, format="PNG")
        row.get_by_label("Описание фотографии").fill(f"Тестовое фото {color}")
        row.get_by_label("Загрузить фото или видео").set_input_files(
            {"name": "stage.png", "mimeType": "image/png", "buffer": image.getvalue()}
        )
        expect(row.get_by_role("status")).to_contain_text("Файл загружен.")
    owner.get_by_role("button", name="Опубликовать", exact=True).click()
    expect(owner.get_by_text("Сайт опубликован.")).to_be_visible()

    def assert_collage(scope, width):
        cards = scope.locator(".school-hero-media .school-hero-image")
        expect(cards).to_have_count(2)
        for image in scope.locator(".school-hero-media img").all():
            assert image.evaluate("(el) => el.decode().then(() => el.naturalWidth > 0)")
        geometry = scope.locator(".school-hero-media").evaluate("""(stage) => {
            const r = (el) => el.getBoundingClientRect().toJSON();
            const hero = stage.closest('header');
            return { stage:r(stage), title:r(hero.querySelector('h1')),
                     links:r([...hero.querySelectorAll("nav")].find(nav => nav.getClientRects().length)),
                     cards:[...stage.children].map(r) };
        }""")
        stage, title, links = [geometry[key] for key in ("stage", "title", "links")]
        back, front = geometry["cards"]
        def disjoint(a, b):
            return a["right"] <= b["left"] or b["right"] <= a["left"] or a["bottom"] <= b["top"] or b["bottom"] <= a["top"]
        for card in (back, front):
            assert disjoint(card, title) and disjoint(card, links), (width, geometry)
            assert stage["left"] <= card["left"] and card["right"] <= stage["right"], (width, geometry)
            assert stage["top"] <= card["top"] and card["bottom"] <= stage["bottom"], (width, geometry)
        assert not disjoint(back, front), (width, "Expected a collage")
        if width < 750:
            assert title["bottom"] + 10 <= min(back["top"], front["top"])
            assert max(back["bottom"], front["bottom"]) + 10 <= links["top"]

    for width in (320, 390, 430, 768, 1280, 1440):
        site.set_viewport_size({"width": width, "height": 900})
        assert site.goto(public).status == 200
        assert_collage(site, width)
    assert_collage(owner.frame_locator("iframe[name=school-preview]"), 390)
    # Required fields in a closed card or hidden section remain validated.
    hero.locator('[data-sw-list]').first.locator('[data-sw-row]').last.locator("summary").click()
    hero.locator('[data-sw-list]').first.locator('[data-sw-remove]').last.click()
    hero.get_by_role("button", name="Добавить медиа").click()
    team_tab.click()
    owner.get_by_role("button", name="Сохранить черновик").click()
    expect(cover).to_have_attribute("aria-selected", "true")
    expect(hero.locator('[data-sw-list]').first.locator('[data-sw-row]').last.locator('[data-sw-media]')).to_be_visible()
    browser.close()
