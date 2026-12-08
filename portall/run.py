#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Keep one ha_send.py running per panel, for as long as this container lives.

A panel is a long-lived thing: it should come up when the machine does, come
back when the network blinks, and never need a terminal. ha_send.py already
survives a panel going away, but not the machine it runs on going away -- which
is the whole point of moving it off a desktop and onto the box that is on
anyway.

Configuration comes from whichever of these exists, in order:

  /data/options.json      a Home Assistant add-on writes this
  $UDISP_CONFIG           a path to the same JSON, for docker or systemd
  the environment         HOST, URL, TOKEN and friends, for one panel

The add-on form takes a list, because one household has more than one panel and
an add-on cannot be installed twice. Each gets its own process, its own restart
count and its own prefix in the log, so a panel that is misbehaving is obvious
without turning the others off.
"""

import json
import diagnostics
import hashlib
import re
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse

try:
    import appearance_store
except ImportError:  # Direct-URL/systemd installations need no launcher files.
    appearance_store = None

_OPTIONS_LOCK = (appearance_store.OPTIONS_LOCK if appearance_store is not None
                 else threading.RLock())

# An accessory must never cost the picture, and this one already has: the file
# was not copied into the add-on's image, so an import at the top of the file
# took the whole supervisor down before any panel was served. The panels do not
# need the launcher to run, so a missing one is reported and stepped over.
try:
    import launcher
except ImportError:  # the image was built without it
    launcher = None

# Same rule, same reason: a panel that wants no remote must not be stopped by
# the absence of one.
try:
    import homekit
except ImportError:  # the image was built without it
    homekit = None

# And again: a face that cannot follow a voice assistant is still a face.
try:
    import voice
except ImportError:  # the image was built without it
    voice = None

# And again: a panel that cannot be told to open a link by voice still shows
# every link it has.
try:
    import voicelinks
except ImportError:  # the image was built without it
    voicelinks = None

# And again: a panel that cannot be signed in from a telephone still shows
# everything it could before.
try:
    import signin
except ImportError:  # the image was built without it
    signin = None

# And again: a camera that cannot be shown when somebody is at the door
# leaves every screen showing what it showed.
try:
    import alerts
except ImportError:  # the image was built without it
    alerts = None

try:
    import notices
except ImportError:  # the image was built without it
    notices = None

try:
    import morning
except ImportError:  # the image was built without it
    morning = None

try:
    import entities
except ImportError:  # the image was built without it
    entities = None

try:
    import carplay_probe
except ImportError:  # an optional diagnostic must not cost the launcher
    carplay_probe = None


def page_links(links):
    """The links that are pages, without the tiles that act (entities.py).

    A tile whose url is `light.salon` is not somewhere to go: nothing may
    open it as an address, and a spoken "ouvre" must not be bound to its
    name -- Home Assistant's own "allume le salon" already knows the light,
    and a sentence trigger here would take it away.
    """
    if entities is None:
        return list(links or [])
    return [link for link in (links or []) if not entities.is_tile(link)]


def follow_tiles(links, house_links=(), label=""):
    """What this launcher's tiles that act show, followed in Home Assistant.

    None when it has no such tile. Read the way the weather is: the
    Supervisor's own credential under Home Assistant, the dashboard link's
    address and token when run by hand.
    """
    if entities is None:
        return None
    wanted = [entities.entity_of(link.get("url")) for link in (links or [])
              if entities.is_tile(link)]
    if not wanted:
        return None
    route = Weather(*home_assistant_link(
        {"links": list(links) + list(house_links)}), None)
    states = entities.EntityStates(route.url, route.token, wanted, label)
    say(f"Tiles{label}: {len(set(wanted))} from Home Assistant: "
        + ", ".join(sorted(set(wanted))))
    return states.start()

# Its own folder under the add-on's persistent volume, so a pairing survives
# a restart and an update.
HOMEKIT_DIR = "/data/homekit"

# One literal, used only when there is no module to ask.
LAUNCHER_KEYWORD = getattr(launcher, "KEYWORD", "launcher")

SENDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ha_send.py")

# The senders currently running, so stopping this process stops them too. A
# sender holds a browser open; left behind it would keep a panel fed by a
# container that is supposed to be gone, and outlive a systemd unit that has
# been told to stop.
_running = []
_running_lock = threading.Lock()
# Several panels write to one log. Without this their lines interleave.
_print_lock = threading.Lock()
# Each panel's sender now, and whether it is HELD: stopped on purpose and not
# to be started again until released. A sign-in from a telephone holds the
# panel whose profile it opens, because Chromium locks a profile and two
# browsers cannot share one.
_current = {}
_held = {}
# Whatever wants to hear every line a panel's sender prints, by panel name.
# The alerts use it: only the sender knows whether somebody touched a screen
# the add-on lit for an alert, and it says so in its log. So do the morning
# greeting (the screen waking) and the page sent to a telephone.
_watchers = {}

# A line a sender starts with this is for the add-on alone: handed to the
# watchers and never printed. It is how a page's address reaches the add-on
# without going into a log that is read in Home Assistant and pasted into
# forums. The sender's ADDON_ONLY; tools/checknotices.py holds the two equal.
ADDON_ONLY = "\x1e"


def watch_lines(name, watcher):
    """Hand `watcher` every line this panel's sender prints, beside others."""
    _watchers.setdefault(str(name), []).append(watcher)


def hand_line(name, line):
    """Give one line of a panel's sender to everything watching it."""
    diagnostics.record(name, line)
    for watcher in list(_watchers.get(str(name)) or []):
        try:
            watcher(line)
        except Exception as err:  # noqa: BLE001 - never the log
            say(f"[{name}] {err}")

# Long enough not to hammer a Home Assistant that is still starting, short
# enough that a panel is back before anyone walks over to it.
RESTART_DELAY_S = 5
# A run shorter than this did not fail on its own: it failed at startup, and
# retrying at the same speed would spin. Back off instead.
SHORT_RUN_S = 20
MAX_RESTART_DELAY_S = 120


def say(text):
    # Stamped, because the whole of a timing question is WHEN two lines
    # happened relative to each other, and the supervisor's own view does not
    # stamp an add-on's output. To the tenth, which is the resolution anything
    # a finger does is argued at.
    now = time.time()
    stamp = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 10)}"
    with _print_lock:
        print(f"{stamp} {text}", flush=True)


# Settings a panel may leave out and inherit from the top of the file. The
# token is the reason this exists -- it is the same for every panel in a house
# and long enough that repeating it per panel is only a way to get one of them
# wrong -- and the rest follow because there is no sense in a rule that applies
# to one key.
SHARED_KEYS = (
    "token",
    "url",
    "port",
    "fps",
    "quality",
    "max_rate",
    "capture_quality",
    "urgent_fps",
    "urgent_window",
    "keyboard",
    "blank_after",
    "keep_profile",
    "browser",
    "browser_args",
    "locale",
    "user_agent",
    "rect_cost",
    "freeze_animations",
    "stats",
    "show_media",
    "show_touches",
    "homekit",
)


def given(value):
    """Whether a form field was actually filled in.

    An add-on's form has no empty state, so a field nobody meant to set
    arrives as "" -- and a field somebody cleared by hand can arrive as a
    single space, which is not the same thing to Python and is exactly the
    same thing to the person who typed it. Both mean "not set", and treating
    the second as a value is how a panel ended up being handed a token made
    of one space.
    """
    if value is None:
        return False
    if isinstance(value, str) and not value.strip():
        return False
    return True


def page_quality_from(config):
    """--page-quality arguments for every link that asked for one.

    The list belongs to the launcher and the setting belongs to the sender, so
    this is where the two meet. A link with no quality of its own is absent
    from the list and simply uses the panel's.
    """
    out = []
    for link in config.get("links") or []:
        url, quality = link.get("url"), link.get("quality")
        if given(url) and given(quality):
            out.append(f"{str(url).strip()}={int(quality)}")
    return out


def page_fps_from(config):
    """--page-fps arguments for every link that asked for one.

    The third setting to want to live on the link rather than the panel, and
    the one that matters most for video: what a board pays for on full motion
    is the NUMBER of whole panels a second, not their size, so a link showing a
    film wants a lower limit while the dashboard keeps its own.
    """
    out = []
    for link in config.get("links") or []:
        url, fps = link.get("url"), link.get("fps")
        if given(url) and given(fps):
            out.append(f"{str(url).strip()}={float(fps):g}")
    return out


def page_rate_from(config):
    """--page-rate arguments for every link that asked for one.

    The byte rate belongs on the link for the reason the frame limit does: a
    film is where it bites, and a dashboard never comes near it. Zero is a
    value here -- it turns the limit off for that link -- so it is kept.
    """
    out = []
    for link in config.get("links") or []:
        url, rate = link.get("url"), link.get("max_rate")
        if given(url) and given(rate):
            out.append(f"{str(url).strip()}={float(rate):g}")
    return out


def page_tokens_from(config):
    """--page-token arguments for every link that carries one.

    A token belongs to an ORIGIN, so it belongs to the link that names one --
    which is what a household said when they asked why Home Assistant's token
    sat at the top of a form beside a list of links. It is handed to every
    panel, the same way a quality or a user agent per link is: the links are
    the house's, and a panel that never opens the dashboard is unaffected.
    """
    out = []
    for link in config.get("links") or []:
        url, token = link.get("url"), link.get("token")
        if given(url) and given(token):
            out.append(f"{str(url).strip()}={str(token).strip()}")
    return out


def home_assistant_link(config):
    """The link that carries a token, which is the Home Assistant one.

    Nothing else in the list has any use for one, so this needs no separate
    setting saying which link is the dashboard: the token is the mark.
    """
    for link in config.get("links") or []:
        if given(link.get("url")) and given(link.get("token")):
            return str(link["url"]).strip(), str(link["token"]).strip()
    return None, None


def page_agent_from(config):
    """--page-agent arguments for every link that asked to be told something.

    The same meeting point as the quality above, and it exists for one case:
    YouTube's television interface is what a panel can be signed into with a
    code typed on a phone, and a panel is not a television anywhere else --
    least of all to Home Assistant. So it belongs to the LINK.
    """
    out = []
    for link in config.get("links") or []:
        url, agent = link.get("url"), link.get("user_agent")
        if given(url) and given(agent):
            out.append(f"{str(url).strip()}={str(agent).strip()}")
    return out


def page_keep_bar_from(config):
    """--page-keep-bar arguments for every link that keeps its bar over a video.

    Asked for as: a video on Jellyfin, Netflix, Orange TV or YouTube takes the
    whole screen after a few seconds, except on a link used for browsing --
    Google -- whose bar must stay. The question belongs to the link, so this
    is the same meeting point as the quality above. A switch nobody touched
    reads as off in the form, so off is the common case, the full screen.
    """
    out = []
    for link in config.get("links") or []:
        url, keep = link.get("url"), link.get("keep_bar")
        if given(url) and str(keep).strip().lower() in ("true", "yes", "1"):
            out.append(str(url).strip())
    return out


class Weather:
    """The house's own weather, read by the ADD-ON and never by the page.

    The page must not read it: an add-on's credential in a page's storage is
    on every site a panel visits, which is a leak this project has already had
    to close once. So the reading is fetched here, in the background, and
    served to the page from 127.0.0.1.

    An accessory must never cost the picture: every failure leaves the last
    reading in place, or none at all, and says so once rather than each time.
    """

    EVERY_S = 600

    # An add-on is handed its own credential by the Supervisor and can reach
    # Home Assistant's REST API through it, with nothing configured: the
    # Supervisor proxies /core/api/... to Core and checks the bearer token
    # against the add-on that was given it. Confirmed in the Supervisor's own
    # source rather than remembered -- ENV_TOKEN = "SUPERVISOR_TOKEN" in
    # docker/const.py, the route GET /core/api/{path} in api/__init__.py, and
    # api/proxy.py refusing it unless access_homeassistant_api, which is the
    # `homeassistant_api: true` this add-on's config.yaml now declares.
    #
    # This is what the weather should always have used. Reading it through the
    # house's LONG-LIVED token meant the reading depended on where somebody
    # had put that token -- and after 3.0.0 moved tokens onto the links, a
    # household that filled in the panel's token instead got no weather and a
    # message naming the wrong half. The Supervisor route has no such
    # question: there is nothing to fill in and nothing to get wrong.
    SUPERVISOR = "http://supervisor/core"

    def __init__(self, url, token, entity):
        self.entity = str(entity or "").strip()
        self.state = None
        self._said = False

        supervisor = os.environ.get("SUPERVISOR_TOKEN")
        if supervisor:
            self.url, self.token, self.own = self.SUPERVISOR, supervisor, True
            return

        # Not under the Supervisor: a hand run, or docker-compose. Then the
        # house's own address and token are all there is, and they come from
        # the link that names the dashboard.
        self.own = False

        # The ORIGIN, not the address as it stands. That `url:` is nearly
        # always a dashboard -- http://homeassistant:8123/lovelace/0 -- and
        # the first version of this appended /api/states/... straight to it,
        # asking for
        #   http://homeassistant:8123/lovelace/0/api/states/weather.home
        # which is a 404 every time. Reported as the weather simply not
        # appearing while the clock beside it worked.
        from urllib.parse import urlsplit

        split = urlsplit(str(url or ""))
        self.url = (f"{split.scheme}://{split.netloc}"
                    if split.scheme and split.netloc else "")
        self.token = str(token or "")

    def wanted(self):
        return bool(self.entity and self.url and self.token)

    def why_not(self):
        """Why an entity that was asked for cannot be read, or None.

        Silence is right when nobody asked for weather. It is wrong when
        somebody did and it never appears: that is the shape of fault this
        project keeps having to find twice.

        Under the Supervisor this can only ever be None, which is the point of
        the route above: there is no setting left to get wrong.
        """
        if not self.entity or self.wanted():
            return None
        return ("this is not running as a Home Assistant add-on, so it has no "
                "credential of its own, and no link carries both a Home "
                "Assistant address and a token: to read it with")

    def read(self):
        import urllib.error
        import urllib.request

        where = f"{self.url}/api/states/{self.entity}"
        request = urllib.request.Request(
            where, headers={"Authorization": f"Bearer {self.token}"})
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                data = json.loads(answer.read().decode())
        except Exception as err:  # noqa: BLE001 - any failure keeps the last
            if not self._said:
                self._said = True
                # The address as well as the error. Without it, "could not be
                # read" is the same line whether the entity is misspelt, the
                # token is wrong, or the address had a dashboard path glued to
                # it -- which is exactly the fault this once had.
                say(f"[weather] could not read {where} ({err}) -- "
                    f"the launcher will show no weather")
            return
        attributes = data.get("attributes") or {}
        temperature = attributes.get("temperature")
        unit = attributes.get("temperature_unit") or ""
        self.state = {
            "condition": data.get("state"),
            "text": (f"{round(float(temperature))}{unit}"
                     if temperature is not None else ""),
            # The number and its unit as well as the text, for the avatar,
            # which dresses for heat and for frost.
            "temperature": temperature,
            "unit": unit,
        }
        if self._said:
            self._said = False
            say(f"[weather] {self.entity} is readable again")

    def run(self):
        while True:
            self.read()
            time.sleep(self.EVERY_S)

    def start(self):
        """Read once now so the first page carries a value, then keep it fresh."""
        blocked = self.why_not()
        if blocked is not None:
            say(f"[weather] {self.entity} was asked for but {blocked}")
        if not self.wanted():
            return None
        self.read()
        threading.Thread(target=self.run, name="weather", daemon=True).start()
        return lambda: self.state


