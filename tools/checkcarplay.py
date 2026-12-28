#!/usr/bin/env python3
"""Check the launcher's optional CarPlay pairing screen with a simulated HA frontend."""

import argparse
import os
import pathlib
import sys

from playwright.sync_api import expect, sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "portall"), str(ROOT / "components" / "portall")]
import ha_send  # noqa: E402
import run  # noqa: E402

ORIGIN = "http://homeassistant:8123"
DASHBOARD = ORIGIN + "/lovelace/0"
LINK = DASHBOARD + "#portall-carplay:portall_guit_10_p4"
OTHER = LINK.replace(ORIGIN, "http://untrusted.invalid")
PANEL = "portall-carplay-panel"

# Replace the hass snapshot as HA does. The sender has to bind and update
# from home-assistant itself. No direct writes into the pairing screen.
FRONTEND = """<!doctype html><home-assistant></home-assistant><script>
const ha = document.querySelector("home-assistant");
const ids = {
  state: "sensor.portall_guit_10_p4_carplay_etat_iap2",
  hci: "sensor.portall_guit_10_p4_portall_bluetooth_hci",
  pair: "button.portall_guit_10_p4_carplay_jumelage_par_saisie",
  search: "button.portall_guit_10_p4_carplay_rechercher_un_iphone",
  stop: "button.portall_guit_10_p4_carplay_arreter",
  code: "text.portall_guit_10_p4_carplay_code_de_l_iphone"
};
const calls = [];
ha.hass = {connected: true, states: {}, entities: {},
  callService: async (...args) => { calls.push(args); }};
for (const id of Object.values(ids)) {
  ha.hass.states[id] = {state: "unknown", attributes: {}};
  ha.hass.entities[id] = {device_id: "panel"};
}
ha.hass.states[ids.hci].state = "portall-hci:ready";
function show(stage, age = 0) {
  const state = {state: "portall-iap2:" + stage, last_changed: new Date(Date.now()-age).toISOString()};
  ha.hass = {...ha.hass, states: {...ha.hass.states, [ids.state]: state}};
}
show("idle");
</script>"""


def sender_links(**options):
    panel = dict(name="Guition", host="guition", url="launcher", **options)
    links = [{"name": "HA", "url": DASHBOARD, "token": "test"},
             {"name": "CarPlay", "url": LINK}]
    run.give_page_settings([panel], {"links": links})
    command = run.command_for(panel)
    return [command[i + 1] for i, arg in enumerate(command) if arg == "--carplay-link"]


def check(browser):
    links = sender_links()
    assert links == [LINK]
    assert not sender_links(kiosk_mode=True)
    assert not sender_links(home_assistant=False)
    assert not sender_links(launcher_links=[{"name": "HA", "url": DASHBOARD}])

    context = browser.new_context(viewport={"width": 1280, "height": 800}, has_touch=True)
    context.route("**/*", lambda route: route.fulfill(content_type="text/html", body=FRONTEND))
    ha_send.install_carplay(context, links + [OTHER], {ORIGIN})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(5000)
    panel = page.locator(PANEL)

    def key(name):
        return panel.locator(f'[data-k="{name}"]')

    for url in (OTHER, LINK + "_other", LINK.replace("/0#", "/1#"), DASHBOARD):
        page.goto(url)
        expect(panel).to_have_count(0)
    page.evaluate("""url => new Promise(resolve => {
        const frame = document.createElement('iframe');
        frame.onload = () => resolve(); frame.src = url; document.body.append(frame);
    })""", LINK)
    expect(page.frame_locator("iframe").locator(PANEL)).to_have_count(0)
    page.evaluate("hash => location.hash = hash", LINK.split("#")[1])
    expect(key("jumeler")).to_be_enabled()
    assert page.evaluate("calls.length") == 0
    key("jumeler").tap()
    assert page.evaluate("calls[0]") == ["button", "press", {"entity_id": page.evaluate("ids.pair")}]
    page.evaluate("show('enter_passkey')")
    expect(key("send")).to_be_visible()
    for digit in "01234":
        key(digit).tap()
    expect(key("send")).to_be_disabled()
    key("5").tap()
    assert page.evaluate("calls.length") == 1
    key("send").tap()
    expect(key("send")).to_be_disabled()
    expect(panel.locator(".filled")).to_have_count(0)
    assert page.evaluate("calls[1]") == [
        "text", "set_value", {"entity_id": page.evaluate("ids.code"), "value": "012345"}]
    page.evaluate("show('auth_required')")
    expect(panel.locator("h2")).to_contain_text("MFi")
    expect(key("send")).to_be_hidden()
    key("rechercher").tap()
    page.evaluate("show('confirm_pairing', 30000)")
    expect(panel.locator(".timer")).to_contain_text("Délai")
    expect(key("send")).to_be_hidden()
    key("arreter").tap()
    assert page.evaluate("calls.slice(2)") == [
        ["button", "press", {"entity_id": page.evaluate("ids.search")}],
        ["button", "press", {"entity_id": page.evaluate("ids.stop")}]]
    page.evaluate("show('enter_passkey')")
    key("7").tap()
    page.evaluate("ha.hass = {...ha.hass, connected: false}")
    expect(key("send")).to_be_hidden()
    expect(panel.locator(".filled")).to_have_count(0)
    page.evaluate("""ha.hass = {...ha.hass, connected: true};
                     show("idle"); delete ha.hass.states[ids.code]""")
    expect(panel.locator(".copy p")).to_contain_text("indisponibles")
    expect(key("jumeler")).to_be_hidden()
    key("close").tap()
    expect(panel).to_have_count(0)
    expect(page).to_have_url(DASHBOARD)
    assert page.evaluate("calls.length") == 4
    page.goto(LINK)
    expect(panel).to_be_visible()
    page.evaluate("location.hash = ''")
    expect(panel).to_have_count(0)
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", default=os.environ.get("CHROMIUM") or None)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=parser.parse_args().browser)
        try:
            check(browser)
        finally:
            browser.close()
    print("CarPlay pairing: panel scope, explicit service calls, expiry, MFi and cleanup passed")
