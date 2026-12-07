#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe real AirPlay/RAOP DNS-SD advertisements from a LAN workstation.

Does not start a receiver, pair, send RTSP requests or access protected media.
Displays only public service names, resolved IPv4 endpoints and capability
metadata. No phone IP or Home Assistant IP required.
"""
import argparse
import ipaddress
import threading
import time

TYPES=("_airplay._tcp.local.","_raop._tcp.local.")
FIELDS=(b"features",b"ft",b"model",b"am",b"srcvers",b"protovers",b"cn",b"tp")

def summary(info):
    if info is None:
        return None
    addresses=sorted(str(ipaddress.IPv4Address(a)) for a in info.addresses if len(a)==4)
    properties={key.decode():info.properties[key].decode("utf-8","replace")
                for key in FIELDS if info.properties.get(key) is not None}
    return addresses,info.port,properties

class Listener:
    def __init__(self):
        self.lock=threading.Lock()
        self.services=set()
    def add_service(self,zc,kind,name):
        with self.lock:
            self.services.add((kind,name))
    update_service=add_service
    def remove_service(self,zc,kind,name):
        with self.lock:
            self.services.discard((kind,name))

def browse(seconds):
    from zeroconf import Zeroconf,ServiceBrowser,IPVersion
    listener=Listener()
    zc=Zeroconf(ip_version=IPVersion.V4Only)
    browsers=[]
    try:
        for kind in TYPES:
            browsers.append(ServiceBrowser(zc,kind,listener))
        time.sleep(seconds)
        with listener.lock:
            services=sorted(listener.services)
        return [(kind,name,summary(zc.get_service_info(kind,name,timeout=1500)))
                for kind,name in services]
    finally:
        for browser in browsers:
            browser.cancel()
        zc.close()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds",type=int,default=10)
    parser.add_argument("--name",default="Portall",help="receiver name substring")
    args=parser.parse_args()
    if not 1<=args.seconds<=60:
        parser.error("--seconds must be 1..60")
    rows=browse(args.seconds)
    target=args.name.casefold()
    seen=set()
    for kind,name,details in rows:
        print(kind,name,details if details is not None else "unresolved")
        if target in name.casefold() and details is not None and details[0]:
            seen.add(kind)
    if not rows:
        print("No services: check workstation LAN, multicast and firewall.")
    for kind in TYPES:
        print(args.name,kind,": resolved" if kind in seen else ": not resolved")
    print("DNS-SD visibility does not prove that iOS supports the receiver.")
    return 0 if TYPES[0] in seen else 1

if __name__=="__main__":
    raise SystemExit(main())