class PanelStatus:
    """Each screen's own Wi-Fi and Bluetooth, read from Home Assistant.

    Asked for as the Wi-Fi and Bluetooth icons on the launcher "quand ils
    sont connectes". The screen already tells Home Assistant both through
    ESPHome: while it is on the network its entities have states, and when
    it drops off every one of them is "unavailable"; portall_bt's text
    sensors read "<device> (<address>) connected" while something is.

    WHICH device is a screen is found by its ADDRESS, with nothing to set.
    4.37.0 asked for it by name (esphome_device) and nothing appeared on a
    panel: an optional field inside a panel's advanced group is not drawn in
    the form until somebody has set it, so nobody could. Home Assistant's
    ESPHome integration keeps, for every device, the host it connects to and
    the device's name (its config entry's data, read through the
    integration's own diagnostics, which is the one door that hands the data
    out); the panel's host is the same board. Matched there, the entities are
    those of that config entry, asked of the template API -- so a device
    whose friendly name differs from its node name, or whose entities were
    renamed, is still found. esphome_device still wins when given, and a
    name that matches nothing falls back to the entity-id prefix 4.37.0 used.

    Read through the Supervisor's own credential, like the weather, every
    EVERY_S seconds; an accessory, so a failure costs the icons and says so
    once.
    """

    EVERY_S = 10
    # A screen not matched yet is looked for again this often: at the
    # add-on's start Home Assistant may still be loading its integrations.
    # One matched is looked at again rarely, for entities added since.
    RETRY_S = 60
    REFRESH_S = 600

    def __init__(self, panels, url, token):
        self.wanted = {}
        for index, panel in enumerate(panels, start=1):
            device = str(panel.get("esphome_device") or "").strip()
            on_launcher = str(panel.get("url") or "").strip() \
                == LAUNCHER_KEYWORD
            if device or on_launcher:
                name = str(panel.get("name") or panel.get("host")
                           or f"panel {index}")
                self.wanted[name] = {
                    "device": device,
                    "host": str(panel.get("host") or "").strip()}
        # Kept for the old name and for checks: the panels asked about.
        self.devices = dict.fromkeys(self.wanted)
        self.url, self.token = url, token
        self.state = {}
        self.carplay_samples = {}
        self.carplay_lock = threading.Lock()
        self.entities = {}      # name -> set of entity ids, or a prefix str
        self._looked = {}       # name -> when it was last looked for
        self._said = set()

    @staticmethod
    def slug(device):
        """The entity-id prefix Home Assistant makes of a device's name.

        Its own slugify: accents dropped, everything else not a letter or a
        digit an underscore -- so "Écran salon" is ecran_salon and
        ha-guit-10-p4 is ha_guit_10_p4.
        """
        import unicodedata
        plain = "".join(c for c in unicodedata.normalize("NFKD", device)
                        if not unicodedata.combining(c))
        return re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_")

    @staticmethod
    def judge(states, which):
        """{"wifi": {"on", "bars"}, "bluetooth": bool}, or None if unknown.

        `which` is the device's entity ids, or an entity-id prefix.
        """
        if isinstance(which, str):
            mine = [e for e in states
                    if str(e.get("entity_id", "")).partition(".")[2]
                    .startswith(which + "_")]
        else:
            mine = [e for e in states if e.get("entity_id") in which]
        if not mine:
            return None
        on = any(e.get("state") not in ("unavailable", None) for e in mine)
        bars = None
        for entity in mine:
            attributes = entity.get("attributes") or {}
            if attributes.get("unit_of_measurement") == "dBm" \
                    or attributes.get("device_class") == "signal_strength":
                try:
                    rssi = float(entity.get("state"))
                except (TypeError, ValueError):
                    continue
                bars = 4 if rssi >= -55 else 3 if rssi >= -65 else \
                    2 if rssi >= -75 else 1
        bluetooth = on and any(
            re.search(r"(?<!dis)connected\b", str(e.get("state") or ""))
            for e in mine if str(e.get("entity_id", "")).startswith("sensor."))
        return {"wifi": {"on": on, "bars": bars}, "bluetooth": bluetooth}

    @staticmethod
    def _host(text):
        return str(text or "").strip().lower().rstrip(".")

    @classmethod
    def match(cls, want, known):
        """The ESPHome device (one of `known`) that is this screen, or None.

        By the name given first, then by the address: the same host, the
        same name with or without .local, or a name that resolves to the
        panel's address (or the other way round).
        """
        names = lambda k: {cls.slug(k.get("name") or ""),
                           cls.slug(k.get("title") or "")} - {""}
        device = cls.slug(want.get("device") or "")
        if device:
            for k in known:
                if device in names(k):
                    return k
        host = cls._host(want.get("host"))
        if not host:
            return None
        bare = host[:-len(".local")] if host.endswith(".local") else host
        for k in known:
            theirs = cls._host(k.get("host"))
            if theirs and theirs in (host, bare, bare + ".local"):
                return k
            if cls.slug(bare) in names(k):
                return k
        import socket

        def address(text):
            try:
                return socket.gethostbyname(text)
            except (OSError, UnicodeError):
                return None
        mine = address(host)
        for k in known:
            theirs = cls._host(k.get("host"))
            if mine and theirs and address(theirs) == mine:
                return k
        return None

    def _ask(self, path, body=None):
        import urllib.request
        request = urllib.request.Request(
            f"{self.url}{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=15) as answer:
            return answer.read().decode()

    def devices_known(self):
        """Home Assistant's ESPHome devices: entry id, title, host, name."""
        known = []
        entries = json.loads(
            self._ask("/api/config/config_entries/entry?domain=esphome"))
        for entry in entries:
            ident = entry.get("entry_id")
            if not ident:
                continue
            data = {}
            try:
                diag = json.loads(
                    self._ask(f"/api/diagnostics/config_entry/{ident}"))
                data = (((diag.get("data") or {}).get("config") or {})
                        .get("data") or {})
            except Exception:  # noqa: BLE001 - a device not loaded yet
                pass
            known.append({"id": ident, "title": entry.get("title") or "",
                          "host": data.get("host") or "",
                          "name": data.get("device_name") or ""})
        return known

    def entities_of(self, entry_id):
        text = self._ask("/api/template", {"template": (
            "{% for s in states %}{% if config_entry_id(s.entity_id) == '"
            + entry_id + "' %}{{ s.entity_id }}\n{% endif %}{% endfor %}")})
        return {line.strip() for line in text.splitlines() if line.strip()}

    def find(self, now):
        """Look for the screens not matched yet, and refresh the others."""
        due = [n for n in self.wanted
               if now - self._looked.get(n, -1e9)
               >= (self.REFRESH_S if isinstance(self.entities.get(n), set)
                   else self.RETRY_S)]
        if not due:
            return
        try:
            known = self.devices_known()
        except Exception as err:  # noqa: BLE001 - keeps what it had
            known = []
            if "devices" not in self._said:
                self._said.add("devices")
                say(f"[status] could not list Home Assistant's ESPHome "
                    f"devices ({err}) -- the screens are matched by "
                    f"esphome_device alone")
        for name in due:
            self._looked[name] = now
            want = self.wanted[name]
            found = self.match(want, known)
            if found is not None:
                try:
                    ids = self.entities_of(found["id"])
                except Exception:  # noqa: BLE001
                    ids = set()
                if ids:
                    if f"found {name}" not in self._said:
                        self._said.add(f"found {name}")
                        say(f"[{name}] Wi-Fi and Bluetooth icons: from the "
                            f"ESPHome device \"{found['title'] or found['name']}"
                            f"\" ({len(ids)} entities)")
                    self.entities[name] = ids
                    continue
            # Not found that way: the name given, as an entity-id prefix,
            # which is what 4.37.0 did and still works for most devices.
            fallback = want["device"] or (
                want["host"][:-len(".local")]
                if want["host"].lower().endswith(".local") else "")
            if fallback:
                self.entities[name] = self.slug(fallback)
            elif f"lost {name}" not in self._said and known:
                self._said.add(f"lost {name}")
                say(f"[{name}] Wi-Fi and Bluetooth icons: no ESPHome device "
                    f"in Home Assistant has the address {want['host'] or '?'}"
                    f" -- add esphome_device: <its name> under this panel's "
                    f"advanced (Edit in YAML)")

    def read(self):
        self.find(time.monotonic())
        try:
            states = json.loads(self._ask("/api/states"))
        except Exception as err:  # noqa: BLE001 - keeps the last reading
            if "read" not in self._said:
                self._said.add("read")
                say(f"[status] could not read Home Assistant's states "
                    f"({err}) -- the launcher shows no Wi-Fi or Bluetooth")
            self.carplay_samples.clear()
            return
        self._said.discard("read")
        for name in self.wanted:
            which = self.entities.get(name)
            found = None if which is None else self.judge(states, which)
            if which is not None and found is None \
                    and f"none {name}" not in self._said:
                self._said.add(f"none {name}")
                say(f"[{name}] esphome_device: no entity in Home Assistant "
                    f"begins with \"{which}_\" -- check the device's name "
                    f"in its YAML (esphome: name:)"
                    if isinstance(which, str) else
                    f"[{name}] its ESPHome device has no entity with a state")
            self.state[name] = found
            if carplay_probe is not None:
                self.carplay_samples[name] = (time.monotonic(), carplay_probe.panel_hardware(states, which))

    def carplay_control(self, name, payload=None):
        if carplay_probe is None:
            raise ValueError("CarPlay controls unavailable")
        with self.carplay_lock:
            which = self.entities.get(name)
            if not isinstance(which, set):
                raise ValueError("ESPHome panel not verified")
            states = json.loads(self._ask("/api/states"))
            snapshot, actions = carplay_probe.pairing_controls(states, which, time.time())
            if payload is not None:
                path, body = carplay_probe.pairing_action(snapshot, actions, payload)
                self._ask(path, body)
                return {"submitted": True}
            return snapshot

    def get(self, name):
        found = self.state.get(name)
        if found is None:
            return None
        if carplay_probe is None:
            return found
        return {**found, "carplay_hardware": carplay_probe.fresh_panel(self.carplay_samples.get(name), time.monotonic())}

    def run(self):
        while True:
            self.read()
            time.sleep(self.EVERY_S)

    def start(self):
        # The first reading in the thread too: matching a screen asks Home
        # Assistant a few questions, and the panels are not kept waiting for
        # their icons. The page asks again every ten seconds anyway.
        if not self.wanted or not (self.url and self.token):
            return None
        threading.Thread(target=self.run, name="status", daemon=True).start()
        say("Status: Wi-Fi and Bluetooth of " + ", ".join(self.wanted)
            + " shown on the launcher")
        return self.get


def truthy(value):
    """What a switch in the add-on's form means.

    A bool from the Supervisor, or the word somebody wrote by hand in YAML --
    both reach here, and "false" as a string is not true however Python feels
    about it.
    """
    return str(value).strip().lower() not in ("false", "no", "0", "off", "")


# What a launchers: entry may set, each the house launcher's own flat name
# without its prefix -- theme is launcher_theme, clock_size is
# launcher_clock_size -- so an entry is the house launcher with that panel's
# own values laid over it, and there is no second table to keep in step.
# Where the screen saver puts the time, the date, the weather and the face,
# and how big and what colour each is: launcher_slideshow_<key>, and
# slideshow_<key> on a launchers: entry. launcher.saver_look() sorts the words.
SAVER_LOOK_KEYS = (
    "clock_position", "clock_size", "clock_color",
    "date_position", "date_size", "date_color",
    "weather_position", "weather_size", "weather_color",
    "avatar_position", "avatar_size", "shade",
)
LAUNCHER_OWN = (
    "layout", "theme", "columns", "align", "tiles", "focus_color", "tile_background",
    "tile_size", "tile_text_color", "avatar",
    "avatar_voice", "clock", "clock_size", "clock_color", "date_size", "date_color",
    "weather", "weather_visible", "weather_size", "weather_color",
    "background", "background_motion", "background_blur", "background_dim", "background_clear",
    "slideshow", "slideshow_urls", "slideshow_seconds", "slideshow_fade",
    "slideshow_rescan", "slideshow_after", "slideshow_clock",
    "slideshow_date", "slideshow_weather", "slideshow_avatar",
    "morning", "morning_calendar",
) + tuple("slideshow_" + key for key in SAVER_LOOK_KEYS)


def own_launchers(config, panels):
    """Each panel's own launchers: entry, keyed by the panel's name.

    A launcher belongs to ONE panel, independent of every other: its links,
    its columns, its clock, its wallpaper, all of it. Asked for as "panels
    salon has its own links, buttons, columns, every option, and panel 2 its
    own, independent, not the first panel's" -- after a shared list with a
    per-panel choice of names was reported as still not being that.

    It is a list of its own rather than a group inside a panel's entry for a
    reason in the Supervisor, not in taste: a list or a group nested inside a
    panel is REQUIRED there (supervisor/apps/options.py,
    _check_missing_options, only treats a plain "...?" as optional), so every
    configuration already saved would stop the add-on on this update. A new
    top-level list takes its default -- empty -- from this add-on's own
    options instead.

    An entry naming no panel, or a second entry for the same one, is said out
    loud: from the glass either is a launcher that never appears.
    """
    names = {str(p.get("name", "")).strip().lower(): str(p.get("name", ""))
             for p in panels}
    out = {}
    for entry in config.get("launchers") or []:
        if not isinstance(entry, dict):
            continue
        who = str(entry.get("panel", "")).strip().lower()
        if who not in names:
            say(f"Launcher: launchers: has an entry for panel "
                f"\"{entry.get('panel', '')}\", which is no panel here -- the "
                f"panels are {', '.join(sorted(names.values())) or 'none'}. "
                f"The name has to be the panel's own name:.")
            continue
        if who in out:
            say(f"[{names[who]}] launchers: has two entries for this panel; "
                f"the first is the one shown.")
            continue
        out[who] = entry
    return out


def launcher_config(config, entry):
    """The house's settings with one panel's own launcher laid over them.

    Only what the entry sets replaces the house's, so an entry that says
    nothing but its links still has the house's clock and wallpaper. An empty
    list counts as not set, which is what a form leaves behind.
    """
    merged = dict(config)
    for key in LAUNCHER_OWN:
        value = entry.get(key)
        if value is None or value == [] or not given(value):
            continue
        merged["launcher_" + key] = value
    if truthy(entry.get("background_clear", False)):
        merged["launcher_background"] = ""
        merged["launcher_background_clear"] = True
    elif given(entry.get("background")):
        # A panel's own picture supersedes a clear choice inherited from home.
        if "launcher_background_clear" in merged:
            merged["launcher_background_clear"] = False
    merged["links"] = entry.get("links") or []
    return merged


# Where each launcher's avatar was last put. /data survives updates and
# restarts, which is the point: a face moved out of the way stays out of it.
AVATAR_DIR = "/data/avatar"
# Which downloaded picture each launcher was given as its wallpaper.
WALLPAPER_DIR = "/data/wallpaper"


def avatar_file(label):
    """The file keeping one launcher's avatar spot: the house's, or a panel's.

    Named after the panel that has the launcher, not after its port -- a
    panel's own launcher is on a port the system picks, new at every start.
    """
    who = str(label).strip().strip("[]").strip() or "house"
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in who)
    return os.path.join(AVATAR_DIR, (safe or "house") + ".json")


def appearance_file(label):
    """A distinct namespace for the shared home and every panel's home."""
    identity = str(label).strip()
    name = ("panel-" + hashlib.sha256(identity.encode()).hexdigest()
            if identity else "shared")
    return os.path.join(AVATAR_DIR, "appearance", name + ".json")


def follow_voice(config, links, label=""):
    """The voice assistant this launcher's face follows, or None.

    Only for a launcher that shows the face, and read the way the weather is:
    through the Supervisor's own credential when there is one, the dashboard
    link's address and token when this is run by hand. Empty follows the only
    voice assistant Home Assistant has; "off" follows none.
    """
    if voice is None or not truthy(config.get("launcher_avatar", False)):
        return None
    asked = str(config.get("launcher_avatar_voice") or "").strip()
    if asked.lower() in ("off", "none", "false", "no"):
        return None
    route = Weather(*home_assistant_link({"links": list(links)}), None)
    return voice.Voice(route.url, route.token, asked, label).start()


