"""Real mobile scrolling and keyboard checks with synthetic school data."""
import subprocess
import sys

from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:8000"
FIXTURE = """
import io
from PIL import Image
from app import create_app, db
from models import Organization, SchoolWebsite, SchoolWebsiteAsset
from school_website import default_site

app = create_app()
with app.app_context():
    for slug, count in (("test-gallery", 5), ("test-gallery-single", 1), ("test-gallery-empty", 0)):
        org = Organization(slug=slug, name="Тестовая школа", public_ideas_enabled=True)
        db.session.add(org)
        db.session.flush()
        content = default_site()
        for index in range(count):
            image = io.BytesIO()
            Image.new("RGB", (64, 84), (58 + index * 31, 62, 136)).save(image, format="WEBP")
            encoded = image.getvalue()
            asset = SchoolWebsiteAsset(id=f"{org.id:016x}{index:016x}", organization_id=org.id, kind="photo",
                                       mime="image/webp", size=len(encoded), data=encoded)
            db.session.add(asset)
            content["team"].append({"name": f"Тестовый участник {index + 1}", "role": f"Должность {index + 1}",
                                    "url": f"/website/school/{slug}/media/{asset.id}.webp", "kind": "photo"})
        if count >= 4:
            for i in range(2):
                content["media"].append({"url": content["team"][i]["url"], "kind": "photo", "alt": "Тестовая обложка"})
            for i, category in enumerate(("Медиа", "IT", "Спорт", "Школа")):
                content["news"].append({"title": f"Тестовая публикация {i + 1}", "category": category,
                                        "url": content["team"][i]["url"], "kind": "photo",
                                        "alt": "Тестовое фото", "link": ""})
            content["social"] = [{"label": name, "url": "https://example.org/"} for name in ("Telegram", "MAX", "VK")]
        db.session.add(SchoolWebsite(organization_id=org.id, draft=content, published=content, revision="slider-test"))
    db.session.commit()
"""
subprocess.run((sys.executable, "-c", FIXTURE), check=True)
with sync_playwright() as p:
    browser = p.chromium.launch()
    phone = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True,
                             has_touch=True, reduced_motion="reduce")
    gallery = BASE + "/website/school/test-gallery"
    track = phone.locator("#school-team-track")
    prev = phone.get_by_role("button", name="Предыдущий участник")
    next_ = phone.get_by_role("button", name="Следующий участник")
    position = phone.locator("[data-school-team-position]")

    for width in (320, 390, 430):
        phone.set_viewport_size({"width": width, "height": 844})
        assert phone.goto(gallery).status == 200
        expect(phone.get_by_role("navigation", name="Разделы сайта")).to_be_hidden()
        expect(phone.locator(".school-pc-intro")).to_be_hidden()
        mobile_ctas = phone.get_by_role("navigation", name="Быстрые ссылки").get_by_role("link")
        assert mobile_ctas.all_text_contents() == ["Состав ШУС", "Стать участником"]
        assert phone.locator("#idea").evaluate("(el) => getComputedStyle(el).display") != "grid"
        phone.locator("#team").scroll_into_view_if_needed()
        expect(position).to_have_text("1 из 5")
        geometry = track.evaluate("""(el) => {
            const bounds = el.getBoundingClientRect();
            const first = el.children[0].getBoundingClientRect();
            const second = el.children[1].getBoundingClientRect();
            return {start:bounds.left, end:bounds.right, first:first.toJSON(), second:second.toJSON()};
        }""")
        assert geometry["start"] <= geometry["first"]["left"] < geometry["first"]["right"] < geometry["end"]
        assert geometry["second"]["left"] < geometry["end"] < geometry["second"]["right"]
        assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        expect(prev).to_have_attribute("aria-disabled", "true")
        next_.click()
        expect(position).to_have_text("2 из 5")
        second = track.locator("article").nth(1)
        expect(second.get_by_role("heading", name="Тестовый участник 2")).to_be_visible()
        expect(second.get_by_text("Должность 2")).to_be_visible()
        assert second.locator("img").evaluate("(el) => el.decode().then(() => el.naturalWidth > 0)")
        track.press("End")
        expect(position).to_have_text("5 из 5")
        expect(next_).to_have_attribute("aria-disabled", "true")
        track.press("Home")
        expect(position).to_have_text("1 из 5")

    # Native touch scrolling; the arrow handler is not invoked.
    track.scroll_into_view_if_needed()
    box = track.bounding_box()
    cdp = phone.context.new_cdp_session(phone)
    y = min(730, max(130, box["y"] + 90))
    start = box["x"] + box["width"] * .83
    end = box["x"] + box["width"] * .17
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": start, "y": y}]})
    for i in range(1, 9):
        x = start + (end - start) * i / 8
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    expect(position).not_to_have_text("1 из 5")

    assert phone.goto(gallery + "-single").status == 200
    expect(phone.get_by_role("heading", name="Тестовый участник 1")).to_be_visible()
    expect(phone.locator("[data-school-team-controls]")).to_have_count(0)
    assert phone.goto(gallery + "-empty").status == 200
    expect(phone.get_by_text("Состав команды пока не опубликован.")).to_be_visible()
    expect(phone.locator("[data-school-team-controls]")).to_have_count(0)

    desktop = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    assert desktop.goto(gallery).status == 200
    expect(desktop.locator("[data-school-team-position]")).to_have_text("1–4 из 5")
    desktop.get_by_role("button", name="Следующий участник").click()
    expect(desktop.locator("[data-school-team-position]")).to_have_text("2–5 из 5")

    for width in (900, 1024, 1280, 1440, 1920):
        desktop.set_viewport_size({"width": width, "height": 900})
        assert desktop.goto(gallery).status == 200
        expect(desktop.get_by_role("navigation", name="Разделы сайта")).to_be_visible()
        expect(desktop.get_by_role("link", name="Войти в SOVET")).to_have_attribute("href", "/login")
        ctas = desktop.get_by_role("navigation", name="Быстрые ссылки").get_by_role("link")
        assert ctas.all_text_contents() == ["Стать участником", "Состав ШУС"]
        assert abs(ctas.first.bounding_box()["y"] - ctas.last.bounding_box()["y"]) <= 1
        assert desktop.locator("#idea").evaluate("(el) => getComputedStyle(el).display") == "grid"
        title = desktop.locator("#idea h2").bounding_box()
        form = desktop.locator("#idea form").bounding_box()
        assert title["x"] + title["width"] < form["x"]
        cards = desktop.locator("#news article")
        expect(cards).to_have_count(4)
        positions = [card.bounding_box() for card in cards.all()]
        assert len({round(p["y"]) for p in positions[:3]}) == 1
        assert positions[3]["y"] > positions[0]["y"]
        assert desktop.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    desktop.get_by_role("navigation", name="Разделы сайта").get_by_role("link", name="Что мы делаем").click()
    desktop.wait_for_url("**/test-gallery#news")
    desktop.get_by_role("button", name="IT", exact=True).click()
    expect(desktop.locator("#news article:visible")).to_have_count(1)
    browser.close()
