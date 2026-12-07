# SPDX-License-Identifier: MIT
"""Read-only hardware visibility diagnostic; not an authentication probe."""
import json
from pathlib import Path


def read_id(path):
    try:
        value = path.read_text(encoding="ascii").strip().lower()
        return value if len(value) == 4 and all(c in "0123456789abcdef" for c in value) else ""
    except (OSError, UnicodeError):
        return ""


def entries(path):
    try:
        return list(path.iterdir())
    except OSError:
        return []


def inspect(root=Path("/sys")):
    root = Path(root)
    usb = entries(root / "bus/usb/devices")
    candidates = 0
    for device in usb:
        vendor = read_id(device / "idVendor")
        product = read_id(device / "idProduct")
        # A family-level hint only; never claim compatibility from VID/PID.
        if vendor == "1314" and product.startswith("152"):
            candidates += 1
    return {
        "wifi_phys_visible": len(entries(root / "class/ieee80211")),
        "bluetooth_controllers_visible": sum(
            p.name.startswith("hci") and p.name[3:].isdigit()
            for p in entries(root / "class/bluetooth")
        ),
        "usb_adapter_candidates": candidates,
        "authentication": "not_checked",
        "backend": "not_implemented",
    }


if __name__ == "__main__":
    print(json.dumps(inspect(), indent=2))