def saver_minutes(config):
    """Minutes without a touch before the slideshow comes up as a screen saver.

    Nought when there is no slideshow, or when somebody asked for the old
    behaviour -- the pictures changing behind the links. A slideshow with no
    delay given is a screen saver after two minutes: that is what the option
    was asked for in the first place ("doit fonctionner comme un ecran de
    veille"), so an install that turned the slideshow on gets it.
    """
    if not truthy(config.get("launcher_slideshow", False)):
        return 0.0
    try:
        return max(0.0, float(config.get("launcher_slideshow_after", 2)))
    except (TypeError, ValueError):
        return 2.0


# The ways home a screen can be given (ha_send.HOME_GESTURES, which this
# add-on cannot import): its Advanced home_gesture, or the launcher's Reglages.
HOME_GESTURES = ("corner", "left_edge", "right_edge", "top_edge",
                 "bottom_edge", "both")
# The screens by name (or host), and the way in to each one's sender, so a
# way home chosen in a launcher's Reglages reaches the sender at once and is
# what it is started with next time. Filled in by main().
_SCREENS = {}
_SCREEN_REMOTES = {}


def screen_key(panel):
    """A screen's name, or its host when it has none."""
    return str(panel.get("name") or panel.get("host") or "").strip()


def gesture_changed(screens, gesture):
    """A launcher's Reglages chose a new way home for these screens."""
    if gesture not in HOME_GESTURES:
        return
    for key in screens:
        panel = _SCREENS.get(key.lower())
        if panel is None or panel.get("home_gesture") == gesture:
            continue
        panel["home_gesture"] = gesture
        remote = _SCREEN_REMOTES.get(key.lower())
        sent = remote is not None and remote.send("gesture", gesture)
        say(f"[{key}] way home: {gesture}"
            + ("" if sent else " (from its next start)"))


def start_launcher(config, port=None, house_links=(), label="", panel_name=None,
                   shared_config=None, screens=()):
    """Serve one page of links, if there are any, and say where it is.

    Returns the address, or None when there are no links -- in which case a
    panel asking for the launcher is told plainly rather than being pointed at
    an empty page it cannot get out of. `house_links` are consulted for the
    weather's address when this launcher's own links carry none.
    """
    links = list(config.get("links") or [])
    bridge = None
    airplay_receiver = None
    carplay = None
    if launcher is not None:
        carplay = launcher.receiver_settings.carplay_options(config.get("carplay"))
        if not (carplay and len(screens)==1 and str(screens[0]).strip().casefold()==carplay["panel"].casefold()):
            carplay = None
        if carplay:
            carplay = {**carplay, "panel": str(screens[0])}
            links = [link for link in links if not isinstance(link, dict) or link.get("url") != launcher.receiver_settings.CARPLAY_PATH]
            links.append({"name":"CarPlay","url":launcher.receiver_settings.CARPLAY_PATH,"icon":"portall-carplay"})
        bridge = launcher.display_bridge.for_screens(config.get("secondary_display"), screens)
        sd = config.get("secondary_display")
        if isinstance(sd, dict) and sd.get("enabled") is True:
            target = str(sd.get("panel") or "").strip().casefold()
            if target in [str(s).strip().casefold() for s in screens] and bridge is None:
                say("Secondary display: requires a launcher used only by the selected panel")
        if bridge is not None:
            locale = _SCREENS.get(str(screens[0]).lower(), {}).get("locale") or config.get("locale")
            french = str(locale or "").lower().startswith("fr")
            links.append({"name": "Écran secondaire" if french else "Secondary display",
                          "url": launcher.display_bridge.PATH, "icon": "portall-display"})
        ap = launcher.airplay_lab.options(config.get("airplay_lab"))
        if ap and len(screens)==1 and str(screens[0]).casefold()==ap["panel"].casefold():
            try:
                from native_airplay import Receiver
                from portall_audio import unique_sink
                target_panel=_SCREENS.get(str(screens[0]).lower(),{})
                host=str(target_panel.get("host") or "")
                sink=unique_sink(host,[str(v.get("host") or "") for v in _SCREENS.values()])
                airplay_receiver=Receiver(ap,host,sink)
                target_panel["_native_airplay"]=True
            except (OSError,ValueError,ImportError) as err:
                say(f"Native AirPlay unavailable: {err}")
    if not links and airplay_receiver is None:
        return None
    if launcher is None:
        say("Launcher: this build does not carry launcher.py, so the page of "
            "links cannot be served. Panels with a url of their own are "
            "unaffected.")
        return None
    appearance_commit = None
    if appearance_store is not None:
        try:
            appearance_commit = appearance_store.make_commit(
                config, shared_config=config if shared_config is None else shared_config,
                panel_name=panel_name, api=SUPERVISOR_API, screens=screens)
        except (ValueError, TypeError, OverflowError):
            say(f"Launcher{label}: invalid appearance configuration; links remain "
                "available, but managed saves are disabled until it is corrected "
                "and Portall is restarted.")
            if os.environ.get("SUPERVISOR_TOKEN"):
                def appearance_commit(*_args, **_kwargs):
                    raise OSError("Managed appearance saves are disabled; correct "
                                  "the add-on configuration and restart Portall")
    elif os.environ.get("SUPERVISOR_TOKEN"):
        def appearance_commit(*_args, **_kwargs):
            raise OSError("This installation is missing appearance_store.py")
    if appearance_commit is not None and screens:
        stored = appearance_commit

        def appearance_commit(changes, *, reset=False):
            # Saved first, then told: a sender is given a way home only once
            # the Supervisor has kept it.
            result = stored(changes, reset=reset)
            if reset or "home_gesture" in (changes or {}):
                gesture_changed(screens, ((result or {}).get("values") or {})
                                .get("home_gesture"))
            return result
    gestures = [str(_SCREENS.get(key.lower(), {}).get("home_gesture") or "")
                .strip().lower() for key in screens]
    camera_link, camera_token = home_assistant_link({"links": list(links) + list(house_links)})
    camera_access = Weather(camera_link, camera_token, None)
    from urllib.parse import urlsplit
    camera_split = urlsplit(str(camera_link or ""))
    camera_origin = (f"{camera_split.scheme}://{camera_split.netloc}"
                     if camera_split.scheme in ("http", "https") and camera_split.netloc
                     else "http://homeassistant:8123" if camera_access.own else None)
    where = launcher.start(
        links,
        secondary_display=bridge,
        airplay_receiver=airplay_receiver,
        carplay=carplay,
        carplay_control=getattr(getattr(STATUS, "__self__", None), "carplay_control", None),
        security_cameras=config.get("security_cameras") or [],
        camera_route=(camera_access.url, camera_access.token),
        camera_origin=camera_origin,
        layout=str(config.get("launcher_layout") or "classic"),
        theme=str(config.get("launcher_theme") or "dark"),
        background=str(config.get("launcher_background") or ""),
        blur=str(config.get("launcher_background_blur") or "off"),
        dim=config.get("launcher_background_dim", 40),
        columns=config.get("launcher_columns", 0),
        clock=truthy(config.get("launcher_clock", True)),
        clock_size=str(config.get("launcher_clock_size")
                       or launcher.DEFAULT_SIZE),
        clock_color=str(config.get("launcher_clock_color")
                        or launcher.FOLLOW_THEME),
        date_size=str(config.get("launcher_date_size")
                      or launcher.DEFAULT_SIZE),
        date_color=str(config.get("launcher_date_color")
                       or launcher.FOLLOW_THEME),
        weather_size=str(config.get("launcher_weather_size")
                         or launcher.DEFAULT_SIZE),
        weather_color=str(config.get("launcher_weather_color")
                          or launcher.FOLLOW_THEME),
        align=str(config.get("launcher_align") or "left"),
        tiles=str(config.get("launcher_tiles") or "cards"),
        focus_color=str(config.get("launcher_focus_color")
                        or launcher.FOLLOW_THEME),
        tile_background=str(config.get("launcher_tile_background")
                            or "solid"),
        tile_size=str(config.get("launcher_tile_size")
                      or launcher.DEFAULT_SIZE),
        tile_text_color=str(config.get("launcher_tile_text_color")
                            or launcher.FOLLOW_THEME),
        avatar=truthy(config.get("launcher_avatar", False)),
        avatar_file=avatar_file(label),
        appearance_file=appearance_file(label),
        appearance_commit=appearance_commit,
        home_gesture=next((g for g in gestures if g in HOME_GESTURES), "corner"),
        weather_visible=truthy(config.get("launcher_weather_visible", True)),
        background_clear=truthy(config.get("launcher_background_clear", False)),
        background_override=(config.get("launcher_background_clear") is not None),
        # Every screen's downloads, opened on the glass from a link whose url
        # is "files", and the picture chosen there as this launcher's
        # wallpaper -- kept beside the avatar's spot, for the same reason.
        files_root=DOWNLOADS,
        status=STATUS,
        speedtest_panels=tuple((key, _SCREENS[key.lower()]) for key in screens
                               if key.lower() in _SCREENS),
        choice_file=avatar_file(label).replace(AVATAR_DIR, WALLPAPER_DIR),
        voice=follow_voice(config, list(links) + list(house_links), label),
        entity_states=follow_tiles(links, house_links, label),
        voice_factory=lambda: follow_voice(
            {**config, "launcher_avatar": True}, list(links) + list(house_links), label),
        motion=truthy(config.get("launcher_background_motion", False)),
        slideshow=truthy(config.get("launcher_slideshow", False)),
        every=config.get("launcher_slideshow_seconds", 30),
        fade=config.get("launcher_slideshow_fade", 1),
        rescan=config.get("launcher_slideshow_rescan", 60),
        urls=config.get("launcher_slideshow_urls") or [],
        saver_after=saver_minutes(config),
        saver_clock=truthy(config.get("launcher_slideshow_clock", True)),
        saver_date=truthy(config.get("launcher_slideshow_date", True)),
        saver_weather=truthy(config.get("launcher_slideshow_weather", True)),
        saver_avatar=truthy(config.get("launcher_slideshow_avatar", True)),
        saver_layout={key: config.get("launcher_slideshow_" + key)
                      for key in SAVER_LOOK_KEYS
                      if given(config.get("launcher_slideshow_" + key))},
        port=launcher.PORT if port is None else port,
        weather=Weather(
            # The dashboard's own link is what has the address and the
            # token now, and it is the only thing here that ever had a use
            # for either.
            *home_assistant_link({"links": list(links) + list(house_links)}),
            config.get("launcher_weather"),
        ).start(),
    )
    if where is not None:
        say(f"Launcher{label}: {len(links)} link(s) at {where}")
        if bridge is not None:
            say(f"Secondary display (experimental JPEG bridge only): {where.rstrip('/')}{launcher.display_bridge.FRAME}")
            try:
                key_path = launcher.display_bridge.receiver_key_file(bridge)
                say(f"Secondary display: private local receiver key file: {key_path}")
            except OSError:
                say("Secondary display: could not create the local test key file; the bridge remains private")
            if launcher.display_bridge.normalized_options(sd)["portall_display"]:
                from portall_display import start as start_portall_display, panel_dimensions
                target_panel = _SCREENS.get(str(screens[0]).lower(), {})
                opts = launcher.display_bridge.normalized_options(sd)
                audio_sink = None
                if opts["display_audio"]:
                    from portall_audio import unique_sink
                    audio_sink = unique_sink(str(target_panel.get("host") or ""),
                                             [str(p.get("host") or "") for p in _SCREENS.values()])
                    if audio_sink is None:
                        say("Portall Audio: ambiguous panel sink; disabled")
                start_portall_display(bridge, str(target_panel.get("host") or ""), say,
                                      panel_name=str(screens[0]), profile=(opts["display_fps"],
                                      opts["display_width"], opts["display_quality"]),
                                      dimensions=panel_dimensions(target_panel),
                                      audio_sink=audio_sink, files_root=DOWNLOADS)
    return where


def secondary_target(config, panels):
    """Select exactly one active, ordinary Portall screen; never guess."""
    if launcher is None:
        return None
    sd = launcher.display_bridge.normalized_options(config.get("secondary_display"))
    if not sd["enabled"]:
        return None
    matches = [p for p in panels if screen_key(p).casefold() == sd["panel"].casefold()
               and sd["panel"]]
    if len(matches) != 1:
        say("Secondary display: select the exact name of one screen in My screens; "
            "available names: " + ", ".join(screen_key(p) for p in panels))
        return None
    panel = matches[0]
    if (not in_use(panel) or kiosk_enabled(panel)
            or str(panel.get("url") or "").strip().lower() != LAUNCHER_KEYWORD):
        say(f"[{screen_key(panel)}] Secondary display: the screen must be enabled "
            "and open the normal Portall home (url: launcher), not kiosk or a direct URL.")
        return None
    return screen_key(panel)


def seed_secondary_appearance(label):
    """On the first automatic split, inherit the existing shared visual state.

    Separate paths thereafter avoid two independent HTTP servers writing the
    same Prism composition or avatar file. Never overwrite an existing choice.
    The actual shared settings remain managed by the Supervisor's shared form.
    """
    shared, private = appearance_file(""), appearance_file(label)
    shared_avatar, private_avatar = avatar_file(""), avatar_file(label)
    pairs = [(shared + suffix, private + suffix)
             for suffix in ("", ".avatar", ".prism-avatar", ".prism.json")]
    pairs += [(shared_avatar, private_avatar),
              (shared_avatar.replace(AVATAR_DIR, WALLPAPER_DIR),
               private_avatar.replace(AVATAR_DIR, WALLPAPER_DIR))]
    for source, dest in pairs:
        created = False
        try:
            with open(source, "rb") as src:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "xb") as dst:
                    created = True
                    shutil.copyfileobj(src, dst)
        except FileNotFoundError:
            pass
        except FileExistsError:
            pass
        except OSError:
            if created:
                try:
                    os.unlink(dest)
                except OSError:
                    pass
            say("Secondary display: could not inherit one saved appearance file")


def start_launchers(config, panels):
    """The house's launcher, and one of its own for each panel that has one.

    Returns the house's address (None when nothing needs it, or it has no
    links) and, per panel name, its own address and its launchers: entry.
    Only panels whose url is "launcher" are served; an entry for a panel that
    shows a page of its own is said, not silently ignored.
    """
    target = secondary_target(config, panels)
    if target is None:
        config = {**config, "secondary_display": {"enabled": False}}
    ap = launcher.airplay_lab.options(config.get("airplay_lab")) if launcher else None
    ap_target = None
    if ap:
        matches = [p for p in panels if screen_key(p).casefold()==ap["panel"].casefold()
                   and in_use(p) and not kiosk_enabled(p)
                   and str(p.get("url") or "").strip().lower()==LAUNCHER_KEYWORD]
        if len(matches)==1:
            ap_target=screen_key(matches[0])
    if ap_target is None:
        raw=config.get("airplay_lab")
        if isinstance(raw,dict) and raw.get("enabled") is True:
            say("AirPlay lab: select one enabled launcher screen and a valid Bonjour name; IP overrides are optional")
        config={**config,"airplay_lab":{"enabled":False}}
    cp = launcher.receiver_settings.carplay_options(config.get("carplay")) if launcher else None
    cp_target = None
    if cp:
        matches = [p for p in panels if screen_key(p).casefold()==cp["panel"].casefold()
                   and in_use(p) and not kiosk_enabled(p)
                   and str(p.get("url") or "").strip().lower()==LAUNCHER_KEYWORD]
        if len(matches)==1:
            cp_target=screen_key(matches[0])
    if cp_target is None:
        raw=config.get("carplay")
        if isinstance(raw,dict) and raw.get("enabled") is True:
            say("CarPlay lab: select one enabled launcher screen")
        config={**config,"carplay":{"enabled":False}}
    entries = own_launchers(config, panels)
    house = config.get("links") or []
    own = {}
    wants_house = False
    # The screens the house's launcher ends up on, for its way home.
    on_house = []
    for panel in panels:
        name = str(panel.get("name", "")).strip()
        entry = entries.get(name.lower())
        on_launcher = (str(panel.get("url", "")).strip().lower()
                       == LAUNCHER_KEYWORD)
        if entry is None:
            wants_house = wants_house or on_launcher
            if on_launcher:
                on_house.append(screen_key(panel))
            continue
        if not on_launcher:
            say(f"[{name}] has an entry under launchers:, but its url is not "
                f"\"{LAUNCHER_KEYWORD}\", so it is not shown. Put "
                f"\"{LAUNCHER_KEYWORD}\" in this panel's url to use it.")
            continue
        if not (entry.get("links") or []):
            say(f"[{name}] its entry under launchers: has no links, so its "
                f"launcher would be empty; it shows the house's instead.")
            wants_house = True
            on_house.append(screen_key(panel))
            continue
        where = start_launcher(
            launcher_config(config, entry),
            port=launcher.ANY_PORT if launcher else None,
            house_links=house, label=f" [{name}]", panel_name=name,
            shared_config=config, screens=(screen_key(panel),))
        if where is None:
            wants_house = True
            on_house.append(screen_key(panel))
        else:
            own[name.lower()] = (where, entry)
    # A shared home is ordinary Portall configuration. Give the selected
    # screen an isolated copy at runtime, without requiring the user to
    # duplicate links or add a launchers: entry. Other panels never see the
    # receiver route. Existing individually configured homes are untouched.
    for receiver_target in dict.fromkeys((target,ap_target,cp_target)):
        if receiver_target is None or len(on_house)<=1 or receiver_target not in on_house:
            continue
        selected = next(p for p in panels if screen_key(p) == receiver_target)
        name = str(selected.get("name") or "").strip()
        label = (f" [Secondary display: {name}]" if receiver_target==target
                 else f" [AirPlay: {name}]" if receiver_target==ap_target
                 else f" [CarPlay: {name}]")
        seed_secondary_appearance(label)
        address = start_launcher(config, port=launcher.ANY_PORT,
                                 label=label, screens=(receiver_target,))
        if address is not None:
            own[name.lower()] = (address, {"links": list(house),
                                           "_secondary_auto": True})
            on_house.remove(receiver_target)
            say(f"[{name}] Receiver: isolated automatically; shared links retained")
    shared = (start_launcher(config, screens=tuple(on_house))
              if wants_house and on_house else None)
    return shared, own


