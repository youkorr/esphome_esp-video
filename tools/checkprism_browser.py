"""Prism: actual home/app views, avatar rendering, centered tiles and persistent Studio."""
import os
import pathlib
import sys
import tempfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"portall"))
import launcher
import voice
from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw
from io import BytesIO

LINKS=[{"name":name,"url":"https://example.test/"+str(i),"icon":icon}
       for i,(name,icon) in enumerate([("Home Assistant","home-assistant"),("Jellyfin","jellyfin"),("YouTube","youtube"),("Netflix","netflix"),("Orange TV","orange"),("Google","internet"),("Fichiers","dossier"),("Photos","web"),("Alist","dossier"),("Stremio","stremio")])]
LINKS.append({"name":"TV","url":"switch.tv"})

def avatar_visible(page):
    av=page.locator("#av")
    assert av.is_visible()
    r=av.bounding_box()
    card=page.locator('[data-key="assistant"]').bounding_box()
    assert r and card and r["width"]>=60 and r["height"]>=45, (r,card)
    assert r["x"]>=card["x"]-1 and r["y"]>=card["y"]-1
    assert r["x"]+r["width"]<=card["x"]+card["width"]+1
    assert r["y"]+r["height"]<=card["y"]+card["height"]+1
    # Pixel-level check: real blue/cyan eye pixels must be present in the
    # original SVG, not just a nonempty DOM bounding box.
    page.evaluate("window.portallAvatar.stand('neutral');window.portallAvatar.set('neutral')")
    image=Image.open(BytesIO(av.screenshot())).convert("RGB")
    assert sum(1 for r,g,b in image.getdata() if b>150 and g>100 and b>r+55 and g>r+35)>30

def floating(page):
    now=page.locator("header .now")
    styles=now.evaluate("(e)=>{let s=getComputedStyle(e);return [s.backgroundColor,s.backgroundImage,s.borderTopWidth,s.boxShadow,s.backdropFilter,getComputedStyle(e,'::before').content]}")
    assert styles==["rgba(0, 0, 0, 0)","none","0px","none","none","none"],styles

def centered(page):
    for tile in page.locator("#prism-grid .prism-cell:not([hidden]) a.tile").all():
        r=tile.bounding_box()
        for selector in (".icon",".name"):
            b=tile.locator(selector).bounding_box()
            assert r and b and abs((r["x"]+r["width"]/2)-(b["x"]+b["width"]/2))<=3,(selector,r,b)

def single_navigation(page):
    assert page.locator('#appearance-open').count()==1
    assert page.locator('#prism-edit').count()==1
    assert page.locator('#crystal-rail #appearance-open').is_visible()
    assert page.locator('#crystal-rail #prism-edit').is_visible()
    assert page.locator('header #appearance-open, #prism-head button').count()==0

def hologram(page):
    avatar_visible(page)
    orb=page.locator(".prism-companion .brand-mark")
    box=orb.bounding_box()
    assert box and box["width"]>=200 and abs(box["width"]-box["height"])<=3,box
    assert page.locator("header").is_hidden()
    assert page.locator(".wall").first.is_hidden()
    assert page.locator("#av").count()==1
    for raw,state in (("surprised","listen"),("thinking","think"),("happy","speak"),("neutral","neutral")):
        page.evaluate("(raw)=>window.portallAvatar.stand(raw)",raw)
        page.wait_for_function("(state)=>document.querySelector('.prism-companion').dataset.voiceState===state",arg=state)
        if state!="neutral":
            page.wait_for_function("(state)=>document.querySelector('#av').dataset.px===state",arg=state)
        if state=="speak":
            mouth=page.locator("#av .px-talk")
            assert mouth.is_visible()
            first=mouth.get_attribute("ry")
            page.wait_for_function("(ry)=>document.querySelector('#av .px-talk').getAttribute('ry')!==ry",arg=first)
        if state=="neutral":
            page.wait_for_function("getComputedStyle(document.querySelector('#av .px-talk')).display==='none'")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

