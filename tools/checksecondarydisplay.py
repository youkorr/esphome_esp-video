"""Secondary display: optional routing, private frame ingestion and browser view."""
import io
import json
import pathlib
import tempfile
import sys
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))

from PIL import Image
import launcher
import run
import secondary_display as sd
from playwright.sync_api import sync_playwright

TOKEN = "a" * 40
config = {"enabled": True, "panel": "salon", "name": "Portall test"}
assert sd.for_screens({}, ("salon",)) is None
assert sd.for_screens(config, ("salon", "other")) is None
assert sd.for_screens(config, ("other",)) is None
assert sd.for_screens({**config, "enabled": False}, ("salon",)) is None
old = {"panels": [{"name": "salon", "token": "!secret untouched"}],
       "secondary_display": {"enabled": True, "panel": "salon", "token": TOKEN,
                             "windows_discovery_test": True}}
assert sd.migrate_options(old)
assert old["secondary_display"] == {"enabled": True, "panel": "salon", "name": "Portall", "portall_display": False, "display_audio": False, "display_fps": 15, "display_width": 1280, "display_quality": 65}
assert old["panels"][0]["token"] == "!secret untouched"
assert not sd.migrate_options(old)
empty = {}
assert sd.migrate_options(empty)
assert empty == {"secondary_display": {"enabled": False, "panel": "", "name": "Portall", "portall_display": False, "display_audio": False, "display_fps": 15, "display_width": 1280, "display_quality": 65}}
assert "windows_discovery_test" not in sd.normalized_options({**config, "windows_discovery_test": True})
legacy = {"secondary_display": {**config, "windows_discovery_test": True,
                               "portall_display": True, "display_fps": 30,
                               "display_width": 1280, "display_quality": 70}}
assert sd.migrate_options(legacy)
assert legacy["secondary_display"] == {**config, "portall_display": True, "display_audio": False,
                                      "display_fps": 30, "display_width": 1280,
                                      "display_quality": 70}
assert not sd.migrate_options(legacy)
assert sd.normalized_options({"display_audio": True})["display_audio"]
# Check both form schemas and both translations, not just runtime defaults.
import yaml
addon = pathlib.Path(__file__).resolve().parents[1] / "portall"
manifest = yaml.safe_load((addon / "config.yaml").read_text())
for section in ("options", "schema"):
    assert "windows_discovery_test" not in manifest[section]["secondary_display"]
for lang in ("fr", "en"):
    translation = yaml.safe_load((addon / "translations" / (lang + ".yaml")).read_text())
    assert "windows_discovery_test" not in translation["configuration"]["secondary_display"]["fields"]
assert sd.normalized_options({"display_fps": 999, "display_width": 2, "display_quality": "bad"})["display_fps"] == 60
assert sd.normalized_options({"display_fps": 45})["display_fps"] == 45
assert sd.normalized_options({"display_width": 2})["display_width"] == 320
assert sd.normalized_options({"display_quality": "bad"})["display_quality"] == 65
auto = sd.for_screens(config, ("salon",))
assert auto is not None and auto.name == "Portall test"
assert not auto.authorized("Bearer " + TOKEN)
key_file = sd.receiver_key_file(auto)
assert key_file.stat().st_mode & 0o777 == 0o600
assert key_file.parent.stat().st_mode & 0o777 == 0o700
assert auto.authorized("Bearer " + key_file.read_text().strip())
assert not sd.for_screens(config, ("salon",)).authorized("Bearer " + key_file.read_text().strip())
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
assert not bridge.viewer_active()
assert bridge.viewer("b" * 32, True) and bridge.viewer_active()
assert bridge.viewer("c" * 32, False) and bridge.viewer_active()
now[0] += sd.VIEW_TTL + .1
assert not bridge.viewer_active()
assert bridge.viewer("b" * 32, True) and bridge.viewer_active()
# A separate presence heartbeat extends only the current, still-live viewer.
now[0] += 3
assert bridge.renew_viewer("c" * 32) and bridge.viewer_active()
now[0] += 1
assert bridge.renew_viewer("b" * 32)
now[0] += 3
assert bridge.viewer_active()
assert bridge.viewer("b" * 32, False) and not bridge.viewer_active()
assert bridge.renew_viewer("b" * 32) and not bridge.viewer_active()
assert bridge.viewer("b" * 32, True)
now[0] += sd.VIEW_TTL + .1
assert bridge.renew_viewer("b" * 32) and not bridge.viewer_active()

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
on = launcher.start(links, port=0, clock=False, secondary_display=sd.Bridge(TOKEN, name="<Portall>"))
assert on
page_url = on.rstrip("/") + sd.PATH
frame_url = on.rstrip("/") + sd.FRAME
body = request(page_url)
assert TOKEN.encode() not in body
assert b"&lt;Portall&gt;" in body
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
    page.locator("#frame").click()
    page.locator("#home").wait_for(state="visible")
    page.locator("#status").wait_for(state="visible", timeout=5000)
    page.locator("#home").click()
    assert page.url == on
    browser.close()