def start_pulseaudio():
    """One sound server for the whole add-on, before any panel starts.

    Each sender then makes its own null sink inside it, named after its panel,
    so two panels never hear each other. Failing is not fatal: the senders say
    so and render the picture regardless.
    """
    try:
        done = subprocess.run(
            ["pulseaudio", "--start", "--exit-idle-time=-1", "--disallow-exit"],
            capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as err:
        say(f"No sound: pulseaudio would not run ({err})")
        return
    # It warns about running as root every time and starts anyway, which is
    # the normal case in a container and not worth printing.
    if done.returncode != 0:
        detail = (done.stderr or done.stdout).strip().splitlines()
        say(f"No sound: pulseaudio exited {done.returncode}"
            f"{' -- ' + detail[-1] if detail else ''}")
        return
    say("Sound server started")


# The whole configuration as it was read, for the settings that are not a
# panel's -- the launcher's list of links, so far.
_config = {}


# The form is grouped; nothing below it is, and nothing below it needs to be.
# One table says where each grouped key used to live, and one function puts it
# back there -- so regrouping the form cost this function rather than every
# reader of every setting. The names on the right are what the rest of this
# file, launcher.py and ha_send.py all still speak.
_GROUPED = {
    "launcher": {
        "layout": "launcher_layout",
        "theme": "launcher_theme",
        "columns": "launcher_columns",
        "align": "launcher_align",
        "tiles": "launcher_tiles",
        "focus_color": "launcher_focus_color",
        "tile_background": "launcher_tile_background",
        "tile_size": "launcher_tile_size",
        "tile_text_color": "launcher_tile_text_color",
        "avatar": "launcher_avatar",
        "avatar_voice": "launcher_avatar_voice",
        "voice_links": "launcher_voice_links",
        # Good morning, the first time each screen lights up in the morning.
        "morning": {"enabled": "launcher_morning",
                    "calendar": "launcher_morning_calendar"},
        "clock": {"show": "launcher_clock", "size": "launcher_clock_size",
                  "color": "launcher_clock_color"},
        "date": {"size": "launcher_date_size", "color": "launcher_date_color"},
        "weather": {"entity": "launcher_weather", "show": "launcher_weather_visible",
                    "size": "launcher_weather_size",
                    "color": "launcher_weather_color"},
        "background": {"source": "launcher_background", "clear": "launcher_background_clear",
                       "motion": "launcher_background_motion",
                       "blur": "launcher_background_blur",
                       "dim": "launcher_background_dim"},
        # enabled rather than on: an `on` key reads as the boolean true in
        # YAML 1.1, so the key would vanish from the form it names.
        "slideshow": {"enabled": "launcher_slideshow",
                      "urls": "launcher_slideshow_urls",
                      "seconds": "launcher_slideshow_seconds",
                      "fade": "launcher_slideshow_fade",
                      "rescan": "launcher_slideshow_rescan",
                      "after": "launcher_slideshow_after",
                      "clock": "launcher_slideshow_clock",
                      "date": "launcher_slideshow_date",
                      "weather": "launcher_slideshow_weather",
                      "avatar": "launcher_slideshow_avatar",
                      **{key: "launcher_slideshow_" + key
                         for key in SAVER_LOOK_KEYS}},
    },
    # These two carry the same names on both sides: they are grouped for the
    # eye, not renamed.
    "defaults": {k: k for k in ("port", "fps", "quality", "max_rate",
                                "keyboard",
                                "keep_profile", "locale", "homekit", "phone")},
    "debug": {k: k for k in ("stats", "show_media", "show_touches")},
}
# A panel's own two groups. Everything in advanced: keeps its own name, so it
# needs no table -- only touch: renames.
_PANEL_GROUPED = {
    "touch": {"rotate": "touch_rotate", "mirror_x": "touch_mirror_x",
              "mirror_y": "touch_mirror_y"},
}


def _spread(source, plan, into):
    """Copy one group's values out to the flat names, recursing on subgroups."""
    if not isinstance(source, dict):
        return
    for name, target in plan.items():
        value = source.get(name)
        if isinstance(target, dict):
            _spread(value, target, into)
        elif value is not None:
            # Plain assignment rather than setdefault: the flat keys are gone
            # from the schema in 4.0.0, so nothing can already hold one unless
            # somebody wrote it by hand -- and then the group they also wrote
            # is the more deliberate of the two.
            into[name if target is None else target] = value


def regroup(config):
    """Turn the grouped form into the flat keys everything else reads.

    A hand-written options file in the old flat shape passes through untouched,
    which is what keeps panels.example.json and UDISP_CONFIG working.
    """
    for group, plan in _GROUPED.items():
        _spread(config.get(group), plan, config)
    for panel in config.get("panels") or []:
        if not isinstance(panel, dict):
            continue
        for group, plan in _PANEL_GROUPED.items():
            _spread(panel.pop(group, None), plan, panel)
        advanced = panel.pop("advanced", None)
        if isinstance(advanced, dict):
            for key, value in advanced.items():
                if value is not None:
                    panel[key] = value
    return config


def load_panels():
    """Every panel to serve, as dictionaries of ha_send.py's options."""
    global _config
    for path in ("/data/options.json", os.environ.get("UDISP_CONFIG")):
        if path and os.path.exists(path):
            with open(path) as handle:
                config = json.load(handle)
            _config = regroup(config)
            panels = config.get("panels")
            if panels:
                shared = {
                    key: config[key]
                    for key in SHARED_KEYS
                    if given(config.get(key))
                }
                # A panel's own value wins -- but only if it is a value. An
                # add-on's form has no empty state to speak of, so a field
                # nobody filled in arrives as "", and a plain merge would let
                # that blank the shared one. The token is where this bites:
                # every panel would silently lose it.
                merged = [
                    {
                        **shared,
                        **{
                            key: value
                            for key, value in panel.items()
                            if key not in SHARED_KEYS or given(value)
                        },
                    }
                    for panel in panels
                ]
                # A panel that is not showing Home Assistant must be given no
                # token at all -- neither one of its own nor any the links
                # carry. Dropping them is the whole switch: the sender already
                # treats a panel with none as an ordinary page.
                #
                # The key is READ rather than popped, because the links are
                # handed out later and that step has to ask the same question.
                for original, panel in zip(panels, merged):
                    if kiosk_enabled(panel):
                        # Never inherit the household's token or start URL.
                        panel['token'] = original.get('token') or ''
                        panel['url'] = original.get('url') or ''
                    if str(panel.get("home_assistant", True)).lower() in (
                        "false",
                        "no",
                        "0",
                    ):
                        panel.pop("token", None)
                return merged
            # A file holding a single panel is a reasonable thing to write.
            if config.get("host"):
                return [config]
            return []

    if os.environ.get("HOST"):
        return [
            {
                key: os.environ[key.upper()]
                for key in (
                    "host",
                    "port",
                    "url",
                    "token",
                    "width",
                    "height",
                    "rotate",
                    "touch_rotate",
                    "fps",
                    "quality",
                    "capture_quality",
                    "rect_cost",
                )
                if os.environ.get(key.upper())
            }
        ]
    return []


# Where a panel's browser profile lives. /data is the add-on's own persistent
# volume, so what somebody signs into survives a restart and an update.
PROFILES = "/data/profiles"
# Where what a panel's pages download is kept, one folder per panel, and
# listed on the add-on's own page so it can be fetched from a telephone or a
# PC. Left out of the add-on's backups (backup_exclude in config.yaml): a
# backup is not where a downloaded film should go.
DOWNLOADS = "/data/downloads"
# Each panel's Wi-Fi and Bluetooth for its launcher, once main() has started
# the reading: None until then, and when no panel names its ESPHome device.
STATUS = None
RESUME = "/data/resume"


def profile_name(panel):
    """The directory name this panel's profile has, kept or not.

    Separate from profile_for because the sweep below has to ask a different
    question: not "does this panel want a profile" but "whose is this folder".
    A panel with keep_profile off still OWNS the name -- turning the option off
    should not make the sweep treat what is there as somebody else's and
    delete it.
    """
    who = str(panel.get("name") or panel.get("host") or "panel")
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in who)
    return safe or "panel"


def profile_for(panel):
    """This panel's profile directory, or None if it is not to keep one.

    One per panel and never shared: Chromium locks a profile directory, and a
    second browser pointed at the same one refuses to start at all. The name
    comes from the panel's own, reduced to something a filesystem is happy
    with, and falls back to its address when it has none.
    """
    if str(panel.get("keep_profile", True)).lower() in ("false", "no", "0"):
        return None
    return os.path.join(PROFILES, profile_name(panel))