def hologram_expressions(page):
    # Test the original face in the actual holographic view, not a second avatar.
    av=page.locator("#av")
    page.evaluate("window.portallAvatar.weather('');window.portallAvatar.stand('neutral');window.portallAvatar.set('neutral')")
    eyes=av.locator(".pb .pr")
    page.wait_for_function("document.querySelector('#av').dataset.px==='neutral'")
    normal=eyes.evaluate_all("(els)=>els.map(e=>getComputedStyle(e).d)")
    for expression in ("happy","wink","surprised","angry","sad","tired","laugh","love","dizzy","suspicious"):
        page.evaluate("(m)=>window.portallAvatar.set(m)",expression)
        page.wait_for_function("(m)=>document.querySelector('#av').dataset.px===m",arg=expression)
        if expression in ("laugh","love","dizzy"):
            assert av.locator(".px-"+expression).is_visible()
        else:
            page.wait_for_function("(normal)=>Array.from(document.querySelectorAll('#av .pb .pr')).some((e,i)=>getComputedStyle(e).d!==normal[i])",arg=normal)
    page.evaluate("window.portallAvatar.set('neutral');window.portallAvatar.weather('hot')")
    page.wait_for_function("document.querySelector('#av').dataset.px==='hot'")
    assert av.locator(".acc.sweat").is_visible()
    page.evaluate("window.portallAvatar.weather('cold')")
    assert av.locator(".acc.flake").is_visible()
    page.evaluate("window.portallAvatar.weather('');window.portallAvatar.set('neutral')")

def nav(page,name):
    page.locator('[data-crystal-nav="'+name+'"]').click()
    assert page.locator('[data-crystal-nav="'+name+'"]').get_attribute("aria-current")=="page"
    assert page.locator("#prism-head, #prism-empty").count()==0
    assert page.locator("body.prism-assistant-view").count()==int(name=="assistant")
    for item in page.locator("#crystal-rail button span").all():
        assert item.inner_text().strip()

def automatic_voice_navigation(browser):
    # Drive the existing /voice long-poll endpoint with the real Voice class,
    # without needing a live Home Assistant server or a physical satellite.
    satellite=voice.Voice("", "")
    address=launcher.start(LINKS,port=0,layout="prism",avatar=True,voice=satellite)
    page=browser.new_page(viewport={"width":1280,"height":800},locale="fr-FR")
    errors=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    def state(raw,mood):
        satellite._set(raw)
        page.wait_for_function("(mood)=>document.querySelector('#av').dataset.voice===mood",arg=mood)
    def selected(name):
        return page.locator('[data-crystal-nav="'+name+'"][aria-current="page"]')
    try:
        page.goto(address)
        selected("home").wait_for()
        state("listening","surprised")
        selected("assistant").wait_for()
        assert page.locator("body.prism-assistant-view").count()==1
        state("processing","thinking")
        assert selected("assistant").count()==1
        state("responding","happy")
        assert page.locator("#av .px-talk").is_visible()
        state("idle","neutral")
        assert selected("assistant").count()==1
        selected("home").wait_for()
        assert page.locator("header").is_visible()
        # A new request before the return timer expires keeps the scene open.
        state("listening","surprised")
        selected("assistant").wait_for()
        state("idle","neutral")
        state("listening","surprised")
        page.wait_for_timeout(1400)
        assert selected("assistant").count()==1
        state("idle","neutral")
        selected("home").wait_for()
        # Manual Assistant is not automatically closed.
        nav(page,"assistant")
        state("listening","surprised")
        state("responding","happy")
        state("idle","neutral")
        page.wait_for_timeout(1400)
        assert selected("assistant").count()==1
        nav(page,"home")
        # Manual departure from an automatic scene wins over later states.
        state("listening","surprised")
        selected("assistant").wait_for()
        nav(page,"apps")
        state("processing","thinking")
        state("responding","happy")
        state("idle","neutral")
        page.wait_for_timeout(1400)
        assert selected("apps").count()==1
        # A voice command to open an app still uses the original sender path.
        state("listening","surprised")
        selected("assistant").wait_for()
        page.evaluate("window.__udispFollow=(url)=>window.followed=url")
        assert page.evaluate("(url)=>window.portallAvatar.open(url)",LINKS[2]["url"])
        page.wait_for_function("(url)=>window.followed===url",arg=LINKS[2]["url"])
        state("idle","neutral")
        selected("home").wait_for()
        # Never interrupt an editing session or an open settings dialog.
        page.locator("#prism-edit").click()
        state("listening","surprised")
        assert page.locator("#prism-tools").is_visible()
        assert page.locator("body.prism-assistant-view").count()==0
        state("idle","neutral")
        page.locator("#prism-cancel").click()
        page.locator("#appearance-open").click()
        page.locator("#appearance-dialog").wait_for(state="visible")
        state("listening","surprised")
        assert page.locator("#appearance-dialog").is_visible()
        assert page.locator("body.prism-assistant-view").count()==0
        state("idle","neutral")
        page.locator("#appearance-close").click()
        assert not errors,errors
    finally:
        page.close()

