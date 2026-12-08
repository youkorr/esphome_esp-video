# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path

from preflight import inspect
from session import Session, MAX_FRAME, MAX_TOUCH


class LabTests(unittest.TestCase):
    def test_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(inspect(root)["usb_adapter_candidates"], 0)
            for path in ("class/ieee80211/phy0", "class/bluetooth/hci0",
                         "class/bluetooth/not-a-controller", "bus/usb/devices/1-1"):
                (root / path).mkdir(parents=True)
            device = root / "bus/usb/devices/1-1"
            (device / "idVendor").write_text("1314\n")
            (device / "idProduct").write_text("1521\n")
            self.assertEqual(inspect(root), {
                "wifi_phys_visible": 1, "bluetooth_controllers_visible": 1,
                "usb_adapter_candidates": 1, "authentication": "not_checked",
                "backend": "not_implemented"})

    def test_frame_and_generation(self):
        now = [0]
        s = Session(clock=lambda: now[0])
        g = s.start_simulator()
        a = b"\xff\xd8a\xff\xd9"
        b = b"\xff\xd8b\xff\xd9"
        self.assertFalse(s.state()["apple_authenticated"])
        self.assertFalse(s.publish(g, b"wrong"))
        self.assertFalse(s.publish(g, b"\xff\xd8"+b"x"*MAX_FRAME+b"\xff\xd9"))
        self.assertTrue(s.publish(g, a))
        self.assertTrue(s.publish(g, b))
        self.assertEqual(s.latest(g), b)
        now[0] = 2
        self.assertIsNone(s.latest(g))
        newer = s.start_simulator()
        self.assertFalse(s.publish(g, a))
        self.assertFalse(s.stop(g))
        self.assertTrue(s.publish(newer, a))
        self.assertTrue(s.stop(newer))
        self.assertIsNone(s.latest(newer))

    def test_touch(self):
        s = Session()
        g = s.start_simulator()
        for bad in (float("nan"), float("inf"), -0.01, 1.01, True, "0.5"):
            self.assertFalse(s.touch(g, "down", bad, 0.5))
        self.assertFalse(s.touch(g, "move", 0.5, 0.5))
        self.assertTrue(s.touch(g, "down", 0, 0))
        self.assertFalse(s.touch(g, "down", 0, 0))
        self.assertTrue(s.touch(g, "move", 0.1, 0.2))
        self.assertTrue(s.touch(g, "move", 0.3, 0.4))
        self.assertTrue(s.touch(g, "up", 1, 1))
        self.assertEqual(s.take_touch(g), [
            ("down", 0., 0.), ("move", .3, .4), ("up", 1., 1.)])
        for _ in range(MAX_TOUCH // 2):
            self.assertTrue(s.touch(g, "down", 0, 0))
            self.assertTrue(s.touch(g, "up", 0, 0))
        self.assertFalse(s.touch(g, "down", 0, 0))
        self.assertEqual(s.take_touch(g), [("cancel", 0., 0.)])
        self.assertTrue(s.touch(g, "down", 0, 0))
        s.stop(g)
        self.assertEqual(s.take_touch(g), [])
        newer = s.start_simulator()
        self.assertFalse(s.touch(g, "down", 0, 0))
        self.assertEqual(s.take_touch(newer), [])


if __name__ == "__main__":
    unittest.main()


class DashboardPairingTests(unittest.TestCase):
    def test_selected_panel_and_fresh_code(self):
        import sys
        from datetime import datetime, timezone
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "portall"))
        from carplay_probe import pairing_controls, pairing_action
        now = 1760000000
        stamp = datetime.fromtimestamp(now - 1, timezone.utc).isoformat()
        def state(entity, value):
            return {"entity_id": entity, "state": value, "last_changed": stamp}
        states = [
            state("sensor.panel_status", "portall-iap2:confirm_pairing"),
            state("sensor.panel_hci", "portall-hci:ready"),
            state("sensor.panel_carplay_pairing_code", "012345"),
            state("text.panel_confirm_carplay_pairing_code", ""),
            state("button.panel_stop_carplay", "unknown"),
            state("button.panel_discover_carplay", "unknown"),
            state("button.panel_forget_carplay_device", "unknown"),
        ]
        ids = {state["entity_id"] for state in states}
        states.append(state("text.other_confirm_carplay_pairing_code", ""))
        snap, actions = pairing_controls(states, ids, now)
        self.assertEqual(snap["code"], "012345")
        self.assertEqual(set(actions), {"confirm", "stop"})
        self.assertEqual(pairing_action(snap, actions, {"action":"confirm","code":"012345"}),
                         ("/api/services/text/set_value", {"entity_id":"text.panel_confirm_carplay_pairing_code","value":"012345"}))
        for payload in ({"action":"confirm","code":"12345"}, {"action":"confirm","code":"999999"},
                        {"action":"discover"}, {"action":"confirm","code":"012345","entity_id":"text.other"}):
            with self.assertRaises(ValueError):
                pairing_action(snap, actions, payload)
        self.assertEqual(pairing_controls(states, ids, now+25)[0]["code"], "")
        self.assertFalse(pairing_controls(states, "panel", now)[0]["available"])
        ids.add("text.other_confirm_carplay_pairing_code")
        self.assertEqual(pairing_controls(states, ids, now)[0]["code"], "")
