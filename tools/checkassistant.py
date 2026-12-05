#!/usr/bin/env python3
"""Real original avatar scene and sender session lifecycle; no hardware needed."""
import json
import os
import pathlib
import sys
import threading
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "portall"))
sys.path.insert(0, str(ROOT / "components" / "portall"))
import ha_send
import launcher
import run
from playwright.sync_api import sync_playwright
from PIL import Image


class Voice:
    def __init__(self):
        self.condition = threading.Condition()
        self.version = 0
        self.mood = "neutral"

    def set(self, mood):
        with self.condition:
            self.mood = mood
            self.version += 1
            self.condition.notify_all()

    def wait(self, since):
        with self.condition:
            self.condition.wait_for(lambda: self.version != since, .2)
            return self.version, self.mood


def until(fn, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(.025)
    return False


def main():
    s = ha_send.AssistantSession()
    assert not s.wanted("neutral", 0, False)
    assert s.wanted("surprised", 1, False)
    assert s.wanted("thinking", 2, True)
    assert s.wanted("happy", 3, True)
    assert s.wanted("neutral", 4, True)
    assert s.wanted("neutral", 5, True)
    assert s.wanted("surprised", 5.1, True)  # cancel pending return
    assert s.wanted("neutral", 6, True)
    assert not s.wanted("neutral", 7.3, True)
    s.dismiss()
    assert not s.wanted("happy", 8, False)
    assert not s.wanted("neutral", 9, False)
    assert s.wanted("surprised", 10, False)
    assert not s.wanted("thinking", 11, True, allowed=False)
    print("ok: assistant session, manual dismissal, grace, new request and alert/dark gating")

    v = Voice()
    weather = {"condition": "fog", "text": "6°C"}
    base = launcher.start([{"name":"Video","url":"https://example.com"}],
                          avatar=True, voice=v, weather=lambda: weather,
                          port=launcher.ANY_PORT)
    assert base
    with urllib.request.urlopen(base.rstrip("/") + "/assistant-state?v=-1") as resp:
        assert json.load(resp) == {"v":0,"mood":"neutral","enabled":True}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None,
                                    args=["--no-sandbox"])
        context = browser.new_context(viewport={"width":800,"height":480})
        main_page = context.new_page()
        weather_page = context.new_page()
        weather_page.goto(base)
        weather_page.locator("#sky .fog-icon").wait_for()
        assert weather_page.locator("#temp").inner_text() == "6°C"
        assert weather_page.locator("#sky").inner_text() == ""
        # Test dynamic weather refresh too, without waiting two minutes.
        weather_page.add_init_script("""(() => {
            const real = window.setInterval;
            window.setInterval = (fn, delay) => real(fn, delay === 120000 ? 50 : delay);
        })()""")
        weather_page.reload()
        weather["condition"] = "sunny"
        weather_page.wait_for_function("!document.querySelector('#sky svg')")
        weather["condition"] = "fog"
        weather_page.locator("#sky .fog-icon").wait_for()
        # The same icon is present on the saver, independently of the layout.
        weather_page.goto(base.rstrip("/") + "/saver")
        weather_page.locator("#sky .fog-icon").wait_for()
        weather_page.close()
        main_page.goto("data:text/html,<input value=kept><video></video>")
        main_page.locator("input").fill("session still here")
        original_url = main_page.url
        original = ha_send.Screencast(main_page, 800, 480, 70)
        overlay = ha_send.AssistantOverlay(context, base.rstrip("/"), 800, 480, 70)
        for mood, px in [("surprised","listen"),("thinking","think"),("happy","speak")]:
            v.set(mood)
            assert until(lambda: overlay.watch.mood == mood)
            overlay.show(mood, time.monotonic(), main_page)
            assert overlay.on
            assert overlay.picture.mode == "RGBA"
            assert overlay.picture.width <= 144
            assert overlay.picture.getchannel("A").getextrema()[0] == 0
            assert overlay.picture.getchannel("A").getextrema()[1] > 0
            background = Image.new("RGB", (800, 480), "#734592")
            composed = overlay.draw(background.copy())
            assert composed.getpixel((0, 0)) == background.getpixel((0, 0))
            assert composed.getpixel((799, 479)) == background.getpixel((799, 479))
            assert composed.tobytes() != background.tobytes()
            overlay.page.wait_for_function(
                "(px) => document.querySelector('#av').dataset.px === px", arg=px)
            assert main_page.url == original_url
            assert main_page.locator("input").input_value() == "session still here"
        assert overlay.page.locator("#av svg").count() == 1
        assert 64 <= overlay.page.locator("#av").bounding_box()["width"] <= 144
        v.set("neutral")
        assert until(lambda: overlay.watch.mood == "neutral")
        overlay.hide()
        assert not overlay.on
        assert overlay.picture is None
        assert overlay.draw(background.copy()).tobytes() == background.tobytes()
        assert overlay.page.url == "about:blank"
        assert main_page.url == original_url
        assert main_page.locator("input").input_value() == "session still here"
        original.pause()
        browser.close()
    print("ok: fog vector, original eyes/mouth, transparent overlay, preserved browser page")

    # The shared follower must not take over several panels.
    old = run._config
    try:
        run._config = {"links":[{"name":"Video","url":"https://example.com"}]}
        panels = [{"name":"a","url":"launcher"},{"name":"b","url":"launcher"}]
        run.route_to_launcher(panels, base)
        assert not any("assistant" in p for p in panels)
        panels = [{"name":"a","url":"launcher","assistant_overlay":True},
                  {"name":"b","url":"launcher"}]
        run.route_to_launcher(panels, base)
        assert panels[0]["assistant"] == base.rstrip("/")
        assert "assistant" not in panels[1]
        panels = [{"name":"a","url":"launcher","assistant_overlay":False}]
        run.route_to_launcher(panels, base)
        assert "assistant" not in panels[0]
    finally:
        run._config = old
    print("ok: panel selection and opt-out")


if __name__ == "__main__":
    main()
