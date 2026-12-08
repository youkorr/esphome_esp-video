# SPDX-License-Identifier: MIT
"""Read-only CarPlay prerequisites, no radio changes or authentication claims."""
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import threading
import time


def entries(path):
    try:
        return list(path.iterdir())
    except OSError:
        return []


def socket_present(path):
    try:
        return stat.S_ISSOCK(path.stat().st_mode)
    except OSError:
        return False


def iw_ap(run=subprocess.run, which=shutil.which):
    binary=which("iw")
    if not binary:
        return "unknown"
    try:
        result=run([binary,"phy"],capture_output=True,text=True,errors="replace",
                   timeout=2,check=False,env={**os.environ,"LC_ALL":"C"})
    except (OSError,subprocess.SubprocessError):
        return "unknown"
    if result.returncode or not re.search(r"^Wiphy ",result.stdout,re.M):
        return "unknown"
    # Count AP mode only in Supported interface modes, not combinations
    # or existing interfaces. Capability is not permission or AP readiness.
    in_modes=False
    known=False
    for line in result.stdout.splitlines():
        stripped=line.strip()
        if stripped=="Supported interface modes:":
            in_modes=True
            known=True
            continue
        if in_modes:
            if not stripped.startswith("*"):
                in_modes=False
            elif stripped=="* AP":
                return "supported"
    return "not_reported" if known else "unknown"


def inspect(sysroot=Path("/sys"),devroot=Path("/dev"),runroot=Path("/run"),ap_probe=iw_ap):
    sysroot,devroot,runroot=map(Path,(sysroot,devroot,runroot))
    wifi=len(entries(sysroot/"class/ieee80211"))
    bt=sum(bool(re.fullmatch(r"hci[0-9]+",p.name))
           for p in entries(sysroot/"class/bluetooth"))
    i2c=0
    for node in entries(devroot):
        if not re.fullmatch(r"i2c-[0-9]+",node.name):
            continue
        try:
            if stat.S_ISCHR(node.stat().st_mode) and os.access(node,os.R_OK|os.W_OK):
                i2c+=1
        except OSError:
            pass
    return {"wifi_phys":wifi,"bluetooth_controllers":bt,
            "wifi_ap_mode":ap_probe(),"system_bus_socket":socket_present(runroot/"dbus/system_bus_socket"),
            "i2c_nodes_rw":i2c,"mfi":"unverified","backend":"not_installed"}


HCI_STATES = frozenset(("ready", "not_ready", "disabled", "unsupported"))
IAP2_STATES = frozenset(("idle", "waiting_hci", "bad_peer", "initializing", "searching", "not_found", "ambiguous", "connecting", "rfcomm_open", "detect_ok", "bad_reply", "failed", "timeout", "blocked", "cancelled", "registering", "discoverable", "sdp_failed", "confirm_pairing", "pairing_confirmed", "paired", "pairing_failed", "bt_authenticated", "link_sync", "link_ready", "auth_required", "control_seen", "link_timeout", "control_timeout", "link_bad_frame", "link_reset", "link_unsupported", "link_closed"))


def panel_hardware(states, entity_ids):
    """Observe only a verified ESPHome config entry, not a guessed prefix.

    The explicit marker comes from Portall's optional controller text sensor.
    A remembered speaker, an enabled switch, or a peer's name is not proof of
    a working USB transport. Never return addresses, credentials or raw states.
    """
    if not isinstance(entity_ids, set):
        return {"wifi": "unknown", "hci": "unknown"}
    mine = [s for s in states if s.get("entity_id") in entity_ids]
    if not mine:
        return {"wifi": "unknown", "hci": "unknown"}
    online = any(s.get("state") not in (None, "unknown", "unavailable") for s in mine)
    if not online:
        return {"wifi": "offline", "hci": "unknown"}
    reports = [s["state"].partition(":")[2] for s in mine
               if str(s.get("entity_id", "")).startswith("sensor.")
               and isinstance(s.get("state"), str)
               and s["state"].startswith("portall-hci:")]
    hci = ("not_reported" if not reports else reports[0]
           if len(reports) == 1 and reports[0] in HCI_STATES else "unknown")
    iap2 = [s["state"].partition(":")[2] for s in mine
            if str(s.get("entity_id", "")).startswith("sensor.")
            and isinstance(s.get("state"), str)
            and s["state"].startswith("portall-iap2:")]
    result = {"wifi": "online", "hci": hci}
    if iap2:
        result["iap2"] = iap2[0] if len(iap2) == 1 and iap2[0] in IAP2_STATES else "unknown"
    return result


