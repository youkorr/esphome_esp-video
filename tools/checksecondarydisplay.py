"""Secondary display: optional routing, private frame ingestion and browser view."""
import io
import pathlib
import sys
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))

from PIL import Image
import launcher
import secondary_display as sd
from playwright.sync_api import sync_playwright

TOKEN = "a" * 40
config = {"enabled": True, "panel": "salon", "token": TOKEN}
assert sd.for_screens({}, ("salon",)) is None
assert sd.for_screens(config, ("salon", "other")) is None
assert sd.for_screens(config, ("other",)) is None
assert sd.for_screens({**config, "token": "short"}, ("salon",)) is None
now = [0.0]
bridge = sd.Bridge(TOKEN, clock=lambda: now[0])
assert not bridge.authorized("Bearer wrong")
assert bridge.authorized("Bearer " + TOKEN)
assert not bridge.publish(b"bad")
out = io.BytesIO()
Image.new("RGB", (64, 32), "red").save(out, "JPEG")
frame = out.getvalue()
assert bridge.publish(frame)
assert bridge.latest() == (frame, 1, False)
assert bridge.latest(1) == (None, 1, False)
now[0] = 3
assert bridge.latest() == (None, 1, True)

def request(url, data=None, headers=None, code=200):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers or {}), timeout=4) as response:
            assert response.status == code, response.status
            return response.read()
    except urllib.error.HTTPError as error:
        assert error.code == code, error.code

links = [{"name": "Secondary display", "url": sd.PATH, "icon": "bureau"}]
off = launcher.start(links, port=0, clock=False)
assert off
request(off.rstrip("/") + sd.PATH, code=404)
on = launcher.start(links, port=0, clock=False, secondary_display=sd.Bridge(TOKEN))
assert on
page_url = on.rstrip("/") + sd.PATH
frame_url = on.rstrip("/") + sd.FRAME
assert TOKEN.encode() not in request(page_url)
assert request(frame_url, code=204) == b""
headers = {"Content-Type": "image/jpeg", "Authorization": "Bearer " + TOKEN}
request(frame_url, frame, {"Content-Type": "image/jpeg"}, 403)
request(frame_url, frame, {**headers, "Origin": "http://evil.example"}, 403)
request(frame_url, b"bad", headers, 400)
request(frame_url, frame, headers, 204)
assert request(frame_url) == frame
with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto(page_url)
    request(frame_url, frame, headers, 204)
    page.locator("#frame").wait_for(state="visible", timeout=4000)
    page.locator("#status").wait_for(state="visible", timeout=5000)
    page.locator("#home").click()
    assert page.url == on
    browser.close()
print("Secondary display bridge: passed")
