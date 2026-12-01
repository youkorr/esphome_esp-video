"""Browser smoke test using the real launcher; no hardware needed."""
import pathlib
import sys
import tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))
import launcher
from playwright.sync_api import sync_playwright

LINKS = [{"name": "YouTube", "url": "https://www.youtube.com/tv", "icon": "youtube"},
         {"name": "TV", "url": "switch.tv"}]
with tempfile.TemporaryDirectory() as temp:
    address = launcher.start(LINKS, port=0, layout="nexus", avatar=True,
                             columns=6, appearance_file=str(pathlib.Path(temp)/"look.json"))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width, height in ((1280,800),(800,1280),(1024,600)):
            page = browser.new_page(viewport={"width":width,"height":height}, locale="fr-FR")
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(address, wait_until="domcontentloaded")
            assert page.locator("body.nexus").count() == 1
            assert page.locator("#av").count() == 1
            assert page.locator("#av").is_visible()
            assert page.locator("a.tile").count() == 2
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator("#quick-open").click()
            assert page.locator("#quick-panel").is_visible()
            assert page.locator("#q-grid button").count() >= 2
            page.locator("#q-appearance").click()
            page.locator("#appearance-dialog").wait_for(state="visible", timeout=10000)
            page.locator("#appearance-close").click()
            page.locator("#quick-panel").wait_for(state="hidden")
            assert not errors, errors
            page.close()
        browser.close()
print("Nexus browser smoke checks passed")
