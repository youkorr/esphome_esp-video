# SPDX-License-Identifier: MIT
"""Per-launcher receiver switches, separate from appearance/reset.

The HA master configuration remains authoritative for provisioning a receiver.
Switching a provisioned Windows receiver off clears the viewer and prevents
new frames/touches. It does not shut down the authenticated TCP listener.
AirPlay stays unavailable until a genuine authenticated backend is installed.
"""
import json
import os
import tempfile
import threading

PATH = "/receiver-settings.json"


class Settings:
    def __init__(self, bridge, path=None):
        self.bridge = bridge
        self.path = os.fspath(path) if path else None
        self.lock = threading.RLock()
        self.enabled = bridge is not None
        if self.path and bridge is not None:
            try:
                with open(self.path, encoding="utf-8") as handle:
                    data = json.loads(handle.read(1025))
                if (not isinstance(data, dict) or set(data) != {"secondary_display"}
                        or type(data["secondary_display"]) is not bool):
                    raise ValueError("invalid receiver preferences")
                self.enabled = data["secondary_display"]
            except FileNotFoundError:
                pass  # Existing installations retain their enabled state.
            except (OSError, ValueError, UnicodeError):
                self.enabled = False  # Corrupt/unreadable file fails closed.
        if bridge is not None:
            bridge.set_enabled(self.enabled)

    def snapshot(self):
        with self.lock:
            return {"secondary_display": {"available": self.bridge is not None,
                                          "enabled": self.enabled},
                    "airplay": {"available": False, "enabled": False}}

    def _save(self, enabled):
        if self.path is None:
            return
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, mode=0o700, exist_ok=True)
        name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                             dir=directory, delete=False) as handle:
                name = handle.name
                json.dump({"secondary_display": enabled}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name, self.path)
        finally:
            if name is not None and os.path.exists(name):
                os.unlink(name)

    def update(self, payload):
        if (not isinstance(payload, dict) or set(payload) != {"secondary_display"}
                or type(payload["secondary_display"]) is not bool):
            raise ValueError("invalid or unavailable receiver setting")
        with self.lock:
            if self.bridge is None:
                raise ValueError("receiver not provisioned for this launcher")
            enabled = payload["secondary_display"]
            self._save(enabled)
            self.bridge.set_enabled(enabled)
            self.enabled = enabled
            return self.snapshot()

    def visible_links(self, links, secondary_path):
        with self.lock:
            if self.enabled and self.bridge is not None:
                return list(links)
            return [link for link in links if not isinstance(link, dict)
                    or link.get("url") != secondary_path]
