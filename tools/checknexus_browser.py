"""Browser smoke test using the real launcher; no hardware needed."""
import pathlib
import os
import sys
import tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))
import launcher
from playwright.sync_api import sync_playwright

LINKS = [{"name": name, "url": "https://example.com/"+str(i), "icon": icon, "group": "maison" if i<9 else ""}
         for i,(name,icon) in enumerate([("Home Assistant","home-assistant"),("Jellyfin","jellyfin"),("YouTube","youtube"),("Netflix","netflix"),("Orange TV","orange"),("Google","internet"),("Fichiers","dossier"),("Photos","web"),("Alist","dossier"),("Stremio","stremio")])]
LINKS.append({"name":"TV","url":"switch.tv","group":"maison"})
with tempfile.TemporaryDirectory() as temp:
    address = launcher.start(LINKS, port=0, layout="nexus", avatar=True,
                             columns=6, tile_size="tiny", appearance_file=str(pathlib.Path(temp)/"look.json"))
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
            assert page.locator("a.tile").count() == 11
            assert page.locator("#nexus-apps a.tile").count() == 10
            assert page.locator("#nexus-home a.tile").count() == 1
            assert page.locator("#nexus-apps .group").evaluate("(e)=>getComputedStyle(e).zoom") == "1"
            assert page.locator("#nexus-assistant #av").count() == 1
            assert page.locator(".nexus-nav").is_visible()
            if width==1280:
                rows=page.locator("#nexus-apps a.tile").evaluate_all("(els)=>new Set(els.map(e=>Math.round(e.getBoundingClientRect().top))).size")
                assert rows==2, rows
            screenshots=os.environ.get("NEXUS_SCREENSHOTS")
            if screenshots:
                pathlib.Path(screenshots).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(pathlib.Path(screenshots)/f"nexus-{width}x{height}.png"),full_page=True)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator('[data-nexus-nav="quick"]').click()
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
