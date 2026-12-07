"""Native adapter UI/navigation tests. A fixture is not an iPhone."""
import ast
import pathlib
import sys
import urllib.request
import urllib.error
import urllib.parse
import threading
import time
from PIL import Image
import io
from playwright.sync_api import sync_playwright,expect
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"portall"))
import launcher
import native_airplay

source=ast.parse((ROOT/"components/portall/ha_send.py").read_text())
nodes=[n for n in source.body if isinstance(n,(ast.ClassDef,ast.FunctionDef))
       and n.name in ("NativeAirplaySession","NativeAirplayWatch","native_airplay_base")]
ns={"urllib":urllib,"threading":threading,"time":time,"json":__import__("json")}
exec(compile(ast.Module(body=nodes,type_ignores=[]),"<session>","exec"),ns)
Session=ns["NativeAirplaySession"]
canonical=ns["native_airplay_base"]
assert canonical("http://127.0.0.1:8124/?panel=salon")=="http://127.0.0.1:8124"
assert canonical("http://192.168.1.15:8124/?panel=salon") is None
assert canonical("http://user@127.0.0.1:8124/") is None
assert canonical("http://127.0.0.1:8124/other") is None
s=Session()
home="http://127.0.0.1:1234/"
viewer=home+"airplay-native"
previous="https://example.test/"
assert s.request(False,home,viewer) is None
assert s.request(True,previous,viewer,allowed=False) is None
assert s.request(True,previous,viewer)==viewer
assert s.request(True,viewer,viewer) is None
assert s.request(False,viewer,viewer,allowed=False) is None
assert s.request(False,viewer,viewer)==previous
assert s.request(True,home,viewer)==viewer
assert s.request(False,previous,viewer) is None
assert s.request(True,home,viewer,manual=True) is None
assert s.request(True,home,viewer)==viewer
assert s.request(False,home,viewer) is None

class Fixture:
    native=True
    on=False
    pin=""
    active=False
    phase="off"
    session=False
    media=""
    def enabled(self):return self.on
    def start(self):self.on=True;self.phase="starting"
    def stop(self):self.on=False;self.pin="";self.active=False;self.session=False;self.media="";self.phase="off"
    def status(self):return self.phase
    def state(self):
        return {"enabled":self.on,"registered":self.on,"pin":self.pin,"active":self.active,
                "session":self.session,"media":self.media,"frame_ready":self.active}
    def frame(self):
        if not self.active:return None
        buf=io.BytesIO()
        Image.new("RGB",(64,64),"red").save(buf,"JPEG")
        return buf.getvalue()

receiver=Fixture()
url=launcher.start([{"name":"Test","url":"https://example.test/"}],
                   layout="prism",airplay_receiver=receiver,port=0)
base=url.rstrip("/")
with sync_playwright() as pw:
    browser=pw.chromium.launch(args=["--no-sandbox"])
    page=browser.new_page(viewport={"width":1280,"height":800},locale="fr-FR",has_touch=True)
    page.goto(url)
    page.locator("#appearance-open").tap()
    page.locator("#appearance-tab-receivers").tap()
    toggle=page.locator("#receiver-airplay")
    toggle.wait_for()
    toggle.tap()
    page.wait_for_function("document.querySelector('#receiver-airplay')?.getAttribute('aria-checked')==='true'")
    assert receiver.on
    expect(toggle).to_contain_text("Démarrage")
    receiver.phase="ready"
    expect(toggle).to_contain_text("Prêt",timeout=3000)
    receiver.on=False
    receiver.phase="error"
    expect(toggle).to_contain_text("Erreur",timeout=3000)
    expect(toggle).to_have_attribute("aria-checked","false")
    toggle.tap()
    expect(toggle).to_contain_text("Démarrage",timeout=3000)
    receiver.phase="ready"
    expect(toggle).to_contain_text("Prêt",timeout=3000)
    assert page.locator('a[href="/airplay-native"]').count()==0
    # The real background watcher must see the actual receiver state from
    # a panel-qualified launcher URL, not a synthetic pending=True flag.
    watch=ns["NativeAirplayWatch"](canonical(url+"?panel=salon"))
    receiver.pin="0042"
    # Dashboard must show the PIN independently of the sender watcher.
    expect(page.locator("#native-airplay-prompt")).to_be_visible(timeout=3000)
    expect(page.locator("#native-airplay-code")).to_have_text("0042")
    receiver.pin=""
    expect(page.locator("#native-airplay-prompt")).not_to_be_visible(timeout=3000)
    receiver.pin="0042"
    deadline=time.monotonic()+3
    while not watch.pending and time.monotonic()<deadline:
        time.sleep(.05)
    assert watch.pending
    nav=Session()
    destination=nav.request(watch.pending,url,watch.url)
    assert destination==base+native_airplay.PATH
    # Test the independent dashboard path without a synthetic page.goto.
    receiver.pin=""
    receiver.session=True
    expect(page.locator("#native-airplay-hint")).to_contain_text("en attente de la vidéo")
    page.wait_for_timeout(3500)
    assert watch.pending,"authentication-to-media transition lost"
    receiver.active=True
    receiver.media="audio"
    expect(page.locator("#native-airplay-hint")).to_contain_text("Audio AirPlay")
    receiver.media="video"
    expect(page.locator("#native-airplay-picture")).to_be_visible(timeout=5000)
    page.wait_for_function("document.querySelector('#native-airplay-picture').naturalWidth===64")
    page.goto(destination)
    expect(page.locator("#wait")).not_to_be_visible()
    page.wait_for_function("document.querySelector('#frame').naturalWidth===64")
    receiver.stop()
    expect(page.locator("#frame")).not_to_be_visible()
    page.goto(url)
    browser.close()
try:
    urllib.request.urlopen(urllib.request.Request(base+native_airplay.STATE,
                           headers={"Host":"example.test"}))
except urllib.error.HTTPError as error:
    assert error.code==403
else:
    raise AssertionError("non-local Host was allowed")
print("Native AirPlay: session navigation, local PIN/frame, receiver switch and Host guard OK")
