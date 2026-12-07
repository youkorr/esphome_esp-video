"""Actual listener and dashboard test (loopback fixture, no Bonjour claims)."""
import json
import ipaddress
from unittest.mock import patch
import pathlib
import re
import socket
import sys
import tempfile
import threading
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
            assert page.locator('a[href="/airplay-lab"]').count()==0
            # A discovery GET must not open a PIN prompt. A valid HAP M1
            # opens it automatically; completing SRP closes it without navigation.
            from airplay_lab.pairing import tlv_encode,tlv_decode,STATE,ERROR
            from airplay_lab.enrollment import METHOD
            sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"experiments"/"airplay"))
            from test_enrollment import Client
            with socket.create_connection(service.listener.getsockname(),timeout=3) as client_sock:
                def exchange(body):
                    client_sock.sendall(b"POST /pair-setup RTSP/1.0\r\nContent-Type: application/pairing+tlv8\r\nContent-Length: "+str(len(body)).encode()+b"\r\n\r\n"+body)
                    response=client_sock.makefile("rb",buffering=0)
                    assert b"200 OK" in response.readline()
                    headers={}
                    while True:
                        line=response.readline()
                        if line==b"\r\n":break
                        key,value=line.split(b":",1)
                        headers[key.lower()]=value.strip()
                    remaining=int(headers[b"content-length"])
                    result=b""
                    while len(result)<remaining:
                        chunk=response.read(remaining-len(result))
                        assert chunk
                        result+=chunk
                    response.close()
                    return result
                assert not page.locator("#airplay-prompt").is_visible()
                m2=exchange(tlv_encode({STATE:b"\x01",METHOD:b"\x00"}))
                assert ERROR not in tlv_decode(m2)
                expect(page.locator("#airplay-prompt")).to_be_visible(timeout=2500)
                c=Client(page.locator("#airplay-prompt-code").inner_text())
                m4=exchange(c.m3(m2))
                c.verify(exchange(c.m5(m4)))
                expect(page.locator("#airplay-prompt")).not_to_be_visible(timeout=2500)
                assert service.state()["peers"]==1
            assert page.url==url
            service.action("forget")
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
# Exercise advertised shutdown with stalled/failing Bonjour.
from airplay_lab.control import SERVICE
entered=threading.Event()
release=threading.Event()
closed=threading.Event()
class SlowBonjour:
    def __init__(self,**kwargs):
        assert kwargs["interfaces"]==["127.0.0.1"]
    def register_service(self,info):
        assert info.type==SERVICE and info.properties[b"features"]==b"0x0"
    def unregister_service(self,info):
        entered.set()
        if not release.wait(10):
            raise AssertionError("goodbye was not released")
        raise OSError("simulated multicast failure")
    def close(self):
        closed.set()
with (tempfile.TemporaryDirectory() as folder,
        patch("airplay_lab.service.select_lan",return_value=("127.0.0.1",net("127.0.0.0/8"))),
        patch("zeroconf.Zeroconf",SlowBonjour)):
    service=Receiver({"bind":"","peer":"","name":"Lab","panel":"p"},
                     pathlib.Path(folder)/"keys",port=0)
    url=launcher.start([{"name":"AirPlay (Lab)","url":PATH}],
                       layout="prism",airplay_receiver=service,port=0)
    endpoint=url.rstrip("/")+"/receiver-settings.json"
    def set_airplay(value):
        request=urllib.request.Request(endpoint,
            data=json.dumps({"airplay":value}).encode(),
            headers={"Origin":url.rstrip("/"),"Content-Type":"application/json"})
        with urllib.request.urlopen(request,timeout=2) as response:
            return json.load(response)["airplay"]["enabled"]
    try:
        assert set_airplay(True)
        addr=service.listener.getsockname()
        assert not set_airplay(False)
        assert entered.wait(2) and not closed.is_set()
        assert not service.enabled()
        with urllib.request.urlopen(url,timeout=2) as response:
            assert response.status==200
        try:
            socket.create_connection(addr,timeout=1).close()
        except OSError:
            pass
        else:
            raise AssertionError("listener still open during Bonjour cleanup")
        try:
            set_airplay(True)
        except urllib.error.HTTPError as error:
            assert error.code==500
        else:
            raise AssertionError("restart allowed before old Bonjour closed")
    finally:
        release.set()
        if service.cleanup:
            service.cleanup.join(5)
        service.stop()
    assert closed.is_set()
    assert set_airplay(True)
    assert not set_airplay(False)
    service.cleanup.join(5)
