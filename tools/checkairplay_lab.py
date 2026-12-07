"""Actual listener and dashboard test (loopback fixture, no Bonjour claims)."""
import json
import ipaddress
from unittest.mock import patch
import pathlib
import re
import socket
import sys
import tempfile
import urllib.request
import urllib.error
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"portall"))
from airplay_lab.service import Receiver,options,PATH,PAIR,select_lan,peer_allowed
import launcher
from playwright.sync_api import sync_playwright, expect

assert options({"enabled":True,"panel":"p","bind":"127.0.0.1","peer":"127.0.0.2"}) is None
assert options({"enabled":True,"panel":"p","bind":"192.168.1.1","peer":"192.168.1.2"}) is not None
auto=options({"enabled":True,"panel":"p","name":"Portall"})
assert auto is not None and auto["bind"]==auto["peer"]==""
assert options({"enabled":True,"panel":"p","bind":"","peer":""}) is not None
ip=ipaddress.IPv4Address
net=ipaddress.IPv4Network
interfaces=[(ip("192.168.1.40"),net("192.168.1.0/24")),
            (ip("172.30.0.1"),net("172.30.0.0/24"))]
with patch("airplay_lab.service.local_networks",return_value=interfaces), \
        patch("airplay_lab.service.route_source",return_value=ip("192.168.1.40")):
    bound,lan=select_lan(auto,"192.168.1.15")
    assert bound=="192.168.1.40" and lan==net("192.168.1.0/24")
    assert peer_allowed("192.168.1.30",bound,lan)
    assert peer_allowed("192.168.1.31",bound,lan)
    assert not peer_allowed("192.168.2.31",bound,lan)
    assert not peer_allowed("100.64.0.20",bound,lan)
    assert not peer_allowed("192.168.1.255",bound,lan)
    assert not peer_allowed("192.168.1.31",bound,lan,"192.168.1.30")
    assert select_lan({**auto,"bind":"192.168.1.40"},None)==(bound,lan)
    try:
        select_lan(auto,"192.168.2.15")
    except OSError:
        pass
    else:
        raise AssertionError("off-subnet panel incorrectly accepted")
with patch("airplay_lab.service.local_networks",return_value=interfaces), \
        patch("airplay_lab.service.route_source",return_value=ip("172.30.0.1")):
    try:
        select_lan(auto,"192.168.1.15")
    except OSError:
        pass
    else:
        raise AssertionError("wrong route incorrectly accepted")
with tempfile.TemporaryDirectory() as folder:
    service=Receiver({"bind":"127.0.0.1","peer":"","name":"Lab","panel":"p"},
                     pathlib.Path(folder)/"keys",port=0,advertise=False)
    assert not service.enabled()
    url=launcher.start([{"name":"Test","url":"https://example.test/"},
                        {"name":"AirPlay (Lab)","url":PATH,"icon":"portall-airplay"}],
                       layout="prism",airplay_receiver=service,port=0)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":1280,"height":800},locale="fr-FR",has_touch=True)
            page.goto(url)
            page.locator("#appearance-open").tap()
            page.locator("#appearance-tab-receivers").tap()
            toggle=page.locator("#receiver-airplay")
            toggle.wait_for()
            assert toggle.is_enabled() and toggle.get_attribute("aria-checked")=="false"
            toggle.tap()
            page.wait_for_function("document.querySelector('#receiver-airplay')?.getAttribute('aria-checked')==='true'")
            assert service.enabled()
            assert page.locator('a[href="/airplay-lab"]').count()==1
            addr=service.listener.getsockname()
            conn=socket.create_connection(addr,timeout=2)
            conn.sendall(b"GET /info RTSP/1.0\r\nCSeq: 1\r\n\r\n")
            assert b"200 OK" in conn.recv(4096)
            conn.close()
            response=page.goto(url.rstrip("/")+PATH)
            assert response.status==200
            csp=response.headers["content-security-policy"]
            assert "'unsafe-eval'" not in csp
            expect(page.locator("#status")).to_contain_text("0 appareil(s)")
            page.locator("#open").tap()
            expect(page.locator("#pin")).to_have_text(re.compile(r"^\d{3}-\d{2}-\d{3}$"))
            assert page.locator("#pin").inner_text()==service.state()["pin"]
            page.locator("#close").tap()
            expect(page.locator("#pin")).to_have_text("—")
            assert service.state()["pin"] is None
            page.goto(url)
            page.locator("#appearance-open").tap()
            page.locator("#appearance-tab-receivers").tap()
            toggle.wait_for()
            toggle.tap()
            page.wait_for_function("document.querySelector('#receiver-airplay')?.getAttribute('aria-checked')==='false'")
            assert not service.enabled()
            assert page.locator('a[href="/airplay-lab"]').count()==0
            try:
                socket.create_connection(addr,timeout=1).close()
            except OSError:
                pass
            else:
                raise AssertionError("listener still open")
            try:
                urllib.request.urlopen(url.rstrip("/")+PAIR,timeout=2)
            except urllib.error.HTTPError as err:
                assert err.code==404
            else:
                raise AssertionError("pairing still available")
            browser.close()
    finally:
        service.stop()
print("AirPlay Lab: touch control, actual TCP listener, local PIN and teardown OK")