with tempfile.TemporaryDirectory() as tmp:
    look=str(pathlib.Path(tmp)/"look.json")
    # Reproduce a detached position left by 4.71.1.
    pathlib.Path(look+".prism-avatar").write_text('{"x":0.95,"y":0.95}')
    address=launcher.start(LINKS,port=0,layout="prism",avatar=True,columns=6,appearance_file=look)
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        page=browser.new_page(viewport={"width":1280,"height":800},locale="fr-FR")
        errors=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.goto(address)
        grid=page.locator("#prism-grid")
        cells=grid.locator(".prism-cell")
        visible=grid.locator(".prism-cell:not([hidden])")
        assert cells.count()==12 and visible.count()==0
        assert page.locator("#prism-head, #prism-empty").count()==0
        single_navigation(page)
        assert page.locator("#quick-panel").count()==0
        assert not page.locator("#av").is_visible()
        floating(page)
        # Sidebar must open the real HA link even when it is not pinned.
        page.evaluate("window.__udispFollow=(url)=>window.haFollowed=url")
        page.locator('[data-crystal-nav="ha"]').click()
        assert page.evaluate("window.haFollowed")==LINKS[0]["url"]
        page.evaluate("delete window.__udispFollow")
        nav(page,"apps")
        assert visible.count()==11 and not page.locator("#av").is_visible()
        stremio=page.locator("a.tile").filter(has_text="Stremio").locator(".icon img")
        assert stremio.is_visible()
        stremio.evaluate("(img)=>img.decode()")
        assert stremio.evaluate("(img)=>img.naturalWidth > 0 && img.naturalHeight > 0")
        centered(page)
        nav(page,"assistant")
        assert visible.count()==1
        hologram(page)
        hologram_expressions(page)
        nav(page,"home")
        order=cells.evaluate_all("(els)=>els.map(e=>e.dataset.key)")
        page.locator("#prism-edit").click()
        assert visible.count()==12
        assert page.locator('#prism-edit').get_attribute('aria-expanded')=='true'
        assert page.locator("#prism-head, #prism-empty").count()==0
        assert page.locator("#prism-tools").is_visible()
        cells.nth(1).locator(".prism-pick").click()
        cells.nth(2).locator(".prism-pick").click()
        assert cells.evaluate_all("(els)=>els.map(e=>e.dataset.key)")[1:3]==order[1:3][::-1]
        page.locator('#prism-tools [data-size="2x2"]').click()
        page.locator('#prism-tools [data-color="4"]').click()
        page.locator('#prism-tools [data-toggle="frame"]').click()
        page.locator('#prism-tools [data-toggle="home"]').click()
        cells.nth(2).locator(".prism-pick").click()
        grid.locator('[data-key="assistant"] .prism-pick').click()
        page.locator('#prism-tools [data-toggle="home"]').click()
        page.locator('#prism-tools [data-palette="dusk"]').click()
        with page.expect_navigation():
            page.locator("#prism-save").click()
        assert cells.evaluate_all("(els)=>els.map(e=>e.dataset.key)")[1:3]==order[1:3][::-1]
        assert cells.nth(2).get_attribute("data-size")=="2x2"
        assert cells.nth(2).get_attribute("data-color")=="4"
        assert cells.nth(2).get_attribute("data-frame")=="false"
        assert cells.nth(2).get_attribute("data-home")=="true"
        assert visible.count()==2
        avatar_visible(page)
        nav(page,"apps")
        assert cells.nth(2).is_visible()
        assert cells.nth(2).locator("a.tile").evaluate("(e)=>getComputedStyle(e).borderColor")=="rgba(0, 0, 0, 0)"
        nav(page,"home")
        page.locator("#prism-edit").click()
        page.locator('#prism-tools [data-palette="daylight"]').click()
        page.locator("#prism-cancel").click()
        assert page.locator("body.prism-dusk").count()==1
        page.locator("#prism-edit").click()
        page.locator("#prism-clear-home").click()
        page.locator("#prism-cancel").click()
        assert visible.count()==2
        screenshots=os.environ.get("PRISM_SCREENSHOTS")
        for w,h in ((1280,800),(800,1280),(1024,600)):
            page.set_viewport_size({"width":w,"height":h})
            for palette in ("midnight","dusk","daylight","obsidian","opal","spectrum","amber"):
                page.locator("#prism-edit").click()
                page.locator(f'#prism-tools [data-palette="{palette}"]').click()
                with page.expect_navigation():
                    page.locator("#prism-save").click()
                assert page.locator("body.prism-"+palette).count()==1
                crystal=palette in ("obsidian","opal","spectrum","amber")
                assert page.locator("body.prism-crystal").count()==int(crystal)
                assert page.locator("#crystal-rail").is_visible()
                single_navigation(page)
                assert page.locator("#prism-head, #prism-empty").count()==0
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                floating(page)
                avatar_visible(page)
                centered(page)
                if screenshots:
                    pathlib.Path(screenshots).mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(pathlib.Path(screenshots)/f"prism-{palette}-{w}x{h}-home.png"),full_page=True)
                nav(page,"apps")
                assert all(n.inner_text().strip() for n in page.locator("#prism-grid .prism-cell:not([hidden]) a.tile .name").all())
                centered(page)
                if screenshots:
                    page.screenshot(path=str(pathlib.Path(screenshots)/f"prism-{palette}-{w}x{h}-apps.png"),full_page=True)
                nav(page,"assistant")
                hologram(page)
                if screenshots and palette=="spectrum":
                    page.screenshot(path=str(pathlib.Path(screenshots)/f"prism-hologram-{w}x{h}.png"),full_page=True)
                nav(page,"home")
                assert page.locator("header").is_visible()
        page.set_viewport_size({"width":1280,"height":800})
        page.locator('[data-crystal-nav="studio"]').click()
        assert page.locator("#prism-tools").is_visible()
        page.locator("#prism-cancel").click()
        page.locator('[data-crystal-nav="settings"]').click()
        page.locator("#appearance-dialog").wait_for(state="visible")
        page.locator("#appearance-close").click()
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
        floating(page)
        avatar_visible(page)
        if screenshots:
            page.screenshot(path=str(pathlib.Path(screenshots)/"crystal-wallpaper-1280x800.png"),full_page=True)
        page.locator("#prism-edit").click()
        page.locator("#prism-clear-home").click()
        with page.expect_navigation():
            page.locator("#prism-save").click()
        assert visible.count()==0
        assert page.locator("body.prism-amber").count()==1
        nav(page,"assistant")
        hologram(page)
        nav(page,"apps")
        assert visible.count()==11
        nav(page,"home")
        assert visible.count()==0
        assert not errors,errors
        assert pathlib.Path(look+".prism.json").is_file()
        automatic_voice_navigation(browser)
        browser.close()
print("Prism views, centered icons, floating widgets, visible avatar and Studio persistence passed")
