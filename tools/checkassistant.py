#!/usr/bin/env python3
"""Real launcher Home avatar, voice navigation and fog regression."""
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
    assert not s.request_home("neutral")
    assert not s.request_home("surprised", allowed=False)
    assert s.request_home("surprised")
    assert not s.request_home("thinking")
    assert not s.request_home("happy")
    assert not s.request_home("neutral")
    assert not s.request_home("surprised", manual=True)
    assert not s.request_home("happy")
    assert not s.request_home("neutral")
    assert s.request_home("thinking")
    print("ok: one Home request per voice session, manual and alert/dark priority")

    v = Voice()
    weather = {"condition": "fog", "text": "6°C"}
    base = launcher.start([{"name":"Video","url":"https://example.com"}],
                          avatar=True, voice=v, weather=lambda: weather, layout="prism",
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
        watch = ha_send.AssistantWatch(base)
        session = ha_send.AssistantSession()
        for mood, px in [("surprised","listen"),("thinking","think"),("happy","speak")]:
            v.set(mood)
            assert until(lambda: watch.mood == mood)
            if session.request_home(watch.mood):
                assert not ha_send.select_assistant_home(main_page, base)
                assert ha_send.go_to(main_page, base)
            main_page.wait_for_function(
                "(px) => document.querySelector('#av').dataset.px === px", arg=px)
            assert main_page.url.rstrip("/") == base.rstrip("/")
            assert main_page.locator("#av svg").count() == 1
            assert len(context.pages) == 1
        v.set("neutral")
        assert until(lambda: watch.mood == "neutral")
        assert not session.request_home(watch.mood)
        assert main_page.url.rstrip("/") == base.rstrip("/")
        # Reuse the same home document and switch a Prism subview to Home.
        main_page.locator('[data-crystal-nav="apps"]').click()
        main_page.evaluate("window.__homeMarker = 42")
        v.set("surprised")
        assert until(lambda: watch.mood == "surprised")
        assert session.request_home(watch.mood)
        assert ha_send.select_assistant_home(main_page, base)
        assert main_page.locator('[data-crystal-nav="home"]').get_attribute("aria-current") == "page"
        assert main_page.evaluate("window.__homeMarker") == 42
        # The saver has no voice subscription, and the old assistant scene is gone.
        main_page.goto(base.rstrip("/") + "/saver")
        assert "/voice?" not in main_page.content()
        v.set("thinking")
        main_page.wait_for_timeout(350)
        assert main_page.locator("#av").get_attribute("data-px") != "think"
        response = main_page.goto(base.rstrip("/") + "/assistant")
        assert response.status == 404 or main_page.title() != "Portall Assistant"
        browser.close()
    print("ok: actual Home avatar, single browser page, no overlay, fog and voice states")

    # The shared follower must not take over several panels.
    old = run._config
    try:
        run._config = {"links":[{"name":"Video","url":"https://example.com"}]}
        panels = [{"name":"a","url":"launcher"},{"name":"b","url":"launcher"}]
        run.route_to_launcher(panels, base)
        assert not any("assistant" in p for p in panels)
        panels = [{"name":"a","url":"launcher","assistant_home":True},
                  {"name":"b","url":"launcher"}]
        run.route_to_launcher(panels, base)
        assert panels[0]["assistant"] == base.rstrip("/")
        assert "assistant" not in panels[1]
        panels = [{"name":"a","url":"launcher","assistant_home":False}]
        run.route_to_launcher(panels, base)
        assert "assistant" not in panels[0]
    finally:
        run._config = old
    print("ok: panel selection and opt-out")


if __name__ == "__main__":
    main()
