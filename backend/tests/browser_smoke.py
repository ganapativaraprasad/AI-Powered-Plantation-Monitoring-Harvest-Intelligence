"""Browser workflow smoke against Vite, FastAPI and an isolated MongoDB database."""
from pathlib import Path
from io import BytesIO
from PIL import Image
from secrets import token_urlsafe
from threading import Thread
import argparse
import time
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from uvicorn import Config, Server

from backend.app.database import connect
from backend.app.main import create_app
from backend.app.seed import seed
from backend.app.settings import Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshot-dir", type=Path, required=True)
    args = parser.parse_args()
    args.screenshot_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings()
    settings.database = "plantation_browser_" + uuid4().hex
    settings.secret = token_urlsafe(48)
    settings.secure_cookie = False
    passwords = {role: token_urlsafe(24) for role in ("supervisor", "manager")}
    app = create_app(settings)
    server = Server(Config(app, host="127.0.0.1", port=8000, log_level="warning"))
    worker = Thread(target=server.run, daemon=True)
    worker.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.1)
        if not server.started:
            raise RuntimeError("Browser test API did not start on port 8000.")
        seed(app.state.db, passwords["supervisor"], passwords["manager"])
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            root = "http://127.0.0.1:5173"
            page = browser.new_page(viewport={"width": 1430, "height": 970})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def sign_in(tab, role):
                tab.goto(root, wait_until="domcontentloaded")
                tab.get_by_label("Email address").fill(role+"@plantation.local")
                tab.get_by_label("Password").fill(passwords[role])
                tab.get_by_role("button", name="Continue").click()
                expect(tab.get_by_role("heading", name=role+" overview", exact=False)).to_be_visible(timeout=12000)

            sign_in(page,"supervisor")
            page.screenshot(path=args.screenshot_dir / "supervisor.png")
            page.get_by_role("link", name="New survey").click()
            page.get_by_label("Area", exact=True).select_option("demo-area-1")
            page.get_by_label("Section", exact=True).select_option("A1")
            page.get_by_role("button", name="Confirm and upload").click()
            expect(page.get_by_text("Close View Images", exact=True)).to_be_visible()
            expect(page.get_by_text("Top View Images", exact=True)).to_be_visible()
            page.get_by_role("link", name="Analysis progress").click()
            expect(page.get_by_text("No analysis has been started.", exact=False)).to_be_visible()
            page.get_by_role("link", name="AI results", exact=True).last.click()
            expect(page.get_by_text("Analysis results will appear here", exact=False)).to_be_visible()
            page.get_by_role("link", name="Upload images", exact=True).last.click()
            buffer = BytesIO()
            Image.new("RGB", (140, 140), "green").save(buffer, "PNG")
            page.locator('input[type=file]').first.set_input_files(
                {"name": "area.png", "mimeType": "image/png", "buffer": buffer.getvalue()})
            expect(page.get_by_text("Images uploaded.", exact=True)).to_be_visible()
            page.get_by_role("button", name="Run tree count").click()
            expect(page.get_by_role("link", name="Open results")).to_be_visible(timeout=12000)
            page.get_by_role("link", name="Open results").click()
            expect(page.get_by_text("simulated result", exact=False)).to_be_visible()
            page.get_by_role("link", name="Model Performance").click()
            expect(page.get_by_role("heading", name="Model Performance")).to_be_visible()
            expect(page.get_by_text("Not evaluated", exact=True).first).to_be_visible()
            page.get_by_role("button", name="Sign out").click()
            expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
            page.goto(root+"/plans")
            expect(page.get_by_role("heading", name="Sign in")).to_be_visible()

            manager = browser.new_page(viewport={"width": 1430, "height": 970})
            manager.on("pageerror", lambda error: errors.append(str(error)))
            sign_in(manager,"manager")
            manager.get_by_role("link",name="Supervisors & areas").click()
            expect(manager.get_by_role("heading",name="Supervisors & land areas")).to_be_visible()
            manager.get_by_role("link",name="Survey reviews").click()
            manager.get_by_role("link",name="Open",exact=True).first.click()
            expect(manager.get_by_role("heading",name="Supervisor findings")).to_be_visible()
            manager.get_by_role("link",name="Harvest decision",exact=True).click()
            expect(manager.get_by_role("button",name="Approve harvest")).to_be_visible()
            manager.get_by_role("link",name="Approved plans").click()
            expect(manager.get_by_role("heading",name="Approved work list")).to_be_visible()
            expect(manager.get_by_role("link",name="Open plan")).to_be_visible()
            manager.screenshot(path=args.screenshot_dir / "manager.png")
            mobile = browser.new_page(viewport={"width":390,"height":844}, is_mobile=True, device_scale_factor=1, has_touch=True)
            sign_in(mobile,"supervisor")
            mobile.screenshot(path=args.screenshot_dir / "mobile.png")
            mobile.get_by_role("button",name="Open navigation").click()
            expect(mobile.get_by_role("link",name="Survey areas")).to_be_visible()
            mobile.get_by_role("link",name="Survey areas").click()
            expect(mobile.get_by_role("heading",name="Survey areas")).to_be_visible()
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors,errors
            browser.close()
        print("Browser passed: both logins, protected route, dashboards, area creation, upload and progress screens, review, decisions, plans, metrics and mobile navigation.")
    finally:
        server.should_exit = True
        worker.join(12)
        with connect(settings) as client:
            client.drop_database(settings.database)


if __name__ == "__main__":
    main()