def folder_size(path):
    """How many bytes are under here. Unreadable files count as nothing."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def sweep_profiles(panels):
    """Remove the profiles of panels that are no longer configured.

    A profile is a browser's whole home -- cookies, local storage, and several
    hundred megabytes of cache it fills on its own -- and nothing ever removed
    one. A panel renamed or taken out of the list left its folder behind for
    good, so /data grew by a browser's worth every time somebody tried a name
    and changed their mind. Reported from a real add-on at 2.1 GB, of which
    two thirds belonged to panels that did not exist any more.

    The list is the only thing that knows, which is why this lives here and
    not in the sender. Three guards, and the first is the one that matters:

    - Nothing is swept when no panels are configured. main() refuses to run in
      that state anyway, but a configuration that failed to load must never
      be read as "this house has no panels, delete everything".
    - Only direct children of PROFILES, and only directories. A file sitting
      there is somebody's, not ours.
    - A panel owns its name whether or not it keeps a profile, so switching
      keep_profile off does not hand the folder to the sweep.
    """
    if not panels:
        return
    if not os.path.isdir(PROFILES):
        return
    keep = {profile_name(panel) for panel in panels}
    for name in sorted(os.listdir(PROFILES)):
        if name in keep:
            continue
        path = os.path.join(PROFILES, name)
        if not os.path.isdir(path) or os.path.islink(path):
            continue
        freed = folder_size(path)
        try:
            shutil.rmtree(path)
        except OSError as err:
            say(f"could not remove the profile of \"{name}\", which is not a "
                f"panel any more ({err})")
            continue
        say(f"removed the browser profile of \"{name}\", which is not a panel "
            f"any more -- {freed / 1e6:.0f} MB")

    # And say what the ones being kept cost, because otherwise nobody finds
    # out until /data is full. A browser's cache is bounded now, so a figure
    # that keeps climbing past a few hundred megabytes is a bug rather than a
    # panel that has been running a long time -- and this is the line that
    # makes that visible without a shell inside the container. It is a walk of
    # the tree at startup, which is stat calls rather than reads.
    #
    # A panel with keep_profile off is the case the guard above creates and
    # nothing else would report: it still owns its folder, so the sweep leaves
    # it alone, and it no longer opens it, so the folder sits there for ever
    # with nobody reading it. That is right -- switching the option back on
    # should find what was there -- but it must not be silent, or somebody who
    # turned the option off to save space watches a gigabyte not move and has
    # no way to learn why.
    wants = {panel_name: profile_for(panel) is not None
             for panel in panels
             for panel_name in (profile_name(panel),)}
    for name in sorted(keep):
        path = os.path.join(PROFILES, name)
        if not os.path.isdir(path):
            continue
        size = folder_size(path) / 1e6
        if wants.get(name, True):
            say(f"the browser profile of \"{name}\" is {size:.0f} MB")
        else:
            say(f"\"{name}\" has keep_profile off, so it starts a fresh "
                f"browser every time and the {size:.0f} MB already under "
                f"{PROFILES}/{name} is kept but never opened. Turn "
                f"keep_profile back on to use it again, or remove that panel "
                f"from the list once to have this sweep take it away.")


# What the add-on's image is made of, by where each part is installed. Paths
# are the Dockerfile's: Playwright puts its browsers under root's cache unless
# PLAYWRIGHT_BROWSERS_PATH says otherwise, `playwright install chrome` is
# Google's own package in /opt/google, and the distribution's chromium (the
# fallback where there is no Chrome) lives in /usr/lib/chromium. First match
# wins, so a part nested in another is listed before it.
IMAGE_PARTS = (
    ("Google Chrome", ("/opt/google",)),
    ("Chromium (Playwright)", (os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
                               or "/root/.cache/ms-playwright",
                               "/ms-playwright")),
    ("Chromium (Debian)", ("/usr/lib/chromium",)),
    ("Python and its libraries", ("/usr/local",)),
    ("temporary files", ("/tmp", "/var/tmp")),
)
# Never walked as part of the image: kernel views, and Home Assistant's own
# folders mounted in (config, share, media...) -- those are the household's,
# not the add-on's. /data is walked on its own, as the add-on's data.
NOT_THE_IMAGE = ("/proc", "/sys", "/dev", "/run", "/data", "/config",
                 "/homeassistant", "/addon_configs", "/share", "/media",
                 "/ssl", "/backup", "/addons")
DISK_FIRST_S = 60
DISK_EVERY_S = 24 * 3600


def disk_use(top, skip=(), seen=None):
    """Bytes really on disk under `top`: blocks, a hard link counted once,
    never crossing into another filesystem or into `skip`."""
    seen = set() if seen is None else seen
    try:
        device = os.lstat(top).st_dev
    except OSError:
        return {}
    used = {}
    for root, dirs, files in os.walk(top):
        keep = []
        for name in dirs:
            path = os.path.join(root, name)
            if path in skip:
                continue
            try:
                if os.lstat(path).st_dev != device:
                    continue
            except OSError:
                continue
            keep.append(name)
        dirs[:] = keep
        for name in files:
            path = os.path.join(root, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if (info.st_dev, info.st_ino) in seen:
                continue
            seen.add((info.st_dev, info.st_ino))
            used[path] = info.st_blocks * 512
    return used


def disk_report(root="/"):
    """What the add-on takes on the server's disk, as lines for the log.

    Asked as "mesure la capacite d'espace que prend portall sur mon server".
    Nothing outside the container can say it -- Home Assistant shows a disk,
    not an add-on -- so the add-on measures itself: the image as the
    container sees it (which is what Docker keeps of it, uncompressed), and
    its own /data, which is where it grows.
    """
    def at(path):
        return os.path.join(root, path.lstrip("/"))
    image = disk_use(root, skip={at(p) for p in NOT_THE_IMAGE})
    parts = {name: 0 for name, _ in IMAGE_PARTS}
    system = 0
    # "The rest of the system" was 971 MB on a real box, one number nobody
    # could act on. The folders that make it, two levels down (/usr/lib,
    # /usr/share, ...), say whether it is libraries, fonts or something left
    # behind.
    system_by = {}
    for path, size in image.items():
        for name, places in IMAGE_PARTS:
            if any(path == at(p) or path.startswith(at(p).rstrip("/") + "/")
                   for p in places):
                parts[name] += size
                break
        else:
            system += size
            steps = path[len(root.rstrip("/")):].lstrip("/").split("/")
            deep = 3 if steps[:2] in (["usr", "lib"], ["usr", "share"]) else 2
            where = "/" + "/".join(steps[:deep])
            system_by[where] = system_by.get(where, 0) + size
    # /data by what it is: each screen's browser profile and downloads on
    # their own line, since those are what grow; the rest together.
    data = {}
    # Inside each profile too, by folder: a profile was measured at 651 MB on
    # a panel whose HTTP cache is capped at 150, so the rest is something the
    # cap does not reach -- a site's own storage, a downloaded component --
    # and which one decides what can be done about it.
    inside = {}
    top = at("/data")
    labels = {at(PROFILES): "browser profile of ",
              at(DOWNLOADS): "downloads of "}
    for path, size in disk_use(top).items():
        label = "everything else"
        for folder, words in labels.items():
            if path.startswith(folder + "/"):
                inner = path[len(folder) + 1:].split("/")
                if len(inner) > 1:
                    label = words + inner[0]
                    if folder == at(PROFILES):
                        # Default/<folder>, and one deeper under the folders
                        # that only hold others, so "Service Worker" says
                        # CacheStorage or ScriptCache rather than itself.
                        depth = 3 if inner[1] == "Default" else 2
                        if inner[1] == "Default" and len(inner) > 3 and \
                                inner[2] in ("Service Worker", "Storage"):
                            depth = 4
                        what = "/".join(inner[1:depth]) if len(inner) > \
                            depth - 1 else inner[-1]
                        mine = inside.setdefault(label, {})
                        mine[what] = mine.get(what, 0) + size
                break
        data[label] = data.get(label, 0) + size

    def mb(n):
        return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"
    whole = sum(image.values())
    kept = sum(data.values())
    lines = [f"Disk: this add-on takes {mb(whole + kept)} on the server -- "
             f"{mb(whole)} for the add-on itself, {mb(kept)} for its data"]
    for name, size in sorted(parts.items(), key=lambda kv: -kv[1]):
        if size >= 1e6:
            lines.append(f"  {name}: {mb(size)}")
    lines.append(f"  the rest of the system: {mb(system)}")
    lines += biggest(system_by, mb, 20e6)
    for name, size in sorted(data.items(), key=lambda kv: -kv[1]):
        lines.append(f"  data, {name}: {mb(size)}")
        lines += biggest(inside.get(name, {}), mb, 10e6)
    return lines


def biggest(sizes, mb, at_least, count=6):
    """The largest few of `sizes` as indented lines, those worth naming."""
    return [f"      {name}: {mb(size)}"
            for name, size in sorted(sizes.items(), key=lambda kv: -kv[1])
            if size >= at_least][:count]


def report_disk():
    """disk_report() in the log, a minute after the start and once a day."""
    def run():
        time.sleep(DISK_FIRST_S)
        while True:
            try:
                for line in disk_report():
                    say(line)
            except Exception as err:  # noqa: BLE001 - an accessory
                say(f"Disk: could not be measured ({err})")
            time.sleep(DISK_EVERY_S)
    threading.Thread(target=run, name="disk", daemon=True).start()


# The memory line. Asked for after the stutters that had been coming "depuis
# un bout de temps" went away with a restart of the Home Assistant VM, and
# only with that: something accumulates, and a fixed fault would have
# stuttered from the first minute. Whether it is a browser growing, the VM
# running short and compressing into its swap, or the host taking the CPU
# back is what an hour-by-hour record says -- and the hours BEFORE a stutter
# are exactly when nothing else is written down.
MEMORY_FIRST_S = 600
MEMORY_EVERY_S = 3600
# Looked at every minute between lines, so a machine running short is said
# when it happens rather than up to an hour later.
MEMORY_CHECK_S = 60
# Of the machine's memory still available: below the first it is said at
# once, and said again only after it has come back above the second.
MEMORY_LOW = 0.10
MEMORY_OK = 0.15


def _size(n):
    return f"{n / 1e9:.2f} GB" if abs(n) >= 1e9 else f"{n / 1e6:.0f} MB"


def _signed(n):
    return ("+" if n >= 0 else "-") + _size(abs(n))


def _span(seconds):
    seconds = int(seconds)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min"


def read_meminfo(proc="/proc"):
    """/proc/meminfo in bytes.

    Inside a container this is the MACHINE's -- the Home Assistant VM's --
    not the container's: Docker gives /proc/meminfo no view of its own.
    That is the half wanted here.
    """
    values = {}
    with open(os.path.join(proc, "meminfo")) as f:
        for line in f:
            key, _, rest = line.partition(":")
            parts = rest.split()
            if parts and parts[0].isdigit():
                scale = 1024 if parts[1:2] == ["kB"] else 1
                values[key.strip()] = int(parts[0]) * scale
    return values


def read_cpu(proc="/proc"):
    """(all the CPU time, the part the host kept), in ticks, or None.

    `steal` is the eighth number of /proc/stat's cpu line: time this machine
    wanted a CPU and the hypervisor gave it to something else. On a VM
    pinned to cores the host also uses, that is the other way a stutter
    comes and goes.
    """
    try:
        with open(os.path.join(proc, "stat")) as f:
            for line in f:
                if line.startswith("cpu "):
                    numbers = [int(x) for x in line.split()[1:]]
                    if len(numbers) < 8:
                        return None
                    # guest and guest_nice are already inside user and nice.
                    return sum(numbers[:8]), numbers[7]
    except (OSError, ValueError):
        pass
    return None


def read_cgroup(root="/sys/fs/cgroup"):
    """(this add-on's memory, the part of it that is file cache), or None."""
    def number(name):
        with open(os.path.join(root, name)) as f:
            return int(f.read().split()[0])

    def stat(name, key):
        with open(os.path.join(root, name)) as f:
            for line in f:
                field, _, value = line.partition(" ")
                if field == key:
                    return int(value)
        return 0
    try:
        return number("memory.current"), stat("memory.stat", "file")
    except (OSError, ValueError):
        pass
    try:  # cgroup v1
        return (number("memory/memory.usage_in_bytes"),
                stat("memory/memory.stat", "cache"))
    except (OSError, ValueError):
        return None


def process_stats(proc="/proc"):
    """{pid: (parent, start)} for every process this container can see.

    `start` is when it started, in clock ticks since the machine booted.
    """
    found = {}
    for name in os.listdir(proc):
        if not name.isdigit():
            continue
        try:
            with open(os.path.join(proc, name, "stat")) as f:
                text = f.read()
        except OSError:
            continue
        # The second field is the command in parentheses, and a command may
        # hold spaces and parentheses of its own -- Chrome names its helpers
        # that way -- so the fields after it are counted from the LAST one.
        after = text[text.rfind(")") + 2:].split()
        try:
            found[int(name)] = (int(after[1]), int(after[19]))
        except (IndexError, ValueError):
            continue
    return found


def process_tree(pid, stats):
    """`pid` and everything under it: a sender, its driver, its browser."""
    children = {}
    for child, (parent, _) in stats.items():
        children.setdefault(parent, []).append(child)
    tree, todo = set(), [pid]
    while todo:
        here = todo.pop()
        if here in tree or here not in stats:
            continue
        tree.add(here)
        todo.extend(children.get(here, ()))
    return tree


def process_memory(pid, proc="/proc"):
    """(bytes, exact) for one process.

    PSS rather than RSS: a browser's processes share most of their pages,
    and RSS counts every shared page once per process -- twenty-six Chrome
    processes would add to several times the machine. PSS divides each page
    between those sharing it, so the parts add up to the whole. RSS only
    when the kernel will not say, and the line then says it overcounts.
    """
    try:
        with open(os.path.join(proc, str(pid), "smaps_rollup")) as f:
            for line in f:
                if line.startswith("Pss:"):
                    return int(line.split()[1]) * 1024, True
    except (OSError, ValueError, IndexError):
        pass
    try:
        with open(os.path.join(proc, str(pid), "status")) as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024, False
    except (OSError, ValueError, IndexError):
        pass
    # Gone between the listing and the reading, or a kernel thread.
    return 0, True


class MemoryWatch:
    """What the memory line remembers from one line to the next."""

    def __init__(self, proc="/proc", cgroup="/sys/fs/cgroup",
                 clock=time.time):
        self.proc = proc
        self.cgroup = cgroup
        self.clock = clock
        try:
            self.tick = os.sysconf("SC_CLK_TCK")
        except (ValueError, OSError, AttributeError):
            self.tick = 100
        self.first = {}   # name -> (pid, bytes, when)
        self.last = {}    # name -> (pid, bytes)
        self.cpu = read_cpu(proc)
        self.at = clock()
        self.low = False

    def available(self):
        """(available, total) of the machine, in bytes."""
        try:
            info = read_meminfo(self.proc)
        except OSError:
            return 0, 0
        total = info.get("MemTotal", 0)
        return info.get("MemAvailable", info.get("MemFree", 0)), total

    def uptime(self):
        try:
            with open(os.path.join(self.proc, "uptime")) as f:
                return float(f.read().split()[0])
        except (OSError, ValueError, IndexError):
            return None

    def report(self, senders):
        """The lines for the log. `senders` is {panel name: sender pid}.

        Every change is over the time since the line before, said in words,
        because a line written early -- the machine running short -- makes
        the next window shorter than an hour.
        """
        now = self.clock()
        window = f"in the last {_span(now - self.at)}"
        self.at = now
        info = read_meminfo(self.proc)
        total = info.get("MemTotal", 0)
        free = info.get("MemAvailable", info.get("MemFree", 0))
        swap = info.get("SwapTotal", 0) - info.get("SwapFree", 0)
        head = (f"Memory: the machine has {_size(free)} available of "
                f"{_size(total)}")
        if info.get("SwapTotal"):
            head += f", {_size(swap)} in swap"
        cpu = read_cpu(self.proc)
        if cpu and self.cpu and cpu[0] > self.cpu[0]:
            kept = 100 * (cpu[1] - self.cpu[1]) / (cpu[0] - self.cpu[0])
            head += f"; the host kept {kept:.0f}% of its CPU {window}"
        self.cpu = cpu or self.cpu
        lines = [head]

        group = read_cgroup(self.cgroup)
        if group:
            used, cache = group
            lines.append(f"  this add-on: {_size(used)}, of which "
                         f"{_size(cache)} is file cache Linux takes back "
                         f"when it needs to")

        stats = process_stats(self.proc)
        uptime = self.uptime()
        for name in sorted(senders):
            pid = senders[name]
            tree = process_tree(pid, stats)
            if not tree:
                continue
            used, exact = 0, True
            for member in tree:
                size, measured = process_memory(member, self.proc)
                used += size
                exact = exact and measured
            line = (f"  {name}'s browser: {_size(used)} in "
                    f"{len(tree)} processes")
            if not exact:
                line += " (RSS, which counts shared memory more than once)"
            if uptime is not None and pid in stats:
                line += f", running for {_span(uptime - stats[pid][1] / self.tick)}"
            was = self.last.get(name)
            start = self.first.get(name)
            if start is None or start[0] != pid:
                start = self.first[name] = (pid, used, now)
                if was is not None and was[0] != pid:
                    line += "; started again since the last line"
            else:
                line += f"; {_signed(used - was[1])} {window}"
                line += (f", {_signed(used - start[1])} since "
                         f"{time.strftime('%d/%m %H:%M', time.localtime(start[2]))}")
            self.last[name] = (pid, used)
            lines.append(line)
        return lines

    def went_low(self):
        """'low' once the machine runs short, 'back' once it has room, or None."""
        free, total = self.available()
        if not total:
            return None
        share = free / total
        if not self.low and share < MEMORY_LOW:
            self.low = True
            return "low"
        if self.low and share > MEMORY_OK:
            self.low = False
            return "back"
        return None


def memory_senders():
    """{panel name: pid} of the senders running now."""
    with _running_lock:
        return {name: process.pid for name, process in _current.items()}


def report_memory(watch=None, senders=memory_senders):
    """The memory line, ten minutes after the start and every hour after."""
    def run():
        nonlocal watch
        try:
            watch = watch or MemoryWatch()
        except Exception as err:  # noqa: BLE001 - an accessory
            say(f"Memory: cannot be measured here ({err})")
            return
        due = time.monotonic() + MEMORY_FIRST_S
        failed = set()
        while True:
            time.sleep(MEMORY_CHECK_S)
            try:
                turn = watch.went_low()
                if turn == "low":
                    free, total = watch.available()
                    say(f"Memory: the machine is down to {_size(free)} "
                        f"available of {_size(total)}. If the screens "
                        f"stutter from now on, this is likely why; what "
                        f"holds it:")
                if turn == "back":
                    free, total = watch.available()
                    say(f"Memory: the machine has room again, "
                        f"{_size(free)} available of {_size(total)}")
                    continue
                if turn == "low" or time.monotonic() >= due:
                    for line in watch.report(senders()):
                        say(line)
                    due = time.monotonic() + MEMORY_EVERY_S
            except Exception as err:  # noqa: BLE001 - an accessory
                # Once per distinct failure: a fault that repeats every hour
                # is one fault, and the log is for the screens.
                if str(err) not in failed:
                    failed.add(str(err))
                    say(f"Memory: could not be measured ({err})")
                due = time.monotonic() + MEMORY_EVERY_S
    threading.Thread(target=run, name="memory", daemon=True).start()


def downloads_for(panel):
    """This panel's downloads folder, named like its profile."""
    return os.path.join(DOWNLOADS, profile_name(panel))


def kiosk_enabled(panel):
    return str(panel.get("kiosk_mode", False)).lower() in ("true", "yes", "1")


def sender_env(panel):
    env = dict(os.environ)
    env["PORTALL_KIOSK_PIN"] = str(panel.get("kiosk_pin") or "")
    if kiosk_enabled(panel):
        env.pop("HA_TOKEN", None)  # Do not fall back to a shared credential.
    return env


def command_for(panel):
    """One panel's options, as the command line ha_send.py expects."""
    argv = [sys.executable, "-u", SENDER]
    kiosk = kiosk_enabled(panel)
    if kiosk:
        argv += ["--kiosk-mode"]
    profile = None if kiosk else profile_for(panel)
    if profile:
        argv += ["--profile", profile]
    argv += ["--downloads", downloads_for(panel)]
    # Where the panel was, so a sender that stops unasked -- a browser that
    # closed under it -- comes back on that page rather than on its launcher.
    if not kiosk:
        argv += ["--resume", os.path.join(RESUME, profile_name(panel) + ".url")]
    if not kiosk and given(panel.get("assistant")):
        argv += ["--assistant-home", str(panel["assistant"])]
    if not kiosk and panel.get("_native_airplay") and given(panel.get("url")):
        # route_to_launcher attaches ?panel=... for panel status. AirPlay
        # polls its dedicated local endpoint, not the status query string.
        from urllib.parse import urlsplit,urlunsplit
        home=urlsplit(str(panel["url"]))
        argv += ["--native-airplay-home",urlunsplit((home.scheme,home.netloc,home.path,"",""))]
    if given(panel.get("saver")) and panel.get("saver_after"):
        # Not form fields: route_to_launcher works them out from the
        # launcher's slideshow.
        argv += ["--saver", str(panel["saver"]),
                 "--saver-after", f"{float(panel['saver_after']):g}"]
    for key in (
        "host",
        "port",
        "audio_port",
        "url",
        "token",
        "token_url",
        "width",
        "height",
        "rotate",
        "touch_rotate",
        "render_width",
        "render_height",
        "fps",
        "quality",
        "max_rate",
        "capture_quality",
        "urgent_fps",
        "urgent_window",
        "keyboard",
        "blank_after",
        "rect_cost",
        "browser",
        "locale",
        "user_agent",
    ):
        value = panel.get(key)
        # Zero means "not set" for the render size, because that is what an
        # add-on's number field offers when somebody wants to turn it off:
        # there is no way to leave it empty.
        if key in ("render_width", "render_height") and value in (0, "0"):
            continue
        if given(value):
            argv += [f"--{key.replace('_', '-')}", str(value)]
    # One line, because an add-on form has no repeatable field -- but split
    # the way a shell would, not on whitespace. The flag people actually need
    # here has spaces inside it (--host-resolver-rules="MAP * 1.1.1.1"), and
    # splitting on whitespace tore it into three flags that mean nothing.
    if panel.get("on_launcher"):
        # And Android's press on the launcher's own buttons: see the
        # sender's TOUCH_FX_JS.
        argv += ["--not-home-assistant", "--press-ripple"]
    for flag in shlex.split(str(panel.get("browser_args") or "")):
        argv += ["--browser-arg", flag]
    # A quality per link, which is easier to reason about than one per panel:
    # the panel does not know whether it is showing a film, and the link does.
    for link in panel.get("page_quality") or []:
        argv += ["--page-quality", link]
    # And a user agent per link, for the same reason and in the same shape.
    for link in panel.get("page_agent") or []:
        argv += ["--page-agent", link]
    # And a frame limit per link, for the same reason again.
    for link in panel.get("page_fps") or []:
        argv += ["--page-fps", link]
    # And a byte rate per link, for the film that needs one.
    for link in panel.get("page_rate") or []:
        argv += ["--page-rate", link]
    # And the token of the Home Assistant a link opens. Not a panel setting:
    # a token belongs to an origin, and the link is what names one.
    for link in ([] if kiosk else panel.get("page_token") or []):
        argv += ["--page-token", link]
    # And the links whose bar stays over a video, which is a link's own say.
    for link in panel.get("page_keep_bar") or []:
        argv += ["--page-keep-bar", link]
    for key in (
        "touch_mirror_x",
        "touch_mirror_y",
        "no_touch",
        "glide",
        "stereo",
        "freeze_animations",
        "stats",
        "show_media",
        "show_touches",
    ):
        # Accept the string forms a hand-written JSON file may carry.
        value = panel.get(key)
        if value is True or str(value).lower() in ("true", "yes", "1"):
            argv.append(f"--{key.replace('_', '-')}")
    # The way home: the sender's own corner unless a panel chose otherwise,
    # in the form or in the launcher's Reglages (gesture_changed).
    gesture = str(panel.get("home_gesture") or "").strip().lower()
    if gesture in HOME_GESTURES:
        argv += ["--home-gesture", gesture]
    # The finished picture is on unless a panel says otherwise, so the switch
    # turns it OFF: a board that will not decode a full-colour JPEG loses the
    # sharpening and keeps every picture it had.
    if str(panel.get("sharp", "")).strip().lower() in ("false", "no", "0"):
        argv.append("--no-refine")
    # Huffman tables made for each picture are on unless a panel says
    # otherwise, so this too only turns them OFF -- the way back for a board
    # whose decoder would refuse them.
    if str(panel.get("jpeg_optimize", "")).strip().lower() in ("false", "no", "0"):
        argv.append("--no-jpeg-optimize")
    # Not named after the option, because it is wider than the option: it
    # opens the sender's stdin to whatever started it -- the HomeKit
    # accessory, and a link asked for by voice. `control` is not a form
    # field; main() sets it when voice_links is on.
    if (str(panel.get("homekit", "")).strip().lower() in ("true", "yes", "1")
            or panel.get("control")):
        argv.append("--control")
    # Not a form field either: main() sets it on the screens an alert can be
    # shown on, which then keep a page ready for the camera.
    if panel.get("alerts"):
        argv.append("--alerts")
    return argv


def seed_profile(panel, name):
    """Start a panel's browser profile from one signed in by hand, once.

    Google refuses to sign a browser in when it can tell it is being driven,
    and that refusal is the whole reason this exists. What it checks is the
    SIGNING IN; afterwards the session is a cookie like any other. So the
    signing in is done in an ordinary browser somewhere else -- a Raspberry Pi,
    a laptop, anything with a Chromium a person clicks on -- and the profile it
    leaves behind is handed over here.

    Measured: a cookie written by a plain chromium process, with no automation
    of any kind attached, is sent by the automated browser opening the same
    profile directory.

    Copied rather than used where it lies, for two reasons: /share and /config
    are mapped read-only and a browser must write to its profile, and a profile
    is the panel's from then on -- what it signs into later stays.

    Only ever into an EMPTY profile. Doing it on every start would throw away
    everything the panel has done since, which is the opposite of the point.
    """
    source = str(panel.get("import_profile") or "").strip()
    if not source:
        return
    target = profile_for(panel)
    if target is None:
        say(f"[{name}] import_profile needs keep_profile on -- without a "
            f"profile kept between restarts there is nowhere to put it")
        return
    if os.path.isdir(target) and os.listdir(target):
        return
    if not os.path.isdir(source):
        say(f"[{name}] import_profile: {source} is not there. It should be a "
            f"folder this add-on can read -- under /share, /config or /media.")
        return
    try:
        shutil.copytree(source, target, dirs_exist_ok=True)
    except OSError as err:
        # An accessory must never cost the picture: a profile that would not
        # copy leaves the panel with a fresh one, which is what it had before.
        say(f"[{name}] import_profile: could not copy {source} ({err}) -- "
            f"carrying on with a fresh profile")
        return
    say(f"[{name}] started its browser profile from {source}")


class Remote:
    """A way in to one panel's sender that survives the sender restarting.

    The HomeKit accessory is started once and lives for as long as the
    add-on; a sender is a child process that dies and is started again on a
    backoff. So the accessory holds one of these rather than a pipe, and this
    carries whichever process is current -- otherwise the first crash would
    leave a paired remote writing into a closed pipe for ever, which from the
    sofa is a remote that simply stopped.

    A press for a panel whose sender is down is DROPPED, deliberately, and
    said once. Queueing it would replay a button somewhere in the next
    minute, at a moment nobody asked for.
    """

    def __init__(self, name):
        self.name = name
        self._process = None
        self._lock = threading.Lock()
        self._complained = False
        # The last volume the telephone set, re-sent to every sender that
        # starts. A key is a moment and is dropped when nobody is there; a
        # volume is a SETTING, and a sender that restarted at full volume
        # after somebody had turned it down would be the panel shouting.
        self._volume = None

    def set_process(self, process):
        with self._lock:
            self._process = process
            if process is not None:
                self._complained = False
                if self._volume is not None and process.stdin is not None:
                    try:
                        process.stdin.write(self._volume)
                        process.stdin.flush()
                    except (OSError, ValueError):
                        pass

    def send(self, kind, body):
        if kind == "home":
            line = "home\n"
        elif kind == "open":
            # An address from the configured links, never a word that was
            # heard. One line, so nothing in it may end one.
            body = str(body).strip()
            if not body or "\n" in body or "\r" in body:
                return False
            line = f"open {body}\n"
        elif kind == "volume":
            line = f"volume {body}\n"
            self._volume = line
        elif kind == "media":
            line = f"media {body}\n"
        elif kind in ("type", "search"):
            # Words somebody said. One line: what could end one is a space.
            words = " ".join(str(body).split())
            if not words:
                return False
            line = f"{kind} {words}\n"
        elif kind == "alert":
            # A camera to show, as JSON -- which never holds a raw line end.
            line = f"alert {body}\n"
        elif kind == "notify":
            # Words to show over the page, as JSON. Never printed here.
            line = f"notify {body}\n"
        elif kind == "share":
            # "Send the page you show": the answer comes back in the log,
            # as a line for the add-on alone (ADDON_ONLY).
            line = "share\n"
        elif kind == "gesture":
            # The way home, chosen in the launcher's Reglages.
            if body not in HOME_GESTURES:
                return False
            line = f"gesture {body}\n"
        else:
            line = f"key {body}\n"
        with self._lock:
            process = self._process
            if process is None or process.stdin is None:
                if not self._complained:
                    self._complained = True
                    say(f"[{self.name}] a key or a link was asked for while "
                        f"this panel's sender was not running -- dropped")
                return False
            try:
                process.stdin.write(line)
                process.stdin.flush()
            except (OSError, ValueError):
                # The child went away between the check and the write. Not
                # worth a line of its own: the restart says so already.
                return False
        return True


def in_use(panel):
    """Whether this panel is to be served -- its `enabled` switch.

    Asked for as a switch per screen "qui permet de faire soit une
    maintenance ... cela evite qu'il fasse une recherche de ecran alors que je
    l'ai deconnecter". A screen that is reflashed or unplugged would otherwise
    have a sender trying to reach it for ever, and a log full of it.

    Missing or blank means ON: the field is optional, every configuration
    saved before it existed has none, and none of those panels was switched
    off.
    """
    value = panel.get("enabled")
    return not given(value) or truthy(value)


# The Supervisor's own API, which an add-on reaches with SUPERVISOR_TOKEN. A
# name so a check can point it at a stand-in.
SUPERVISOR_API = "http://supervisor"


# Settings a screen used to be able to set for itself under advanced:, and
# which are now set once for every screen in defaults: (4.42.0). Asked as a
# duplication: the same names in two places of the form read as the same
# setting asked twice.
COMMON_ONLY = ("port", "fps", "quality", "max_rate", "keyboard",
               "keep_profile", "locale", "stats", "show_media", "show_touches")


def say_dropped_exceptions(panels):
    """Name a screen's own value the Supervisor now drops, and where it goes.

    The Supervisor drops a key the schema no longer has before this add-on
    ever sees it, and says so only in its own log, so a screen that had, say,
    its own fps quietly takes the common one. The stored options still carry
    it, which is the one place it can be read from.
    """
    for panel in panels:
        if not isinstance(panel, dict):
            continue
        advanced = panel.get("advanced")
        if not isinstance(advanced, dict):
            continue
        kept = {key: advanced[key] for key in COMMON_ONLY
                if given(advanced.get(key))}
        if kept:
            listed = ", ".join(f"{key}: {value}" for key, value in kept.items())
            say(f"[{panel.get('name') or panel.get('host')}] its own {listed} "
                f"under Advanced is no longer read: it is set once for every "
                f"screen now, in Common settings (or Diagnostics for stats, "
                f"show_media and show_touches). Put the value there if it is "
                f"the one you want")


def show_enabled_switch():
    # All add-on option writers share one read/merge/write lock.
    with _OPTIONS_LOCK:
        return _show_enabled_switch()


def _show_enabled_switch():
    """Materialize missing screen switches and secondary-display options.

    WHY. Reported straight after the switch shipped: "il aurait fallu qu'il
    soit visible dans option de mes ecrans". A screen saved before 4.31.0 has
    no `enabled` at all, and the form draws a switch from the SAVED value --
    so on those screens it was missing or drawn off while the screen was on,
    depending on the frontend. Nothing in config.yaml can fix that: defaults
    are merged into dicts, never into the items of a list. The household
    agreed to the add-on writing it ("ok fait le").

    Through the Supervisor's own /addons/self/options -- open to every add-on
    for itself, no hassio_api needed (api/middleware/security.py,
    api_bypass). That route REPLACES the stored options after validating
    them, so the whole set is sent back as /addons/self/info hands it over,
    which keeps "!secret" references as references rather than writing the
    secrets out. Only when some screen lacks the key, so it happens once; any
    failure is said and forgotten -- a screen with no key is on anyway, and
    the panels must never wait on this.
    """
    import urllib.request

    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return False
    headers = {"Authorization": f"Bearer {token}",
               "Content-Type": "application/json"}
    try:
        with urllib.request.urlopen(urllib.request.Request(
                f"{SUPERVISOR_API}/addons/self/info", headers=headers),
                timeout=10) as answer:
            options = json.loads(answer.read().decode())["data"]["options"]
        migrated = (launcher.appearance.migrate_options(options)
                    if launcher is not None else 0)
        panels = options.get("panels") or []
        say_dropped_exceptions(panels)
        missing = [p for p in panels if isinstance(p, dict) and "enabled" not in p]
        display_migrated = (launcher.display_bridge.migrate_options(options)
                            if launcher is not None else False)
        if not missing and not migrated and not display_migrated:
            return False
        # Right after the name, which is where the form lists it.
        if missing:
            options["panels"] = [
                p if not isinstance(p, dict) or "enabled" in p else
                {**{k: v for k, v in p.items() if k == "name"}, "enabled": True,
                 **{k: v for k, v in p.items() if k != "name"}}
                for p in panels
            ]
        body = json.dumps({"options": options}).encode()
        with urllib.request.urlopen(urllib.request.Request(
                f"{SUPERVISOR_API}/addons/self/options", data=body,
                headers=headers, method="POST"), timeout=10) as answer:
            answer.read()
    except Exception as err:  # noqa: BLE001 - an accessory, never the panels
        say(f"Could not add the \"Screen in use\" switch to the saved screens "
            f"({err}). They are all on; add enabled: false by hand in Edit in "
            f"YAML to switch one off.")
        return False
    if missing:
        say(f"Added the \"Screen in use\" switch to {len(missing)} saved screen(s), "
            "switched on. It shows in the form under My screens from now on.")
    if migrated:
        say(f"Migrated {migrated} retired launcher layout(s) to Prism.")
    if display_migrated:
        say("Secondary display: saved configuration; obsolete discovery and manual token options removed.")
    return True


def hold_panel(name):
    """Stop this panel's sender and keep it stopped. Returns once it is gone."""
    event = _held.setdefault(str(name), threading.Event())
    event.set()
    with _running_lock:
        process = _current.get(str(name))
    if process is None:
        return
    try:
        process.terminate()
        process.wait(15)
    except subprocess.TimeoutExpired:
        process.kill()
    except OSError:
        pass


def release_panel(name):
    """Let a held panel's sender start again, at once and without a backoff."""
    event = _held.get(str(name))
    if event is not None:
        event.clear()


def serve(panel, name, stop, remote=None):
    """Run one panel's sender, restarting it until asked to stop."""
    if not kiosk_enabled(panel):
        seed_profile(panel, name)
    delay = RESTART_DELAY_S
    held = _held.setdefault(str(name), threading.Event())
    while not stop.is_set():
        if held.is_set():
            stop.wait(0.5)
            continue
        started = time.monotonic()
        diagnostics.lifecycle(name, "starting")
        say(f"[{name}] starting")
        try:
            process = subprocess.Popen(
                command_for(panel),
                env=sender_env(panel),
                stdin=subprocess.PIPE if remote is not None else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except OSError as err:
            say(f"[{name}] could not start: {err}")
            stop.wait(delay)
            continue

        with _running_lock:
            _running.append(process)
            _current[str(name)] = process
        # Held between the check above and now: hold_panel found nothing to
        # stop, so this one has to go by itself.
        if held.is_set():
            process.terminate()
        if remote is not None:
            remote.set_process(process)
        # Prefix every line, so one log can carry several panels and still be
        # read.
        for line in process.stdout:
            if not line.startswith(ADDON_ONLY):
                say(f"[{name}] {line.rstrip()}")
            hand_line(name, line)
        process.wait()
        diagnostics.lifecycle(name, "stopped")
        if remote is not None:
            remote.set_process(None)
        with _running_lock:
            if process in _running:
                _running.remove(process)
            if _current.get(str(name)) is process:
                del _current[str(name)]

        if stop.is_set():
            return
        if held.is_set():
            say(f"[{name}] stopped while its profile is in use for signing in")
            delay = RESTART_DELAY_S
            continue
        ran_for = time.monotonic() - started
        if ran_for >= SHORT_RUN_S:
            delay = RESTART_DELAY_S  # it worked for a while; this was a blip
        say(f"[{name}] exited with {process.returncode} after {ran_for:.0f}s, "
            f"restarting in {delay}s")
        stop.wait(delay)
        # Widen only after having waited, so the first retry is prompt and it
        # is a repeated failure that earns the longer pause.
        if ran_for < SHORT_RUN_S:
            delay = min(delay * 2, MAX_RESTART_DELAY_S)


def ingress_port():
    """The port Home Assistant's ingress reaches this add-on on, or None.

    `ingress_port: 0` in config.yaml, because the add-on is on the host network
    and a fixed number could be taken on somebody's machine: the Supervisor
    picks one and says which in /addons/self/info. $PORTALL_SIGNIN_PORT names
    one directly, for a run outside Home Assistant.
    """
    fixed = os.environ.get("PORTALL_SIGNIN_PORT")
    if fixed:
        return int(fixed)
    import urllib.request

    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return None
    try:
        with urllib.request.urlopen(urllib.request.Request(
                f"{SUPERVISOR_API}/addons/self/info",
                headers={"Authorization": f"Bearer {token}"}),
                timeout=10) as answer:
            data = json.loads(answer.read().decode())["data"]
        return int(data.get("ingress_port") or 0) or None
    except Exception as err:  # noqa: BLE001 - an accessory, never the panels
        say(f"Sign-in page: could not ask the Supervisor for its port ({err})")
        return None


def start_signin(panels):
    """The add-on's Open Web UI page: sign a screen in from a telephone."""
    if signin is None:
        return None
    port = ingress_port()
    if not port:
        return None
    screens = {}
    for index, panel in enumerate(panels, start=1):
        if kiosk_enabled(panel):
            continue  # Never reuse an unrestricted sign-in session for a kiosk.
        name = str(panel.get("name") or panel.get("host") or f"panel {index}")
        screens[name] = {"profile": profile_for(panel),
                         "browser": panel.get("browser"),
                         "locale": panel.get("locale")}
    page = signin.SignIn(screens, hold_panel, release_panel, say)
    try:
        page.serve(port)
    except OSError as err:
        say(f"Sign-in page: could not listen on {port} ({err})")
        return None
    missing = signin.tools_missing()
    say("Sign-in page ready: Open Web UI on the add-on, from a telephone too"
        + (f" -- but this build is missing {', '.join(missing)}"
           if missing else ""))
    return page


def route_to_launcher(panels, where, own=None):
    """Send every panel whose url is "launcher" to its launcher.

    Its own, from `own` (name -> (address, launchers: entry)), when it has
    one; the house's at `where` otherwise. A function rather than a stretch
    of main() so that the address each panel is really handed can be checked
    without starting any sender.
    """
    own = own or {}
    # A shared launcher follows one satellite. Never wake every screen
    # sharing it: auto-select only when it has a single recipient. With more
    # than one, the household may explicitly select exactly one panel.
    shared = [p for p in panels
              if str(p.get("url", "")).strip().lower() == LAUNCHER_KEYWORD
              and (str(p.get("name", "")).strip().lower() not in own
                   or own[str(p.get("name", "")).strip().lower()][1].get("_secondary_auto"))]
    selected = [p for p in shared if truthy(p.get("assistant_home", False))]
    shared_assistant = (selected[0] if len(selected) == 1 else
                        shared[0] if len(shared) == 1 else None)
    if len(shared) > 1 and len(selected) != 1:
        say("Assistant home: shared launcher needs exactly one panel with "
            "advanced.assistant_home: true, or individual launchers.")
    for panel in panels:
        if str(panel.get("url", "")).strip().lower() != LAUNCHER_KEYWORD:
            continue
        name = str(panel.get("name", "")).strip()
        address, entry = own.get(name.lower(), (None, None))
        if address is None and where is None:
            # Say which of the two it is. Telling somebody who filled the
            # list in that it is empty sends them to look at the one thing
            # that is right.
            why = (
                "no links are configured; add some under links, or give this "
                "panel its own under launchers"
                if not (_config.get("links") or [])
                else "the launcher could not be served, for the reason above"
            )
            say(f"[{name or 'panel'}] url is \"{LAUNCHER_KEYWORD}\" "
                f"but {why}, or point this panel at a page of its own")
            panel["url"] = ""
            continue
        mine = (entry.get("links") or []) if entry else \
            (_config.get("links") or [])
        # The token belongs to Home Assistant, and the page this panel now
        # opens is the launcher. Without saying so, the sender would install
        # the token for the launcher's own address -- and the frontend ignores
        # a record whose hassUrl is not its own, so the dashboard behind a
        # tile would ask to log in with the token sitting unused in its
        # storage. The Home Assistant LINK is the house's dashboard address
        # now, which is where the token lives too, so the two cannot disagree.
        # A panel's own links are asked first, then the house's.
        home, _ = home_assistant_link(
            {"links": list(mine) + list(_config.get("links") or [])})
        if given(panel.get("token")) and not given(panel.get("token_url")):
            if given(home):
                panel["token_url"] = home
            else:
                say(f"[{name or 'panel'}] this panel starts on the launcher "
                    f"and has a token of its own, but no link carries a Home "
                    f"Assistant address to attach it to. Give the dashboard's "
                    f"link a token, or a tile opening it will ask to log in.")
        # The screen saver, when this launcher's slideshow is one: the same
        # server's /saver page, which the sender shows in a page of its own
        # after a while without a touch -- over whatever is open, the way a
        # PC's lock screen comes up over whatever was on it.
        minutes = saver_minutes(launcher_config(_config, entry) if entry
                                else _config)
        base = address if address is not None else where
        if (base and not kiosk_enabled(panel)
                and truthy(panel.get("assistant_home", True))
                and ((address is not None and not (entry or {}).get("_secondary_auto"))
                     or panel is shared_assistant)):
            panel["assistant"] = base.split("?")[0].rstrip("/")
        if minutes > 0 and base:
            panel["saver"] = base.split("?")[0].rstrip("/") + "/saver"
            panel["saver_after"] = minutes * 60
        if address is not None:
            panel["url"] = address
            panel["launcher_links"] = list(mine)
            if (entry or {}).get("_secondary_auto"):
                say(f"[{name}] launcher: automatic private view of the shared home, {len(mine)} link(s)")
            else:
                say(f"[{name}] launcher: its own, {len(mine)} link(s)")
        else:
            panel["url"] = where
            # Said on every panel sharing the house's launcher, because that
            # is what was reported as each panel not having its own: the way
            # to give it one is an entry under launchers:, and the form never
            # shows an empty list's shape.
            say(f"[{name or 'panel'}] launcher: the house's, {len(mine)} "
                f"link(s). To give this panel its own links and settings, add "
                f"an entry for it under launchers: -- panel: "
                f"{name or '<name>'} with its own links:")
        # Not a form field: the supervisor never sees this, it is what the
        # rewrite above already knows. A page of links does not paint in
        # stages, and the sender otherwise spends three seconds waiting for a
        # staging it will never see -- every time the corner brings the panel
        # home.
        panel["on_launcher"] = True
        if STATUS is not None and panel["url"]:
            # The page has to know whose Wi-Fi and Bluetooth to show, and a
            # house launcher is one address for every panel.
            from urllib.parse import quote
            # The same key PanelStatus files it under: its name, or its
            # host when it has none.
            who = str(panel.get("name") or panel.get("host") or "")
            panel["url"] = (panel["url"] + ("&" if "?" in panel["url"]
                                            else "?")
                            + "panel=" + quote(who, safe=""))


def give_page_settings(panels, config):
    """Each panel's quality, frame limit, user agent, bar and tokens per page.

    Read from the links that panel opens: its own launcher's when it has one,
    so a panel with its own launcher is independent in this too. Tokens are
    the exception and are asked of the house's links as well, after the
    panel's own: a token is a credential for an address rather than a look,
    and a Home Assistant tile without one asks to log in. A panel that opted
    out of Home Assistant carries none, which is all home_assistant: false
    ever meant.
    """
    house = config.get("links") or []
    for panel in panels:
        if kiosk_enabled(panel):
            continue  # A dedicated panel token is required; never inherit link tokens.
        mine = panel.get("launcher_links")
        links = {"links": mine if mine is not None else house}
        for key, values in (("page_quality", page_quality_from(links)),
                            ("page_agent", page_agent_from(links)),
                            ("page_fps", page_fps_from(links)),
                            ("page_rate", page_rate_from(links)),
                            ("page_keep_bar", page_keep_bar_from(links))):
            if values:
                panel.setdefault(key, values)
        if str(panel.get("home_assistant", True)).strip().lower() \
                in ("false", "no", "0"):
            continue
        keys = page_tokens_from(
            {"links": list(mine or []) + list(house)} if mine is not None
            else links)
        if keys:
            panel.setdefault("page_token", keys)


def voice_target(panels, config, satellite="", asked=""):
    """The panel a voice request is for, or (None, why).

    The one that heard it, when Home Assistant says which voice assistant
    that was and a panel follows it (its avatar_voice, or the house
    launcher's); the only panel, when there is one; a panel named in the
    event. Never a guess between several -- opening a link on the wrong
    screen is worse than saying so.
    """
    named = [p for p in panels if str(p.get("name", "")).strip()]
    if asked:
        for panel in named:
            if str(panel["name"]).strip().lower() == asked.strip().lower():
                return panel, None
        return None, (f"it named the panel \"{asked}\", and the panels are "
                      + ", ".join(str(p.get("name")) for p in named))
    if len(panels) == 1:
        return panels[0], None
    if satellite:
        own = own_launchers(config, panels)
        house = str(config.get("launcher_avatar_voice") or "").strip()
        found = []
        for panel in named:
            entry = own.get(str(panel["name"]).strip().lower()) or {}
            follows = str(entry.get("avatar_voice") or house).strip()
            if follows == satellite:
                found.append(panel)
        if len(found) == 1:
            return found[0], None
        return None, (f"{satellite} heard it, and no single panel follows "
                      f"that voice assistant. Put {satellite} in avatar_voice "
                      f"of the panel it belongs to, under launchers:")
    return None, ("it did not say which voice assistant heard it, and there "
                  "are several panels. Fire portall_open with panel: <name>")


def home_assistant_origin(panel, config):
    """Where this panel's own browser reaches Home Assistant, or None.

    The address of the link that carries a token -- the dashboard's -- the
    panel's own links first, then the house's; or, for a panel that shows the
    dashboard itself with a token of its own, that address.
    """
    from urllib.parse import urlsplit

    def origin(url):
        split = urlsplit(str(url or "").strip())
        if split.scheme in ("http", "https") and split.netloc:
            return f"{split.scheme}://{split.netloc}"
        return None
    for link in list(panel.get("launcher_links") or []) \
            + list(config.get("links") or []):
        if given(link.get("url")) and given(link.get("token")):
            found = origin(link["url"])
            if found:
                return found
    if given(panel.get("token")):
        for key in ("token_url", "url"):
            found = origin(panel.get(key))
            if found:
                return found
    return None


# A word in an entity id that says it is a screen's backlight, for an ESPHome
# device that has more than one light.
BACKLIGHT_WORDS = re.compile(r"backlight|retro|ecran|screen|display|lcd")


def backlight_of(panel, base, token):
    """The light that is this screen's backlight, as (entity id, why not).

    Its ESPHome device is found the way the launcher's Wi-Fi icon finds it,
    by the screen's address. Its only light is the backlight; with several,
    the one whose name says so.
    """
    helper = PanelStatus([], base, token)
    want = {"device": str(panel.get("esphome_device") or "").strip(),
            "host": str(panel.get("host") or "").strip()}
    found = PanelStatus.match(want, helper.devices_known())
    if found is None:
        return None, (f"no ESPHome device in Home Assistant has the address "
                      f"{want['host'] or '?'} -- add esphome_device: <its "
                      f"name> under this screen's advanced (Edit in YAML)")
    lights = sorted(e for e in helper.entities_of(found["id"])
                    if e.startswith("light."))
    if len(lights) == 1:
        return lights[0], None
    named = [e for e in lights if BACKLIGHT_WORDS.search(e)]
    if len(named) == 1:
        return named[0], None
    title = found.get("title") or found.get("name") or "?"
    if not lights:
        return None, f"its ESPHome device \"{title}\" has no light"
    return None, (f"its ESPHome device \"{title}\" has several lights ("
                  + ", ".join(lights) + ") and none is plainly the backlight")


def plan_alerts(panels, names):
    """The alerts asked for; the screens they can appear on are marked.

    Before the senders start, because a screen an alert can appear on keeps
    a page ready for the camera and takes requests on its control channel.
    """
    asked = _config.get("alerts") or []
    if not asked:
        return []
    if alerts is None:
        say("Alerts are set, but this build has no alerts.py in it. The "
            "panels are unaffected.")
        return []
    planned = alerts.parse(asked, names, say)
    shown_on = set()
    for alert in planned:
        shown_on.update(alerts.targets(alert, names))
    for panel, name in zip(panels, names):
        if name in shown_on:
            panel["alerts"] = True
            panel["control"] = True
    for alert in planned:
        say(f"Alerts: {alert['sensor']} shows {alert['camera']} for "
            f"{alert['seconds']}s on "
            + (", ".join(alert["panels"]) if alert["panels"]
               else "every screen")
            + ("; a dark screen is lit for it" if alert["wake"] else ""))
    return planned


def start_alerts(panels, names, planned, remotes):
    """Follow the alerts' sensors, and put their cameras on the screens."""
    if not planned:
        return None
    every = list(_config.get("links") or [])
    for entry in own_launchers(_config, panels).values():
        every += list(entry.get("links") or [])
    route = Weather(*home_assistant_link({"links": every}), None)
    by_name = dict(zip(names, panels))
    lights = {}
    # The screens an alert lit -- found off, turned on -- and with which
    # light: the only ones put back in the dark afterwards, and only when the
    # sender says nobody touched them.
    lit = {}
    said = set()

    def once(key, text):
        if key not in said:
            said.add(key)
            say(text)

    def light_of(name):
        if name not in lights:
            try:
                lights[name], why = backlight_of(by_name[name], route.url,
                                                 route.token)
            except Exception as err:  # noqa: BLE001 - asked again next time
                return None, f"Home Assistant could not be asked ({err})"
            if why:
                return None, why
        return lights[name], None

    def wake(name):
        light, why = light_of(name)
        if light is None:
            once(f"light {name}", f"[{name}] alert: the screen cannot be lit "
                 f"-- {why}")
            return
        state = alerts.ask(route.url, route.token, f"/api/states/{light}")
        if (state or {}).get("state") == "off":
            alerts.ask(route.url, route.token, "/api/services/light/turn_on",
                       {"entity_id": light})
            lit[name] = light
            say(f"[{name}] alert: lighting the screen ({light})")

    def fire(alert):
        camera = alert["camera"]
        state = alerts.ask(route.url, route.token, f"/api/states/{camera}")
        attributes = (state or {}).get("attributes") or {}
        access = attributes.get("access_token")
        if not access:
            say(f"Alerts: {camera} gives no picture -- Home Assistant hands "
                f"out no access token for it, so it is not a camera it shows")
            return
        title = str(attributes.get("friendly_name") or camera)
        for name in alerts.targets(alert, names):
            remote = remotes.get(name)
            origin = home_assistant_origin(by_name[name], _config)
            if origin is None:
                once(f"origin {name}", f"[{name}] alert: cannot show "
                     f"{camera} -- this screen's browser has no address for "
                     f"Home Assistant. Give the Home Assistant link its "
                     f"token (3 · Shared links).")
                continue
            # The address carries the camera's own access token: never
            # printed, here or by the sender.
            body = json.dumps({
                "url": alerts.camera_address(origin, camera, access),
                "name": title, "seconds": alert["seconds"]})
            if remote is not None and remote.send("alert", body):
                say(f"[{name}] alert: {alert['sensor']} -- showing {camera} "
                    f"for {alert['seconds']}s")
            if alert["wake"]:
                try:
                    wake(name)
                except Exception as err:  # noqa: BLE001
                    say(f"[{name}] alert: the screen could not be lit ({err})")

    def watch(name):
        def back_to_dark():
            light = lit.pop(name, None)
            if light is None:
                return
            try:
                alerts.ask(route.url, route.token,
                           "/api/services/light/turn_off",
                           {"entity_id": light})
                say(f"[{name}] alert: dark again, as it was ({light})")
            except Exception as err:  # noqa: BLE001
                say(f"[{name}] alert: the screen could not be put back in "
                    f"the dark ({err})")

        def on_line(line):
            if line.startswith(alerts.UNTOUCHED):
                # Not on this thread: it reads the sender's log.
                threading.Thread(target=back_to_dark, daemon=True).start()
            elif line.startswith(alerts.TOUCHED):
                # Somebody is using it now; its own timeout is in charge.
                lit.pop(name, None)
            elif line.startswith(alerts.ENDED) and (
                    "went dark" in line or "not shown" in line):
                # Dark already, or never lit: nothing to put back.
                lit.pop(name, None)
        return on_line

    lighting = []
    for alert in planned:
        if alert["wake"]:
            for name in alerts.targets(alert, names):
                if name not in lighting:
                    lighting.append(name)
                    watch_lines(name, watch(name))
    return alerts.Alerts(route.url, route.token, planned, fire, say).start()


def start_voice_links(panels, remotes):
    """Keep Home Assistant's automation in step and act on what it hears."""
    house = page_links(_config.get("links") or [])
    every = list(house)
    for entry in own_launchers(_config, panels).values():
        every += page_links(entry.get("links") or [])
    route = Weather(*home_assistant_link({"links": every}), None)
    wanted = truthy(_config.get("launcher_voice_links", False))
    if voicelinks is None:
        if wanted:
            say("voice_links is on but this build has no voicelinks.py in it. "
                "The panels are unaffected.")
        return None
    if not wanted:
        # Take away what an earlier start wrote, so turning it off is all it
        # takes. Quiet when there is nothing to take away.
        voicelinks.remove(route.url, route.token, say)
        return None

    def act(kind, name, satellite, asked):
        panel, why = voice_target(panels, _config, satellite, asked)
        if panel is None:
            say(f"Voice links: \"{name or 'home'}\" was asked for, but {why}")
            return
        who = str(panel.get("name") or panel.get("host") or "panel")
        remote = remotes.get(who)
        if remote is None:
            return
        if kind == voicelinks.HOME:
            if remote.send("home", True):
                say(f"[{who}] voice: back to its home page")
            return
        if kind == getattr(voicelinks, "SEND", None):
            ask_to_share(who, panel, remote, name)
            return
        if kind in (voicelinks.TYPE, voicelinks.SEARCH):
            # The words go to the sender, never to this log: somebody may
            # dictate a password.
            what = "a search" if kind == voicelinks.SEARCH else "words"
            if remote.send(kind, name):
                say(f"[{who}] voice: {what} for the page "
                    f"({len(name)} characters)")
            return
        mine = panel.get("launcher_links")
        mine = page_links(mine) if mine is not None else None
        link = (voicelinks.find_link(mine if mine is not None else house, name)
                or voicelinks.find_link(every, name))
        if link is None:
            say(f"[{who}] voice: no link is called \"{name}\"")
            return
        url = str(link.get("url") or "").strip()
        if url.lower() == getattr(launcher, "FILES_KEYWORD", "files") \
                and str(panel.get("url") or "").startswith("http"):
            # The Files page belongs to the launcher this panel comes home to.
            url = (str(panel["url"]).split("?")[0].rstrip("/")
                   + getattr(launcher, "FILES_HREF", "/files"))
        if remote.send("open", url):
            say(f"[{who}] voice: opening {link.get('name')}")

    return voicelinks.VoiceLinks(route.url, route.token, every, act,
                                 say).start()


def ha_route(panels):
    """Home Assistant's REST address and a credential for it, as a Weather.

    The Supervisor's own route under Home Assistant; by hand, the first link
    with an address and a token, the panels' own launchers' included.
    """
    every = list(_config.get("links") or [])
    for entry in own_launchers(_config, panels).values():
        every += list(entry.get("links") or [])
    return Weather(*home_assistant_link({"links": every}), None)


def start_notices(panels, names, remotes):
    """Show portall_notify's words on the screens it names, or on all."""
    if notices is None:
        return None
    route = ha_route(panels)
    said = set()

    def act(data):
        body = notices.notice(data)
        if body is None:
            say(f"Notices: a {notices.EVENT} event with no message and no "
                f"title -- nothing to show")
            return
        wanted, unknown = notices.screens(data, names)
        for name in unknown:
            if name not in said:
                said.add(name)
                say(f"Notices: {notices.EVENT} names the screen \"{name}\", "
                    f"and the screens are " + ", ".join(names))
        shown = []
        for name in wanted:
            remote = remotes.get(name)
            if remote is not None and remote.send("notify", json.dumps(body)):
                shown.append(name)
        if shown:
            # How long, and where -- never the words: an automation may put
            # anything in them.
            say(f"Notices: shown for {body['seconds']:.0f}s on "
                + ", ".join(shown))
    return notices.EventFollower(route.url, route.token, notices.EVENT, act,
                                 say, "Notices").start()


# A telephone asked for per panel, while its sender is asked for the page:
# the phone service an event named, or "" for the setting's.
_share_asked = {}


def ask_to_share(who, panel, remote, phone=""):
    """Ask a panel's sender for the page it shows, to send to a telephone."""
    if notices is None:
        say(f"[{who}] share: this build has no notices.py in it")
        return
    _share_asked[who] = str(phone or "")
    if remote.send("share", True):
        say(f"[{who}] share: asking the screen for its page")


def start_sharing(panels, names):
    """Send a page a screen hands over (SHARE lines) to the telephones."""
    if notices is None:
        return
    route = ha_route(panels)
    by_name = dict(zip(names, panels))
    prefix = ADDON_ONLY + "share "

    def send(name, shared):
        panel = by_name[name]
        phone = _share_asked.pop(name, "") or _config.get("phone")
        services, why = notices.phone_services(route.url, route.token, phone)
        if not services:
            say(f"[{name}] share: not sent -- {why}")
            return
        french = str(panel.get("locale") or "").lower().startswith("fr")
        payload = notices.phone_message(
            shared, name, home_assistant_origin(panel, _config), french)
        sent, failed = notices.send_to_phones(route.url, route.token,
                                              services, payload)
        host = urllib.parse.urlsplit(str(shared.get("url") or "")).hostname
        host = (host or "").removeprefix("www.")
        if sent:
            # The site, not the address: the page's path may carry anything.
            say(f"[{name}] share: {host or 'the page'} sent to "
                + ", ".join("notify." + s for s in sent)
                + ("" if str(phone or "").strip() or len(sent) == 1 else
                   " -- every telephone with Home Assistant's app; name one "
                   "in 1 · Common settings > Telephone to send to it alone"))
        for service, err in failed:
            say(f"[{name}] share: notify.{service} refused it ({err})")

    def watch(name):
        def on_line(line):
            if not line.startswith(prefix):
                return
            try:
                shared = json.loads(line[len(prefix):])
            except ValueError:
                return
            if not isinstance(shared, dict) or not shared.get("url"):
                return
            threading.Thread(target=send, args=(name, shared),
                             daemon=True).start()
        return on_line

    for name in names:
        watch_lines(name, watch(name))


def morning_settings(panel, name, panels):
    """This screen's launcher settings: its own launchers: entry over the
    house's, the way its page of links is made."""
    entry = own_launchers(_config, panels).get(str(name).strip().lower())
    return launcher_config(_config, entry) if entry else _config


def start_morning(panels, names, remotes):
    """Say good morning on each screen that asks, when it first wakes."""
    if morning is None:
        return
    route = ha_route(panels)
    by_name = dict(zip(names, panels))
    locks = {}

    def greet(name):
        panel = by_name[name]
        settings = morning_settings(panel, name, panels)
        with locks.setdefault(name, threading.Lock()):
            try:
                day, hour, now, end = morning.local_now(route.url,
                                                        route.token)
            except Exception as err:  # noqa: BLE001
                say(f"[{name}] morning: Home Assistant could not be asked "
                    f"the time ({err})")
                return
            if not morning.is_morning(hour):
                return
            if morning.greeted_today(name, day):
                return
            french = str(panel.get("locale") or "").lower().startswith("fr")
            weather = None
            entity = str(settings.get("launcher_weather") or "").strip()
            if entity:
                try:
                    weather = morning.read_weather(route.url, route.token,
                                                   entity)
                except Exception as err:  # noqa: BLE001
                    say(f"[{name}] morning: no weather ({entity}: {err})")
            events, looked = [], False
            try:
                calendars = morning.calendars_of(
                    route.url, route.token,
                    settings.get("launcher_morning_calendar"))
                if calendars:
                    events = morning.read_events(route.url, route.token,
                                                 calendars, now, end)
                    looked = True
            except Exception as err:  # noqa: BLE001
                say(f"[{name}] morning: no calendar ({err})")
            title, message, spoken = morning.greeting(french, weather,
                                                      events, looked)
            remote = remotes.get(name)
            if remote is not None:
                remote.send("notify", json.dumps(
                    {"title": title, "message": message, "seconds": 20}))
            try:
                satellite, why = morning.satellite_for(
                    route.url, route.token,
                    settings.get("launcher_avatar_voice"))
                if satellite is None:
                    say(f"[{name}] morning: shown, not said -- {why}")
                    return
                morning.announce(route.url, route.token, satellite, spoken)
                say(f"[{name}] morning: said on {satellite}")
            except Exception as err:  # noqa: BLE001
                say(f"[{name}] morning: shown, not said ({err})")

    def watch(name):
        dark = {"was": False}

        def on_line(line):
            if line.startswith("Panel asleep"):
                dark["was"] = True
            elif line.startswith("Panel awake"):
                if dark["was"]:
                    threading.Thread(target=greet, args=(name,),
                                     daemon=True).start()
                dark["was"] = False
        return on_line

    wanted = []
    for name, panel in zip(names, panels):
        settings = morning_settings(panel, name, panels)
        if truthy(settings.get("launcher_morning", False)):
            wanted.append(name)
            watch_lines(name, watch(name))
    if wanted:
        say("Morning: a good morning on " + ", ".join(wanted)
            + f" when it first lights up between {morning.MORNING_FROM} h "
            f"and {morning.MORNING_UNTIL} h")


def main():
    panels = load_panels()
    if not panels:
        say("No panels configured. Set them in the add-on options, or point "
            "$UDISP_CONFIG at a JSON file, or set HOST, URL and TOKEN.")
        return 1

    # Beside the panels, never in front of them: two requests to the
    # Supervisor, and a screen must not wait on a form.
    threading.Thread(target=show_enabled_switch, name="enabled-switch",
                     daemon=True).start()

    # Before anything is started, and after the list is known to be a real
    # one: a browser holding a profile open is not a folder to be removing.
    # EVERY panel, switched off or not: a screen away for maintenance keeps
    # its profile -- the sites signed into from it -- for when it comes back.
    sweep_profiles(panels)
    # A minute later, in the background: what the add-on takes on disk.
    report_disk()
    # Ten minutes later, then every hour: what the browsers and the machine
    # hold in memory.
    report_memory()

    paused = [p for p in panels if not in_use(p)]
    panels = [p for p in panels if in_use(p)]
    for panel in paused:
        say(f"[{panel.get('name') or panel.get('host')}] switched off (enabled: "
            "false) -- not served, and not looked for on the network. Its "
            "settings and its profile are kept.")
    if not panels:
        # Not an exit: an add-on that stops looks broken in Home Assistant,
        # and a restart loop is worse. It waits, doing nothing, until it is
        # stopped -- saving the options restarts it anyway.
        say("Every panel is switched off, so there is nothing to serve. Switch "
            "one back on under My screens and restart the add-on.")
        idle = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: idle.set())
        signal.signal(signal.SIGINT, lambda *_: idle.set())
        idle.wait()
        return 0

    # Before the check below, because a panel asking for the launcher has no
    # url of its own until this has given it one.
    global STATUS
    # Before the launchers: a way home chosen in their Reglages is written
    # into these, which is what a sender is started with.
    _SCREENS.clear()
    _SCREENS.update({screen_key(p).lower(): p for p in panels if screen_key(p)})
    route = Weather(*home_assistant_link(_config), None)
    STATUS = PanelStatus(panels, route.url, route.token).start()
    where, own = start_launchers(_config, panels)
    route_to_launcher(panels, where, own)

    give_page_settings(panels, _config)

    missing = [p for p in panels if not p.get("host") or not p.get("url")]
    if missing:
        # Named, because the url used to be inheritable from the top of the
        # form and is not any more: a configuration that worked yesterday
        # arrives here today with nothing to show, and "every panel needs a
        # url" does not say that a setting moved.
        say("Every panel needs a host and a url of its own: "
            + ", ".join(str(p.get("name") or p.get("host") or "?")
                        for p in missing)
            + ". Put \"launcher\" there for the page of links, or the "
              "address of the page that panel shows. Home Assistant's own "
              "address is a link now rather than a setting at the top -- see "
              "\"Moving from 2.x\" in the documentation.")
        return 1

    stop = threading.Event()

    def shut_down(signum, frame):
        say("Stopping")
        stop.set()
        # Ask the senders to go first. Without this each thread stays blocked
        # reading a browser's output until that browser decides to end, which
        # is not a thing it plans to do.
        with _running_lock:
            for process in _running:
                try:
                    process.terminate()
                except OSError:
                    pass

    signal.signal(signal.SIGTERM, shut_down)
    signal.signal(signal.SIGINT, shut_down)

    # Before any sender, not after. Each one makes its own null sink inside
    # this server as it starts, and a sender that got there first found no
    # server at all -- pactl then tries to spawn its own, which is both slow
    # and a second server nobody wanted.
    start_pulseaudio()
    threads = []
    remotes = []
    names = [str(panel.get("name") or panel.get("host") or f"panel {index}")
             for index, panel in enumerate(panels, start=1)]
    diagnostics.configure(names)
    # Marks the screens an alert can appear on, which need a control channel.
    planned = plan_alerts(panels, names)
    every_remote = {}
    for name, panel in zip(names, panels):
        wants = str(panel.get("homekit", "")).strip().lower() in ("true", "yes", "1")
        # Every screen has a way in: the HomeKit remote, a link asked for by
        # voice, a camera alert, and now a notification from any automation
        # (portall_notify), which can be for any screen at any time.
        panel["control"] = True
        remote = Remote(name)
        every_remote[str(name)] = remote
        _SCREEN_REMOTES[str(name).lower()] = remote
        if wants:
            remotes.append((name, remote))
        thread = threading.Thread(target=serve, args=(panel, name, stop, remote),
                                  daemon=True)
        thread.start()
        threads.append(thread)
    say(f"Serving {len(threads)} panel(s)")

    # After the senders, for the same reason as the accessory below.
    start_voice_links(panels, every_remote)
    start_alerts(panels, names, planned, every_remote)
    start_notices(panels, names, every_remote)
    start_sharing(panels, names)
    start_morning(panels, names, every_remote)
    sign_in = start_signin(panels)

    # After the senders, so a press cannot arrive before there is anything to
    # hand it to -- and because the accessory is the accessory here: the
    # panels are the point and this must never be what delays them.
    televisions = []
    if remotes:
        if homekit is None:
            say("homekit is on but this build has no homekit.py in it. "
                "The panels are unaffected.")
        else:
            televisions = homekit.start(
                [(name, remote.send) for name, remote in remotes],
                HOMEKIT_DIR, say)

    # The container lives as long as the panels do.
    while not stop.is_set():
        stop.wait(1)
    if sign_in is not None:
        sign_in.finish("the add-on is stopping")
    for television in televisions:
        television.stop()
    for thread in threads:
        thread.join(timeout=5)
    # Anything still up had its chance to leave politely.
    with _running_lock:
        for process in _running:
            try:
                process.kill()
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

