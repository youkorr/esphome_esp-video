# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Validated visual preferences for the launcher.

Only the page's appearance belongs here. Home Assistant services, automations,
weather sources and assistant configuration remain add-on configuration.
``FIELDS`` is also the JSON-serializable contract used by the settings dialog.
"""

import json
import os
import tempfile
import threading
from urllib.parse import urlsplit

PATH = "/appearance.json"

# Keep these palette names in sync with launcher.PALETTES without importing the
# launcher: it imports this module to create its preferences and settings page.
_PALETTE_NAMES = (
    ("theme", "Selon le thème", "Follow theme"),
    ("slate", "Ardoise", "Slate"),
    ("gray", "Gris", "Gray"),
    ("zinc", "Zinc", "Zinc"),
    ("neutral", "Neutre", "Neutral"),
    ("stone", "Pierre", "Stone"),
    ("red", "Rouge", "Red"),
    ("amber", "Ambre", "Amber"),
    ("yellow", "Jaune", "Yellow"),
    ("lime", "Citron vert", "Lime"),
    ("green", "Vert", "Green"),
    ("emerald", "Émeraude", "Emerald"),
    ("teal", "Sarcelle", "Teal"),
    ("cyan", "Cyan", "Cyan"),
    ("sky", "Bleu ciel", "Sky"),
    ("blue", "Bleu", "Blue"),
    ("indigo", "Indigo", "Indigo"),
    ("violet", "Violet", "Violet"),
    ("purple", "Pourpre", "Purple"),
    ("fuchsia", "Fuchsia", "Fuchsia"),
    ("pink", "Rose", "Pink"),
    ("rose", "Rose rouge", "Rose"),
    ("white", "Blanc", "White"),
    ("black", "Noir", "Black"),
)


def _options(*items):
    return [{"value": value, "fr": fr, "en": en} for value, fr, en in items]


_COLORS = _options(*_PALETTE_NAMES)
_SIZES = _options(
    ("small", "Petite", "Small"), ("medium", "Moyenne", "Medium"),
    ("large", "Grande", "Large"), ("huge", "Très grande", "Huge"),
)


def _field(key, section, kind, fr, en, options=(), **constraints):
    return {
        "key": key, "section": section, "kind": kind,
        "fr": fr, "en": en, "options": list(options), **constraints,
    }


FIELDS = [
    _field("layout", "layout", "choice", "Présentation", "Layout", _options(
        ("classic", "Classique", "Classic"),
        ("dashboard", "Tableau de bord", "Dashboard"),
        ("prism", "Prism (expérimental)", "Prism (experimental)"))),
    _field("theme", "layout", "choice", "Thème", "Theme", _options(
        ("dark", "Sombre", "Dark"), ("light", "Clair", "Light"))),
    _field("columns", "layout", "number", "Colonnes", "Columns", _options(
        (0, "Automatique", "Automatic"),
        *((number, str(number), str(number)) for number in range(1, 7))),
        min=0, max=6, step=1),
    _field("align", "layout", "choice", "Alignement", "Alignment", _options(
        ("left", "À gauche", "Left"), ("center", "Centré", "Center"),
        ("right", "À droite", "Right"))),
    _field("tiles", "tiles", "choice", "Style des tuiles", "Tile style", _options(
        ("cards", "Cartes", "Cards"), ("buttons", "Boutons", "Buttons"))),
    _field("focus_color", "tiles", "choice", "Couleur du focus", "Focus color", _COLORS),
    _field("tile_background", "tiles", "choice", "Fond des tuiles", "Tile background", _options(
        ("solid", "Uni", "Solid"), ("transparent", "Transparent", "Transparent"))),
    _field("tile_size", "tiles", "choice", "Taille des tuiles", "Tile size", _options(
        ("tiny", "Très petite", "Tiny"), ("small", "Petite", "Small"),
        ("medium", "Moyenne", "Medium"))),
    _field("tile_text_color", "tiles", "choice", "Couleur du texte", "Tile text color", _COLORS),
    _field("clock", "clock", "bool", "Afficher l’horloge et la date", "Show clock and date"),
    _field("clock_size", "clock", "choice", "Taille de l’horloge", "Clock size", _SIZES),
    _field("clock_color", "clock", "choice", "Couleur de l’horloge", "Clock color", _COLORS),
    _field("date_size", "clock", "choice", "Taille de la date", "Date size", _SIZES),
    _field("date_color", "clock", "choice", "Couleur de la date", "Date color", _COLORS),
    _field("weather_visible", "weather", "bool", "Afficher la météo", "Show weather"),
    _field("weather_size", "weather", "choice", "Taille de la météo", "Weather size", _SIZES),
    _field("weather_color", "weather", "choice", "Couleur de la météo", "Weather color", _COLORS),
    _field("avatar", "assistant", "bool", "Afficher l’avatar", "Show avatar"),
    _field("background", "background", "text", "Image ou vidéo de fond", "Background image or video",
           max_length=2048),
    _field("background_motion", "background", "bool", "Animer le fond", "Animate background"),
    _field("background_blur", "background", "choice", "Flou du fond", "Background blur", _options(
        ("off", "Aucun", "Off"), ("sm", "Léger", "Small"),
        ("md", "Moyen", "Medium"), ("xl", "Fort", "Strong"))),
    _field("background_dim", "background", "number", "Assombrissement du fond", "Background dimming",
           min=0, max=100, step=1),
    # Not a look but the way back to this page, asked for here: "est-ce le
    # meilleur endroit ... de mettre dans reglage". Stored on each screen
    # this page is shown on (its Advanced home_gesture), never on the
    # launcher, so the form and this dialog edit one value; see
    # appearance_store.GESTURE. The sender takes it at once.
    _field("home_gesture", "navigation", "choice", "Revenir à l’accueil", "Way home", _options(
        ("corner", "Maintenir le coin en haut à gauche", "Hold the top-left corner"),
        ("bottom_edge", "Glisser vers le haut depuis le bas", "Swipe up from the bottom"),
        ("left_edge", "Glisser vers la droite depuis la gauche", "Swipe right from the left"),
        ("right_edge", "Glisser vers la gauche depuis la droite", "Swipe left from the right"),
        ("top_edge", "Glisser vers le bas depuis le haut", "Swipe down from the top"),
        ("both", "Le coin ou le bord droit", "The corner or the right edge"))),
]

DEFAULTS = {
    "layout": "classic", "theme": "dark", "columns": 0, "align": "left",
    "tiles": "cards", "focus_color": "theme", "tile_background": "solid",
    "tile_size": "medium", "tile_text_color": "theme", "avatar": False,
    "clock": True, "clock_size": "medium", "clock_color": "theme",
    "date_size": "medium", "date_color": "theme", "weather_visible": True,
    "weather_size": "medium", "weather_color": "theme", "background": "",
    "background_motion": False, "background_blur": "off", "background_dim": 40,
    "home_gesture": "corner",
}

# Allowed values are derived from the public schema; validation and controls
# therefore cannot accidentally acquire different sets of choices.
VALS = {
    field["key"]: tuple(option["value"] for option in field["options"])
    for field in FIELDS if field["options"]
}
_BY_KEY = {field["key"]: field for field in FIELDS}


def _background_valid(value, *, from_config=False):
    """Check syntax only: never open a path or contact a remote background."""
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return False
    if value.startswith("data:image/"):
        return "," in value
    try:
        parsed = urlsplit(value)
        if parsed.scheme:
            # Accessing .port also checks malformed or out-of-range ports.
            parsed.port
            return (parsed.scheme.lower() in ("http", "https")
                    and bool(parsed.netloc) and bool(parsed.hostname)
                    and not any(char.isspace() for char in
                                (parsed.netloc if from_config else value))
                    and "\\" not in parsed.netloc)
        return not value.startswith("//")
    except ValueError:
        return False


RETIRED_LAYOUTS = frozenset(("aurora", "nexus"))

def migrate_layout(value):
    """Only legacy values are mapped; other validation remains unchanged."""
    if isinstance(value, str) and value.strip().lower() in RETIRED_LAYOUTS:
        return "prism"
    return value

def migrate_saved(values):
    if isinstance(values, dict) and "layout" in values:
        return {**values, "layout": migrate_layout(values["layout"])}
    return values

def migrate_options(options):
    """Change only retired layout keys in raw Supervisor options, never secrets."""
    count = 0
    if not isinstance(options, dict):
        return count
    shared = options.get("launcher")
    entries = options.get("launchers")
    for entry in [shared] + (entries if isinstance(entries, list) else []):
        if not isinstance(entry, dict) or "layout" not in entry:
            continue
        old = entry["layout"]
        new = migrate_layout(old)
        if old != new:
            entry["layout"] = new
            count += 1
    return count

def _validated(values, complete=False, *, from_config=False):
    if not isinstance(values, dict):
        raise ValueError("appearance must be an object")
    if any(key not in _BY_KEY for key in values):
        raise ValueError("unknown appearance setting")
    if complete and set(values) != set(_BY_KEY):
        raise ValueError("appearance defaults must include every setting")
    for key, value in values.items():
        field = _BY_KEY[key]
        kind = field["kind"]
        if kind == "bool":
            if type(value) is not bool:
                raise ValueError(f"{key} must be a boolean")
        elif kind == "number":
            if type(value) is not int or not field["min"] <= value <= field["max"]:
                raise ValueError(f"{key} must be an integer from {field['min']} to {field['max']}")
        elif kind == "choice":
            if type(value) is not str or value not in VALS[key]:
                raise ValueError(f"invalid {key}")
        elif kind == "text":
            if type(value) is not str or (not from_config and len(value) > field["max_length"]):
                raise ValueError(f"{key} must be a string of at most {field['max_length']} characters")
            if not _background_valid(value, from_config=from_config):
                raise ValueError("background must be an HTTP(S) URL or a local path")
    return dict(values)


def configured(values):
    """Normalize existing add-on configuration without abandoning its launcher.

    Supervisor's string schema predates the editor's length limit and allows
    spaces in image paths. Keep such existing sources; invalid individual
    settings fall back to their factory value. New edits remain strict.
    """
    result = dict(DEFAULTS)
    values = migrate_saved(values)
    if not isinstance(values, dict):
        return result
    for key, default in DEFAULTS.items():
        value = values.get(key, default)
        if value is None:
            continue
        try:
            kind = _BY_KEY[key]["kind"]
            if kind == "bool" and type(value) is not bool:
                text = str(value).strip().lower()
                if text not in ("true", "yes", "1", "on", "false", "no", "0", "off"):
                    continue
                value = text in ("true", "yes", "1", "on")
            elif kind == "number":
                if type(value) is bool:
                    continue
                value = int(value)
            elif kind == "choice" and isinstance(value, str):
                value = value.strip().lower()
            result[key] = _validated({key: value}, from_config=True)[key]
        except (ValueError, TypeError, OverflowError):
            continue
    return result


class Preferences:
    """Validated appearance committed before becoming visible to readers.

    A managed launcher uses the Supervisor callback as its source of truth;
    older local choices remain available only through previous(). Standalone
    launchers retain local overrides, so reset and untouched fields follow
    their configured defaults. A missing path keeps standalone changes in RAM.
    Snapshots always include every current field.
    """

    def __init__(self, defaults: dict, path=None, *, commit=None,
                 background_override=False):
        self._defaults = configured(defaults)
        self._commit = commit
        self._background_override = bool(background_override)
        self._path = os.fspath(path) if path is not None else None
        self._lock = threading.RLock()
        # Serialize commits and publication, but never make readers wait for
        # Supervisor. They keep seeing the last successfully committed view.
        self._write_lock = threading.RLock()
        self._overrides = {}
        if self._path is not None and not self.managed:
            try:
                with open(self._path, encoding="utf-8") as source:
                    self._overrides = _validated(migrate_saved(json.load(source)))
            except (OSError, UnicodeError, ValueError, TypeError):
                self._overrides = {}

    @property
    def managed(self):
        return self._commit is not None

    def previous(self):
        """Read earlier local choices for an explicit import; never apply them."""
        if not self.managed or self._path is None:
            return {}
        with self._lock:
            try:
                with open(self._path, encoding="utf-8") as source:
                    return _validated(migrate_saved(json.load(source)))
            except (OSError, UnicodeError, ValueError, TypeError):
                return {}

    def snapshot(self) -> dict:
        with self._lock:
            return {**self._defaults, **self._overrides}

    def has_override(self, key):
        with self._lock:
            if key == "background" and self._background_override:
                return True
            return key in self._overrides

    def _publish(self, result):
        """Publish only a validated view returned after a successful commit."""
        if not isinstance(result, dict) or type(result.get("background_override")) is not bool:
            raise OSError("Invalid appearance storage response")
        try:
            values = _validated(result.get("values"), complete=True, from_config=True)
        except (ValueError, TypeError) as error:
            raise OSError("Invalid appearance storage response") from error
        with self._lock:
            self._defaults = values
            self._overrides = {}
            self._background_override = result["background_override"]
            return self.snapshot()

    def _persist(self, overrides):
        if self._path is None:
            return
        directory = os.path.dirname(os.path.abspath(self._path))
        os.makedirs(directory, mode=0o700, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", delete=False,
                    dir=directory,
                    prefix=".appearance-", suffix=".tmp") as target:
                temporary = target.name
                json.dump(overrides, target, separators=(",", ":"))
                target.write("\n")
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary, self._path)
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def update(self, payload) -> dict:
        changes = _validated(payload)
        with self._write_lock:
            if changes:
                if self.managed:
                    return self._publish(self._commit(changes, reset=False))
                with self._lock:
                    overrides = {**self._overrides, **changes}
                self._persist(overrides)
                with self._lock:
                    self._overrides = overrides
            return self.snapshot()

    def reset(self) -> dict:
        with self._write_lock:
            if self.managed:
                return self._publish(self._commit({}, reset=True))
            self._persist({})
            with self._lock:
                self._overrides = {}
                return self.snapshot()


# Keep the launcher's existing appearance.OPEN_BUTTON/HTML/CSS/JS API.
if __package__:
    from .appearance_ui import OPEN_BUTTON, HTML, CSS, JS
else:
    from appearance_ui import OPEN_BUTTON, HTML, CSS, JS

