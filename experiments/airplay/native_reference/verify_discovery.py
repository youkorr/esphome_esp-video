"""Independent DNS-SD client: require resolved AirPlay and RAOP on the peer LAN."""
import argparse
import ipaddress
import threading
import time
from zeroconf import IPVersion, ServiceBrowser, Zeroconf

KINDS=("_airplay._tcp.local.","_raop._tcp.local.")

class Listener:
    def __init__(self):
        self.lock=threading.Lock()
        self.seen=set()
    def add_service(self,zc,kind,name):
        with self.lock:
            self.seen.add((kind,name))
    update_service=add_service
    def remove_service(self,zc,kind,name):
        with self.lock:
            self.seen.discard((kind,name))
    def snapshot(self):
        with self.lock:
            return set(self.seen)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--name",default="Portall-reference")
    parser.add_argument("--address",required=True)
    args=parser.parse_args()
    expected=ipaddress.IPv4Address(args.address).packed
    listener=Listener()
    zc=Zeroconf(ip_version=IPVersion.V4Only)
    browsers=[]
    resolved=set()
    try:
        for kind in KINDS:
            browsers.append(ServiceBrowser(zc,kind,listener))
        deadline=time.monotonic()+35
        while time.monotonic()<deadline and resolved!=set(KINDS):
            for kind,name in listener.snapshot():
                label=name.removesuffix("."+kind)
                if kind==KINDS[1]:
                    label=label.partition("@")[2]
                if label!=args.name or kind in resolved:
                    continue
                info=zc.get_service_info(kind,name,timeout=1000)
                if info and expected in info.addresses and info.port in range(35000,35003):
                    # Confirm actual receiver TXT data, not just a PTR record.
                    props=info.properties
                    if kind==KINDS[0] and not props.get(b"features"):
                        continue
                    if kind==KINDS[1] and not props.get(b"cn"):
                        continue
                    resolved.add(kind)
                    print("Resolved",kind,"on expected receiver and port",info.port,flush=True)
            time.sleep(.25)
        missing=set(KINDS)-resolved
        if missing:
            print("Missing or unresolved:",sorted(missing),flush=True)
            print("Discovered service names:",sorted(listener.snapshot()),flush=True)
            return 1
        return 0
    finally:
        for browser in browsers:
            browser.cancel()
        zc.close()

if __name__=="__main__":
    raise SystemExit(main())