def fresh_panel(sample, now):
    """A stopped HA poller cannot leave a green hardware status forever."""
    if sample is None or not 0 <= now - sample[0] <= 30:
        return {"wifi": "unknown", "hci": "unknown"}
    return dict(sample[1])


class Probe:
    """Rate-limit read-only diagnostics independent of the receiver settings lock."""
    def __init__(self,inspect_fn=inspect,clock=time.monotonic):
        self.inspect_fn=inspect_fn
        self.clock=clock
        self.lock=threading.Lock()
        self.result=None
        self.expires=0

    def snapshot(self):
        with self.lock:
            if self.result is None or self.clock()>=self.expires:
                self.result=self.inspect_fn()
                self.expires=self.clock()+30
            return dict(self.result)


# Resolve controls only inside the verified ESPHome config entry.
_CONTROL_NAMES = {
    "code": ("sensor", ("carplay_pairing_code",)),
    "confirm": ("text", ("confirm_carplay_pairing_code",)),
    "discover": ("button", ("discover_carplay_fixture", "discover_carplay", "carplay_discover")),
    "stop": ("button", ("stop_carplay_iap2_test", "stop_iap2_fixture", "stop_carplay")),
    "forget": ("button", ("forget_last_carplay_peer", "forget_carplay_device")),
}

def pairing_controls(states, entity_ids, now):
    from datetime import datetime
    if not isinstance(entity_ids, set):
        return {"available": False, "stage": "unknown", "code": "", "actions": []}, {}
    mine = [s for s in states if s.get("entity_id") in entity_ids]
    hardware = panel_hardware(mine, entity_ids)
    stage = hardware.get("iap2", "unknown")
    selected = {}
    for key, (domain, suffixes) in _CONTROL_NAMES.items():
        matches = []
        for state in mine:
            entity = state.get("entity_id", "")
            d, _, name = entity.partition(".")
            if d == domain and any(name == suffix or name.endswith("_" + suffix)
                                    for suffix in suffixes):
                matches.append(state)
        if len(matches) == 1 and matches[0].get("state") not in ("unavailable", None):
            selected[key] = matches[0]

    def fresh(state):
        try:
            stamp = datetime.fromisoformat(state["last_changed"].replace("Z", "+00:00")).timestamp()
            return 0 <= now - stamp < 25
        except (KeyError, ValueError, TypeError, AttributeError, OSError):
            return False

    markers = [state for state in mine if state.get("state") == "portall-iap2:confirm_pairing"
               and state["entity_id"].startswith("sensor.")]
    code = selected.get("code", {}).get("state", "")
    ready = hardware.get("wifi") == "online" and stage != "unknown"
    if (not ready or stage != "confirm_pairing" or len(markers) != 1
            or not fresh(markers[0]) or "code" not in selected
            or not fresh(selected["code"]) or not isinstance(code, str)
            or not re.fullmatch(r"[0-9]{6}", code) or "confirm" not in selected):
        code = ""
    idle = stage in ("idle", "cancelled", "timeout", "failed", "sdp_failed",
                     "pairing_failed", "detect_ok", "bad_reply", "not_found",
                     "ambiguous", "bad_peer", "waiting_hci", "auth_required", "control_seen",
                     "link_timeout", "control_timeout", "link_bad_frame", "link_reset", "link_unsupported", "link_closed")
    actions = []
    if ready:
        if idle and hardware.get("hci") == "ready" and "discover" in selected:
            actions.append("discover")
        if not idle and "stop" in selected:
            actions.append("stop")
        if idle and "forget" in selected:
            actions.append("forget")
        if code:
            actions.append("confirm")
    return {"available": ready, "stage": stage, "code": code, "actions": actions}, {
        key: selected[key]["entity_id"] for key in actions
    }


def pairing_action(snapshot, entities, payload):
    if not isinstance(payload, dict):
        raise ValueError("Invalid CarPlay action")
    action = payload.get("action")
    if not isinstance(action, str) or action not in entities or action not in snapshot["actions"]:
        raise ValueError("CarPlay action unavailable")
    entity = entities[action]
    if action == "confirm":
        code = payload.get("code")
        if (set(payload) != {"action", "code"} or not isinstance(code, str)
                or not re.fullmatch(r"[0-9]{6}", code) or code != snapshot["code"]):
            raise ValueError("CarPlay code mismatch or expired")
        return "/api/services/text/set_value", {"entity_id": entity, "value": code}
    if set(payload) != {"action"}:
        raise ValueError("Invalid CarPlay action")
    return "/api/services/button/press", {"entity_id": entity}
