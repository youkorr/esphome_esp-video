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
