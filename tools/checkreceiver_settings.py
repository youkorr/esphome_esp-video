"""Real loopback and touch browser tests for per-launcher receiver controls."""
import io
import json
import pathlib
import sys
import tempfile
import urllib.error
import urllib.request

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"portall"))
from PIL import Image
from playwright.sync_api import sync_playwright
import launcher
import receiver_settings
from secondary_display import Bridge, PATH

TOKEN="a"*40
VIEWER="b"*32
LINKS=[{"name":"Test","url":"https://example.test/"},
       {"name":"Écran secondaire","url":PATH,"icon":"portall-display"}]
out=io.BytesIO()
Image.new("RGB",(64,32),"red").save(out,"JPEG")
frame=out.getvalue()


def read(url):
    with urllib.request.urlopen(url,timeout=3) as r:
        return json.load(r)


def expect_http(url,status,data=None,origin=None):
    req=urllib.request.Request(url,data=data,headers={
        **({"Content-Type":"application/json"} if data is not None else {}),
        **({"Origin":origin} if origin else {})})
    try:
        with urllib.request.urlopen(req,timeout=3) as r:
            assert r.status==status,(r.status,status)
    except urllib.error.HTTPError as e:
        assert e.code==status,(e.code,status)


def main():
    with tempfile.TemporaryDirectory() as folder:
        path=pathlib.Path(folder)/"look.json"
        bridge=Bridge(TOKEN)
        url=launcher.start(LINKS,layout="prism",appearance_file=path,
                           secondary_display=bridge,port=0)
        origin=url.rstrip("/")
        endpoint=origin+receiver_settings.PATH
        assert read(endpoint)["secondary_display"]=={"available":True,"enabled":True}
        expect_http(endpoint,403,b'{"secondary_display":false}',"http://evil.test")
        expect_http(endpoint,400,b'{"airplay":true}',origin)
        assert bridge.viewer(VIEWER,True) and bridge.publish(frame,require_viewer=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":1280,"height":800},locale="fr-FR",has_touch=True)
            page.goto(url)
            page.locator("#appearance-open").tap()
            page.locator("#appearance-tab-receivers").tap()
            secondary=page.locator("#receiver-secondary_display")
            airplay=page.locator("#receiver-airplay")
            secondary.wait_for()
            assert secondary.get_attribute("aria-checked")=="true"
            assert airplay.is_disabled()
            secondary.tap()
            page.wait_for_function("document.querySelector('#receiver-secondary_display')?.getAttribute('aria-checked')==='false'")
            assert not bridge.viewer_active()
            assert not bridge.viewer(VIEWER,True)
            assert bridge.publish(frame,require_viewer=True)
            assert bridge.latest()[0] is None
            expect_http(origin+PATH,404)
            assert page.locator('a[href="/secondary-display"]').count()==0
            assert not read(endpoint)["secondary_display"]["enabled"]
            # The choice survives a new launcher instance. It cannot grant
            # access on a different, unprovisioned screen.
            restarted=Bridge(TOKEN)
            settings=receiver_settings.Settings(restarted,str(path)+".receivers.json")
            assert not settings.snapshot()["secondary_display"]["enabled"]
            assert not restarted.enabled()
            assert not receiver_settings.Settings(None,str(path)+".receivers.json").snapshot()["secondary_display"]["available"]
            page.locator("#receiver-secondary_display").tap()
            page.wait_for_function("document.querySelector('#receiver-secondary_display')?.getAttribute('aria-checked')==='true'")
            assert bridge.enabled()
            assert page.locator('a[href="/secondary-display"]').count()==1
            assert bridge.viewer(VIEWER,True)
            assert bridge.publish(frame,require_viewer=True)
            assert bridge.latest()[0]==frame
            # Other screen, no configured receiver: neither switch available.
            other=launcher.start(LINKS[:1],layout="prism",port=0)
            page.goto(other)
            page.locator("#appearance-open").tap()
            page.locator("#appearance-tab-receivers").tap()
            page.locator("#receiver-secondary_display").wait_for()
            assert page.locator("#receiver-secondary_display").is_disabled()
            assert page.locator("#receiver-airplay").is_disabled()
            # CarPlay provision is isolated, honest about backend availability,
            # and leaves the application accessible even when its UI is off.
            cp={"panel":"probe","name":"Portall CarPlay"}
            cp_link={"name":"CarPlay","url":receiver_settings.CARPLAY_PATH,"icon":"portall-carplay"}
            seen=[]
            def panel_status(name):
                seen.append(name)
                return {"carplay_hardware":{"wifi":"online","hci":"ready"}} if name=="probe" else None
            car=launcher.start(LINKS[:1]+[cp_link],layout="prism",carplay=cp,port=0,status=panel_status)
            base=car.rstrip("/")
            car_state=read(base+receiver_settings.CARPLAY_STATE)
            assert car_state["available"] and car_state["enabled"]
            assert not car_state["backend_ready"] and not car_state["connected"]
            probe=read(base+receiver_settings.CARPLAY_DIAGNOSTICS)
            assert probe["mfi"]=="unverified" and probe["backend"]=="not_installed"
            assert probe["panel_wifi"]=="online" and probe["panel_hci"]=="ready" and seen==["probe"]
            expect_http(other.rstrip("/")+receiver_settings.CARPLAY_DIAGNOSTICS,404)
            expect_http(other.rstrip("/")+receiver_settings.CARPLAY_PATH,404)
            expect_http(other.rstrip("/")+receiver_settings.PATH,400,b'{"carplay":true}',other.rstrip("/"))
            page.goto(car)
            assert page.locator('a[href="/carplay"]').count()==1
            page.goto(base+receiver_settings.CARPLAY_PATH)
            page.wait_for_function("document.querySelector('#status').textContent.includes('indisponible')")
            page.locator("#advanced summary").tap()
            page.locator("#diagnostics").wait_for(state="visible")
            assert "MFi" in page.locator("#diagnostics").inner_text()
            assert "Transport actif" in page.locator("#diagnostics").inner_text()
            expect_http(base+receiver_settings.PATH,403,b'{"carplay":false}',"http://evil.test")
            page.goto(car)
            page.locator("#appearance-open").tap()
            page.locator("#appearance-tab-receivers").tap()
            toggle=page.locator("#receiver-carplay")
            toggle.wait_for()
            assert toggle.is_enabled() and toggle.get_attribute("aria-checked")=="true"
            toggle.tap()
            page.wait_for_function("document.querySelector('#receiver-carplay')?.getAttribute('aria-checked')==='false'")
            assert not read(base+receiver_settings.CARPLAY_STATE)["enabled"]
            assert page.locator('a[href="/carplay"]').count()==1
            page.goto(base+receiver_settings.CARPLAY_PATH)
            page.wait_for_function("document.querySelector('#status').textContent.includes('désactivée')")
            # The comparison requires one explicit tap, not a keyboard.
            calls = []
            pending = {"code": "012345", "actions": ["confirm", "stop"], "available": True, "stage": "confirm_pairing"}
            def cp_control(name, payload=None):
                assert name == "probe"
                if payload is not None:
                    calls.append(payload)
                    return {"submitted": True}
                return pending
            test_car = launcher.start(LINKS[:1]+[cp_link], layout="prism", carplay=cp,
                                      port=0, status=panel_status, carplay_control=cp_control)
            for width, height in ((1280,800),(800,1280),(640,360)):
                page.set_viewport_size({"width":width,"height":height})
                page.goto(test_car.rstrip("/")+"/carplay")
                page.locator("#pairing").wait_for(state="visible")
                assert page.locator("#pair-code").inner_text() == "012345"
                assert page.locator("#pair-input").count() == 0
                assert not page.locator("#advanced").evaluate("(el) => el.open")
                assert page.locator("#pair-accept").is_enabled()
                for selector in ("#pair-code","#pair-accept","#pair-reject"):
                    rect = page.locator(selector).bounding_box()
                    assert rect and rect["x"] >= 0 and rect["y"] >= 0
                    assert rect["x"]+rect["width"] <= width+1 and rect["y"]+rect["height"] <= height+1
                assert not calls
            with page.expect_response(lambda r: r.url.endswith("/carplay/control") and r.request.method=="POST") as response:
                page.locator("#pair-accept").tap()
            assert response.value.status == 200
            assert calls == [{"action":"confirm","code":"012345"}]
            page.locator("#control-note").filter(has_text="Commande envoyée").wait_for()
            page.locator("#pairing").wait_for(state="visible")
            with page.expect_response(lambda r: r.url.endswith("/carplay/control") and r.request.method=="POST") as response:
                page.locator("#pair-reject").tap()
            assert response.value.status == 200
            assert calls[-1] == {"action":"stop"}
            browser.close()
        print("Receiver settings: touch, persistence, isolation and disabled stream OK")


if __name__=="__main__":
    main()
