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
