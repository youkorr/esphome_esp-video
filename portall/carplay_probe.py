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
IAP2_STATES = frozenset(("idle", "waiting_hci", "bad_peer", "initializing", "searching", "not_found", "ambiguous", "connecting", "rfcomm_open", "detect_ok", "bad_reply", "failed", "timeout", "blocked", "cancelled", "registering", "discoverable", "sdp_failed", "confirm_pairing", "pairing_confirmed", "paired", "pairing_failed", "bt_authenticated"))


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