# Exercise actual startup with two screens sharing the normal home, not just
# a hand-constructed receiver page. Check saved Prism choices and privacy.
with tempfile.TemporaryDirectory() as folder:
    run.AVATAR_DIR = str(pathlib.Path(folder) / "avatar")
    run.WALLPAPER_DIR = str(pathlib.Path(folder) / "wallpaper")
    ordinary = [{"name": "Video", "url": "https://example.com", "icon": "tv"}]
    shared_config = {"links": ordinary, "locale": "fr-FR", "launcher_layout": "prism",
                     "launcher_clock": False, "secondary_display": config}
    panels = [{"name": "salon", "url": "launcher", "host": "127.0.0.2"},
              {"name": "other", "url": "launcher", "host": "127.0.0.3",
               "assistant_home": True}]
    shared_file = pathlib.Path(run.appearance_file("") + ".prism.json")
    shared_file.parent.mkdir(parents=True)
    state = launcher.prism_ui.defaults(ordinary)
    state["palette"] = "daylight"
    state["tiles"][0]["home"] = True
    shared_file.write_text(json.dumps(state))
    run._config = shared_config
    run._SCREENS.update({p["name"]: p for p in panels})
    assert run.secondary_target(shared_config, panels) == "salon"
    assert run.secondary_target(shared_config, [{**panels[0], "enabled": False}]) is None
    assert run.secondary_target(shared_config, [{**panels[0], "url": "http://example.com"}]) is None
    assert run.secondary_target(shared_config, [{**panels[0], "kiosk_mode": True}]) is None
    shared, individual = run.start_launchers(shared_config, panels)
    assert shared and "salon" in individual and "other" not in individual
    assert individual["salon"][0] != shared
    assert "_secondary_auto" in individual["salon"][1]
    run.route_to_launcher(panels, shared, individual)
    chosen, other = panels
    assert chosen["url"] != other["url"]
    assert chosen.get("assistant") is None
    assert other["assistant"] == shared.rstrip("/")
    assert chosen["launcher_links"] == ordinary
    assert shared_config["links"] == ordinary and "launchers" not in shared_config
    request(other["url"].rstrip("/") + sd.PATH, code=404)
    request(other["url"].rstrip("/") + sd.FRAME, code=404)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(locale="fr-FR", viewport={"width": 1024, "height": 600})
        page.goto(chosen["url"])
        assert page.locator('a.tile[href="https://example.com"]').is_visible()
        assert not page.locator('a.tile[href="/secondary-display"]').is_visible()
        page.locator('[data-crystal-nav="apps"]').click()
        tile = page.locator('a.tile[href="/secondary-display"]')
        tile.wait_for(state="visible")
        assert "Écran secondaire" in tile.inner_text()
        tile.click()
        page.locator("#heading").wait_for(state="visible")
        assert page.url.endswith(sd.PATH)
        page.locator("#home").click()
        page.goto(other["url"])
        page.locator('[data-crystal-nav="apps"]').click()
        assert page.locator('a.tile[href="/secondary-display"]').count() == 0
        browser.close()
    assert json.loads(shared_file.read_text()) == state
print("Secondary display bridge and automatic shared-launcher routing: passed")
