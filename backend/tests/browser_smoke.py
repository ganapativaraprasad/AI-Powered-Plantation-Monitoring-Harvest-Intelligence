"""Browser workflow smoke against Vite, FastAPI and an isolated MongoDB database."""
from datetime import date
from pathlib import Path
import httpx2
from io import BytesIO
from PIL import Image
from secrets import token_urlsafe
from threading import Thread
from unittest.mock import patch
import argparse
import time
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from uvicorn import Config, Server

from backend.app.database import connect
from backend.app.main import create_app
from backend.app.seed import seed
from backend.app.settings import Settings
from backend.app.tree_counting import provider_for
from backend.tree_count.tests.test_v5 import crown, label, response as gemini_response
from backend.tests.test_workflow import StubEngine, register_test_farm


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshot-dir", type=Path, required=True)
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--frontend-url", default="http://127.0.0.1:5173")
    parser.add_argument("--browser-channel", default="chromium")
    args = parser.parse_args()
    args.screenshot_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings()
    settings.database = "plantation_browser_" + uuid4().hex
    settings.secret = token_urlsafe(48)
    settings.secure_cookie = False
    settings.tree_provider = "mock"
    settings.origins = (*settings.origins, args.frontend_url)
    passwords = {role: token_urlsafe(24) for role in ("supervisor", "manager")}
    app = create_app(settings, StubEngine())
    server = Server(Config(app, host="127.0.0.1", port=args.api_port, log_level="warning"))
    worker = Thread(target=server.run, daemon=True)
    worker.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.1)
        if not server.started:
            raise RuntimeError(f"Browser test API did not start on port {args.api_port}.")
        seed(app.state.db, passwords["supervisor"], passwords["manager"])
        with httpx2.Client(base_url=f"http://127.0.0.1:{args.api_port}") as client:
            auth = client.post("/api/v1/auth/login", json={"email": "supervisor@plantation.local", "password": passwords["supervisor"]})
            auth.raise_for_status()
            register_test_farm(client, {"Authorization": "Bearer " + auth.json()["access_token"]})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=args.browser_channel, headless=True)
            root = args.frontend_url
            page = browser.new_page(viewport={"width": 840, "height": 632})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def sign_in(tab, role):
                tab.goto(root, wait_until="domcontentloaded")
                tab.locator("input[name=email]").fill(role)
                tab.get_by_label("Password").fill(passwords[role])
                tab.get_by_role("button", name="Continue").click()
                expect(tab.get_by_role("heading", name=role.title()+" Overview", exact=False)).to_be_visible(timeout=12000)

            sign_in(page,"supervisor")
            expect(page.get_by_role("heading", name="Today’s Work")).to_be_visible()
            expect(page.get_by_role("columnheader", name="Ready for Harvest")).to_be_visible()
            page.screenshot(path=args.screenshot_dir / "supervisor.png")
            def legacy_overview(route):
                route.fulfill(status=404, json={"detail": "Not Found"})
            page.route("**/api/v1/overview?*", legacy_overview)
            page.reload()
            expect(page.get_by_text("Survey details are available.", exact=False)).to_be_visible()
            expect(page.get_by_role("heading", name="Area Status")).to_be_visible()
            page.unroute("**/api/v1/overview?*", legacy_overview)
            for link, heading in (("Upload Images", "Upload Survey Images"),
                                  ("AI Results", "AI Analysis Results"),
                                  ("Review & Send", "Review & Send to Manager")):
                page.get_by_role("navigation", name="Main navigation").get_by_role("link", name=link, exact=True).click()
                expect(page.get_by_role("heading", name=heading)).to_be_visible()
            page.get_by_role("searchbox", name="Search surveys").fill("Krishna")
            page.get_by_role("searchbox", name="Search surveys").press("Enter")
            expect(page.get_by_role("heading", name="Reports")).to_be_visible()
            expect(page.get_by_text("Survey results for “Krishna”")).to_be_visible()
            expect(page.get_by_role("link", name="Open", exact=True).first).to_be_visible()
            page.get_by_role("link", name="Upload Images", exact=True).click()
            for field_name, name in (("Farmer *", "Survey Farmer"), ("Farm *", "Survey Farm")):
                page.get_by_role("combobox", name=field_name, exact=True).fill(name)
                page.get_by_role("option", name=name, exact=False).click()
            page.screenshot(path=args.screenshot_dir / "farm-selection.png")
            page.get_by_role("button", name="Continue to upload").click()
            expect(page.get_by_text("Close View Images", exact=True)).to_be_visible()
            expect(page.get_by_text("Top View Images", exact=True)).to_be_visible()
            page.get_by_role("link", name="Analysis progress").click()
            expect(page.get_by_text("No analysis has been started.", exact=False)).to_be_visible()
            page.get_by_role("link", name="AI results", exact=True).last.click()
            expect(page.get_by_text("Upload a close-view fruit image or a top-view survey image to start analysis.", exact=False)).to_be_visible()
            page.get_by_role("link", name="Upload images", exact=True).last.click()
            buffer = BytesIO()
            Image.new("RGB", (140, 140), "green").save(buffer, "PNG")
            page.locator('input[type=file]').first.set_input_files(
                {"name": "area.png", "mimeType": "image/png", "buffer": buffer.getvalue()})
            expect(page.get_by_text("Images uploaded.", exact=True)).to_be_visible()
            page.get_by_role("button", name="Run tree count").click()
            expect(page.get_by_role("link", name="Open results")).to_be_visible(timeout=12000)
            page.get_by_role("link", name="Open results").click()
            expect(page.get_by_text("No live tree scans yet.", exact=False)).to_be_visible()
            page.get_by_text("Previous attempts and demo results", exact=False).click()
            archive = page.get_by_label("Saved tree result")
            archive.select_option(index=1)
            expect(page.get_by_text("simulated result", exact=False)).to_be_visible()

            app.state.tree = provider_for("gemini", "browser-fixture")
            page.reload()
            with patch("backend.tree_count.gemini.genai.Client") as gemini:
                gemini.return_value.models.generate_content.side_effect = [
                    gemini_response(crowns=[crown([40, 50, 450, 470], [210, 230])]),
                    gemini_response(labels=[label(1, "oil_palm")]),
                ]
                page.get_by_role("button", name="Run Gemini on demo images").click()
                expect(page.get_by_role("link", name="Open results")).to_be_visible(timeout=12000)
                page.get_by_role("link", name="Open results").click()
                expect(page.get_by_role("heading", name="Top View Result")).to_be_visible()
                assert gemini.return_value.models.generate_content.call_count == 2
            expect(page.get_by_role("button", name="Tree count", exact=True)).to_have_attribute("aria-pressed", "true")
            expect(page.get_by_text("Completed live scans", exact=True)).to_be_visible()
            expect(page.get_by_text("Coconut", exact=True)).to_be_visible()
            expect(page.get_by_role("heading", name="Close View Result")).to_have_count(0)
            page.get_by_text("Annotated view", exact=True).click()
            expect(page.get_by_role("img", name="Annotated tree count with numbered boxes")).to_be_visible()
            page.get_by_text("Annotated view", exact=True).click()
            page.screenshot(path=args.screenshot_dir / "tree-desktop.png")

            page.get_by_role("link", name="Upload images", exact=True).last.click()
            page.get_by_role("button", name="Show Gemini settings").click()
            expect(page.get_by_role("combobox", name="Model", exact=True)).to_have_value("gemini-3.5-flash-lite")
            expect(page.get_by_role("option", name="Automatic", exact=False)).to_have_count(0)
            close = BytesIO()
            Image.new("RGB", (140, 140), "orange").save(close, "JPEG")
            extra = BytesIO()
            Image.new("RGB", (140, 140), "red").save(extra, "WEBP")
            page.get_by_label("Upload close-view images").set_input_files([
                {"name": "bunch.jpg", "mimeType": "image/jpeg", "buffer": close.getvalue()},
                {"name": "alternate.webp", "mimeType": "image/webp", "buffer": extra.getvalue()},
            ])
            expect(page.get_by_role("img", name="alternate.webp")).to_be_visible()
            expect(page.get_by_role("img", name="bunch.jpg")).to_be_visible()
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Remove alternate.webp").click()
            expect(page.get_by_role("img", name="alternate.webp")).to_have_count(0)
            with page.expect_request(lambda request: request.url.endswith("/fruit/analyze-batch") and request.method=="POST") as submitted:
                page.get_by_role("button", name="Analyze fruit images").click()
            assert submitted.value.post_data_json["model"] == "gemini-3.5-flash-lite"
            expect(page.get_by_role("link", name="Open results")).to_be_visible(timeout=12000)
            page.get_by_role("link", name="Open results").click()
            expect(page.get_by_role("heading", name="Fruit Details")).to_be_visible()
            expect(page.get_by_role("heading", name="Harvest Details")).to_be_visible()
            expect(page.get_by_role("heading", name="Close View Result")).to_be_visible()
            expect(page.get_by_role("heading", name="Top View Result")).to_have_count(0)
            page.get_by_role("button", name="Tree count", exact=True).click()
            expect(page.get_by_role("heading", name="Top View Result")).to_be_visible()
            expect(page.get_by_role("heading", name="Fruit Details")).to_have_count(0)
            page.get_by_role("button", name="Fruit & harvest", exact=True).click()
            expect(page.get_by_role("heading", name="Fruit Details")).to_be_visible()
            page.get_by_role("button", name="తెలుగు").click()
            expect(page.get_by_role("heading", name="గెల వివరాలు")).to_be_visible()
            expect(page.get_by_role("heading", name="కోత వివరాలు")).to_be_visible()
            expect(page.locator("html")).to_have_attribute("lang", "te")
            page.screenshot(path=args.screenshot_dir / "telugu-fruit.png", full_page=True)
            page.get_by_role("button", name="English").click()
            results_url=page.url
            page.screenshot(path=args.screenshot_dir / "results.png")
            page.get_by_role("link", name="Review & send", exact=True).last.click()
            page.get_by_role("button", name="Send to manager").click()
            expect(page.get_by_role("alert")).to_contain_text("Select a verified bunch")
            page.get_by_role("checkbox", name="bunch.jpg", exact=True).check()
            page.get_by_label("Field observations").fill("Verified the visible bunch and section.")
            page.get_by_label("Proposed harvest date").fill("2027-01-15")
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Send to manager").click()
            expect(page.get_by_text("Survey updated.",exact=True)).to_be_visible()
            page.get_by_role("link", name="Reports").click()
            expect(page.get_by_role("heading", name="Reports", exact=True)).to_be_visible()
            page.get_by_role("button", name="Help", exact=True).click()
            expect(page.locator('a[href="/performance"]')).to_have_count(0)
            page.goto(root+"/performance")
            expect(page).to_have_url(root+"/")
            page.get_by_role("button", name="Account", exact=True).click()
            page.get_by_role("button", name="Sign out").click()
            expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
            page.goto(root+"/plans")
            expect(page.get_by_role("heading", name="Sign in")).to_be_visible()

            manager = browser.new_page(viewport={"width": 1430, "height": 970})
            manager.on("pageerror", lambda error: errors.append(str(error)))
            sign_in(manager,"manager")
            manager.screenshot(path=args.screenshot_dir / "manager-overview.png")
            manager.get_by_role("link",name="Supervisors & Areas").click()
            expect(manager.get_by_role("heading",name="Supervisors & Land Areas")).to_be_visible()
            manager.get_by_role("link",name="Survey reviews").click()
            manager.get_by_role("link",name="Open review",exact=True).first.click()
            expect(manager.get_by_role("heading",name="Supervisor Findings")).to_be_visible()
            manager.get_by_role("link",name="Harvest decision",exact=True).click()
            expect(manager.get_by_role("button",name="Approve harvest")).to_be_visible()
            manager.screenshot(path=args.screenshot_dir / "decision.png")
            manager.once("dialog", lambda dialog: dialog.accept())
            manager.get_by_role("button", name="Approve harvest").click()
            expect(manager.get_by_role("button", name="Save progress")).to_be_visible()
            manager.get_by_label("Execution status").select_option("completed")
            manager.get_by_label("Actual Harvest Date").fill(date.today().isoformat())
            manager.get_by_label("Harvest Quantity").fill("100")
            manager.get_by_role("button", name="Save progress").click()
            expect(manager.get_by_role("status")).to_contain_text("Survey updated.")
            manager.get_by_role("link",name="Approved plans").click()
            expect(manager.get_by_role("heading",name="Approved Work List")).to_be_visible()
            expect(manager.get_by_role("row").filter(has_text="Completed").get_by_role("link",name="Open plan")).to_be_visible()
            manager.screenshot(path=args.screenshot_dir / "manager.png")
            mobile = browser.new_page(viewport={"width":390,"height":844}, is_mobile=True, device_scale_factor=1, has_touch=True)
            sign_in(mobile,"supervisor")
            expect(mobile.get_by_role("heading",name="Today’s Work")).to_be_visible()
            expect(mobile.get_by_role("button",name="Account")).to_be_in_viewport()
            mobile.screenshot(path=args.screenshot_dir / "mobile.png")
            mobile.get_by_role("button",name="Open navigation").click()
            expect(mobile.get_by_role("link",name="Survey Areas")).to_be_visible()
            mobile.get_by_role("link",name="Survey Areas").click()
            expect(mobile.get_by_role("heading",name="Survey Areas")).to_be_visible()
            mobile.goto(results_url, wait_until="domcontentloaded")
            expect(mobile.get_by_role("heading", name="Fruit Details")).to_be_visible()
            mobile.get_by_role("button", name="Tree count", exact=True).click()
            expect(mobile.get_by_role("heading", name="Top View Result")).to_be_visible()
            mobile.get_by_role("button", name="తెలుగు").click()
            expect(mobile.get_by_role("heading", name="చెట్ల లెక్క")).to_be_visible()
            assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth")
            mobile.get_by_role("button", name="English").click()
            expect(mobile.get_by_role("heading", name="Fruit Details")).to_have_count(0)
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            mobile.screenshot(path=args.screenshot_dir / "results-mobile.png")
            assert not errors,errors
            browser.close()
        print("Browser passed: both logins, protected route, dashboards, farmer and farm selection, upload and progress screens, review, decisions, plans, removed performance route and mobile navigation.")
    finally:
        server.should_exit = True
        worker.join(12)
        with connect(settings) as client:
            client.drop_database(settings.database)


if __name__ == "__main__":
    main()