print("AirPlay Lab: touch control, TCP, local PIN, nonblocking Bonjour teardown and restart OK")


# Beta.30: only the configured TV root is eligible for a handoff.
from native_airplay import Receiver as NativeReceiver,youtube_tv_url
import time
root="https://www.youtube.com/tv"
tv_links=[{"name":"YouTube","url":root,"quality":90,"fps":60,"user_agent":"TV"}]
assert youtube_tv_url(tv_links)==root
assert youtube_tv_url(tv_links,"AbCdEf123_-")==root+"#/watch?v=AbCdEf123_-"
assert youtube_tv_url(tv_links,"x&v=notgood") is None
assert youtube_tv_url([{"url":"https://www.youtube.com.evil/tv"}]) is None
assert youtube_tv_url([{"url":"https://www.youtube.com@evil.test/tv"}]) is None
assert youtube_tv_url([{"url":root+"?redirect=evil"}]) is None
assert youtube_tv_url([{"url":root},{"url":"https://youtube.com/tv"}]) is None
receiver=NativeReceiver.__new__(NativeReceiver)
receiver.lock=threading.RLock()
receiver.handoff_busy=False
receiver.handoff_until=0
receiver.cleanup=None
with patch.object(receiver,"state",return_value={"active":True,"media":"hls","video_id":"AbCdEf123_-"}),patch.object(receiver,"stop") as stop:
    assert receiver.handoff_youtube(tv_links,True)==root+"#/watch?v=AbCdEf123_-"
    stop.assert_called_once()
assert receiver.handoff_until>time.monotonic()
receiver.handoff_until=0
with patch.object(receiver,"state",return_value={"active":True,"media":"hls"}),patch.object(receiver,"stop") as stop:
    try:
        receiver.handoff_youtube(tv_links,True)
    except ValueError:
        pass
    else:
        raise AssertionError("missing video ID should not stop HLS")
    stop.assert_not_called()
    assert receiver.handoff_youtube(tv_links)==root
    stop.assert_called_once()
with patch.object(receiver,"state",return_value={"active":True,"media":"video"}),patch.object(receiver,"stop") as stop:
    try:
        receiver.handoff_youtube(tv_links)
    except ValueError:
        pass
    else:
        raise AssertionError("mirror must never be handed off")
    stop.assert_not_called()
print("YouTube TV handoff: configured root, exact ID, missing ID, unsafe links, mirror fallback validated")


# Beta.31: exercise the actual viewer script with isolated loopback fixtures.
from native_airplay import PAGE as NATIVE_PAGE
with sync_playwright() as pw:
    browser=pw.chromium.launch(args=["--no-sandbox"])
    for mode in ("exact","missing","failed","mirror","no-binding"):
        ctx=browser.new_context()
        page=ctx.new_page()
        posts=[]
        followed=[]
        if mode!="no-binding":
            page.expose_function("__udispFollow",lambda url: followed.append(url))
        def fixture(route):
            request=route.request
            if request.url.endswith("/state"):
                route.fulfill(json={"active":True,"enabled":True,"media":"video" if mode=="mirror" else "hls","frame_ready":True,"youtube_tv":True,"youtube_video":mode!="missing","pin":""})
            elif request.url.endswith("/youtube"):
                posts.append(request.post_data_json)
                if mode=="failed":
                    route.fulfill(status=409,body="unavailable")
                else:
                    route.fulfill(json={"url":root+"#/watch?v=AbCdEf123_-"})
            elif request.url.endswith("/frame"):
                route.fulfill(status=404,body="")
            else:
                route.fulfill(content_type="text/html",body=NATIVE_PAGE)
        page.route("http://127.0.0.1:31999/**",fixture)
        page.goto("http://127.0.0.1:31999/airplay-native")
        if mode=="exact":
            page.wait_for_function("document.querySelector('#youtube').hidden")
            deadline=time.monotonic()+3
            while not followed and time.monotonic()<deadline:
                page.wait_for_timeout(50)
            assert followed==[root+"#/watch?v=AbCdEf123_-"]
        page.wait_for_timeout(1400)
        if mode in ("exact","failed"):
            assert posts==[{"require_video":True}],(mode,posts)
        else:
            assert posts==[],(mode,posts)
        ctx.close()
    browser.close()
print("YouTube TV viewer: one automatic exact transfer, no guessing, no mirror transfer, no unbound transfer, no repeated failed POST")
