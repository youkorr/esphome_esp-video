"""Real browser: touch-style composition edits, save/reload and themes."""
import os
import pathlib
import sys
import tempfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"portall"))
import launcher
from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw
LINKS=[{"name":name,"url":"https://example.test/"+str(i),"icon":icon}
       for i,(name,icon) in enumerate([("Home Assistant","home-assistant"),("Jellyfin","jellyfin"),("YouTube","youtube"),("Netflix","netflix"),("Orange TV","orange"),("Google","internet"),("Fichiers","dossier"),("Photos","web"),("Alist","dossier"),("Stremio","stremio")])]
LINKS.append({"name":"TV","url":"switch.tv"})
with tempfile.TemporaryDirectory() as tmp:
    look=str(pathlib.Path(tmp)/"look.json")
    address=launcher.start(LINKS,port=0,layout="prism",avatar=True,columns=6,appearance_file=look)
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        page=browser.new_page(viewport={"width":1280,"height":800},locale="fr-FR")
        errors=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.goto(address)
        grid=page.locator("#prism-grid")
        cells=grid.locator(".prism-cell")
        assert cells.count()==12 and page.locator("#av").count()==1
        assert page.locator("#quick-panel").count()==0
        order=cells.evaluate_all("(els)=>els.map(e=>e.dataset.key)")
        page.locator("#prism-edit").click()
        cells.nth(0).locator(".prism-pick").click()
        cells.nth(1).locator(".prism-pick").click()
        assert cells.evaluate_all("(els)=>els.map(e=>e.dataset.key)")[:2]==order[:2][::-1]
        page.locator('#prism-tools [data-size="2x2"]').click()
        page.locator('#prism-tools [data-color="4"]').click()
        page.locator('#prism-tools [data-palette="dusk"]').click()
        assert page.locator("body.prism-dusk").count()==1
        with page.expect_navigation():
            page.locator("#prism-save").click()
        assert cells.evaluate_all("(els)=>els.map(e=>e.dataset.key)")[:2]==order[:2][::-1]
        assert cells.nth(1).get_attribute("data-size")=="2x2"
        assert cells.nth(1).get_attribute("data-color")=="4"
        assert page.locator("body.prism-dusk").count()==1
        page.locator("#prism-edit").click()
        page.locator('#prism-tools [data-palette="daylight"]').click()
        page.locator("#prism-cancel").click()
        assert page.locator("body.prism-dusk").count()==1
        screenshots=os.environ.get("PRISM_SCREENSHOTS")
        for w,h in ((1280,800),(800,1280),(1024,600)):
            page.set_viewport_size({"width":w,"height":h})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            for palette in ("midnight","dusk","daylight","obsidian","opal","spectrum","amber"):
                page.locator("#prism-edit").click()
                page.locator(f'#prism-tools [data-palette="{palette}"]').click()
                with page.expect_navigation():
                    page.locator("#prism-save").click()
                assert page.locator("body.prism-"+palette).count()==1
                crystal=palette in ("obsidian","opal","spectrum","amber")
                assert page.locator("body.prism-crystal").count()==int(crystal)
                assert page.locator("#crystal-rail").is_visible()==crystal
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if crystal:
                    assert cells.nth(0).locator("a.tile").evaluate("(e)=>getComputedStyle(e).backdropFilter")!="none"
                    rail=page.locator("#crystal-rail").bounding_box()
                    assert rail and (rail["height"]<100 if w<h else rail["width"]<110)
                if screenshots:
                    pathlib.Path(screenshots).mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(pathlib.Path(screenshots)/f"prism-{palette}-{w}x{h}.png"),full_page=True)
        page.set_viewport_size({"width":1280,"height":800})
        page.locator('[data-crystal-nav="studio"]').click()
        assert page.locator("#prism-tools").is_visible()
        page.locator('#prism-tools [data-palette="opal"]').click()
        page.locator("#prism-cancel").click()
        assert page.locator("body.prism-amber").count()==1
        page.locator('[data-crystal-nav="settings"]').click()
        page.locator("#appearance-dialog").wait_for(state="visible")
        page.locator("#appearance-close").click()
        # Real local wallpaper fixture (not a remote image), behind the glass.
        wall=str(pathlib.Path(tmp)/"crystal-wall.png")
        im=Image.new("RGB",(1280,800),"#243650")
        draw=ImageDraw.Draw(im)
        draw.ellipse((-100,-200,850,600),fill="#8d688c")
        draw.ellipse((680,20,1450,900),fill="#397e88")
        draw.polygon([(0,720),(400,300),(870,800)],fill="#c5936b")
        im.save(wall)
        wall_address=launcher.start(LINKS,port=0,layout="prism",avatar=True,columns=6,
                                    background=wall,dim=0,appearance_file=look)
        page.goto(wall_address)
        assert page.locator("body.prism-crystal:not(.plain)").count()==1
        assert page.locator(".wall").first.evaluate("(e)=>getComputedStyle(e).backgroundImage")!="none"
        if screenshots:
            page.screenshot(path=str(pathlib.Path(screenshots)/"crystal-wallpaper-1280x800.png"),full_page=True)
        assert not errors,errors
        assert pathlib.Path(look+".prism.json").is_file()
        browser.close()
print("Prism browser editing, persistence and responsive layout passed")
