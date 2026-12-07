# SPDX-License-Identifier: MIT
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"portall"))
from carplay_probe import inspect, iw_ap, Probe, panel_hardware, fresh_panel


class TestProbe(unittest.TestCase):
    def test_wireless_capability(self):
        def probe(output,code=0):
            return iw_ap(run=lambda *a,**kw:subprocess.CompletedProcess(a,code,output,""),which=lambda _: "/usr/sbin/iw")
        self.assertEqual(probe("Wiphy phy0\n\tSupported interface modes:\n\t\t * managed\n\t\t * AP\n"),"supported")
        self.assertEqual(probe("Wiphy phy0\n\tSupported interface modes:\n\t\t * managed\n\tvalid interface combinations:\n\t\t * AP\n"),"not_reported")
        self.assertEqual(probe(""),"unknown")
        self.assertEqual(probe("Wiphy phy0",1),"unknown")
        self.assertEqual(iw_ap(which=lambda _:None),"unknown")

    def test_visibility_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            for path in ("class/ieee80211/phy0","class/bluetooth/hci0","class/bluetooth/hci_bad"):
                (root/path).mkdir(parents=True)
            result=inspect(root,root,root,lambda:"supported")
            self.assertEqual(result,{"wifi_phys":1,"bluetooth_controllers":1,"wifi_ap_mode":"supported","system_bus_socket":False,"i2c_nodes_rw":0,"mfi":"unverified","backend":"not_installed"})

    def test_panel_hardware(self):
        def entity(eid, value):
            return {"entity_id": eid, "state": value}
        ids={"sensor.panel_hci","switch.panel_bluetooth","sensor.panel_speaker"}
        other=entity("sensor.other_hci","portall-hci:ready")
        states=[entity("switch.panel_bluetooth","on"),
                entity("sensor.panel_speaker","speaker connected"), other]
        self.assertEqual(panel_hardware(states,ids),{"wifi":"online","hci":"not_reported"})
        self.assertEqual(panel_hardware(states,"panel"),{"wifi":"unknown","hci":"unknown"})
        for value in ("ready","disabled","not_ready","unsupported"):
            self.assertEqual(panel_hardware(states+[entity("sensor.panel_hci","portall-hci:"+value)],ids)["hci"],value)
        self.assertEqual(panel_hardware(states+[entity("sensor.panel_hci","portall-hci:secret")],ids)["hci"],"unknown")
        self.assertEqual(panel_hardware([entity("sensor.panel_hci","unavailable"),other],ids),{"wifi":"offline","hci":"unknown"})
        self.assertEqual(panel_hardware(states+[entity("sensor.panel_hci","portall-hci:ready"),entity("sensor.panel_speaker","portall-hci:disabled")],ids)["hci"],"unknown")

    def test_iap2_report(self):
        def entity(eid, value):
            return {"entity_id": eid, "state": value}
        ids={"sensor.panel_iap2"}
        states=[entity("sensor.other","portall-iap2:detect_ok"),entity("sensor.panel_iap2","portall-iap2:searching")]
        self.assertEqual(panel_hardware(states,ids)["iap2"],"searching")
        states[1]["state"]="portall-iap2:secret"
        self.assertEqual(panel_hardware(states,ids)["iap2"],"unknown")
        states[1]["state"]="portall-iap2:detect_ok"
        self.assertEqual(panel_hardware(states,ids)["iap2"],"detect_ok")

    def test_panel_freshness(self):
        sample=(10,{"wifi":"online","hci":"ready"})
        self.assertEqual(fresh_panel(sample,40)["hci"],"ready")
        self.assertEqual(fresh_panel(sample,41)["hci"],"unknown")
        self.assertEqual(fresh_panel(None,10)["hci"],"unknown")

    def test_cache(self):
        now=[0]
        count=[0]
        def scan():
            count[0]+=1
            return {"count":count[0]}
        p=Probe(scan,lambda:now[0])
        copy=p.snapshot()
        copy["count"]=0
        self.assertEqual(p.snapshot(),{"count":1})
        now[0]=31
        self.assertEqual(p.snapshot(),{"count":2})


if __name__=="__main__":
    unittest.main()
