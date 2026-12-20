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
        org = Organization(slug=slug, name="Тестовая школа")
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
    browser.close()
