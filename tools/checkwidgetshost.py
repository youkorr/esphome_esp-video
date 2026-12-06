#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Portall Widgets' Windows host, its server half, without Windows.

The shipped PortallWidgets.cs is compiled with Mono (C# 5, as the old csc on
Windows takes it) beside tools/widgetshost/HostTest.cs, and asks stand-in
servers that answer the way Unraid's GraphQL API and Proxmox's REST API do:
a good key and a refused one, an older Unraid missing a section, a Proxmox
behind its own self-signed certificate, and a certificate that changes after
the server was added.

Needs mcs and mono (apt install mono-mcs mono-devel) and openssl. The
WebView2 SDK is only referenced to compile: its version is read from
packages.config and it is fetched from nuget.org into ~/.cache/portall.
"""
import hashlib
import http.server
import json
import os
import pathlib
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOST = ROOT / "windows" / "PortallVirtualDisplay"
failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def webview2():
    import re
    version = re.search(r'id="Microsoft\.Web\.WebView2" version="([^"]+)"', (HOST / "packages.config").read_text()).group(1)
    cache = pathlib.Path.home() / ".cache" / "portall" / ("webview2-" + version)
    lib = cache / "lib" / "net462"
    if not (lib / "Microsoft.Web.WebView2.WinForms.dll").exists():
        cache.mkdir(parents=True, exist_ok=True)
        url = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{version}/microsoft.web.webview2.{version}.nupkg"
        data = urllib.request.urlopen(url, timeout=60).read()
        (cache / "pkg.nupkg").write_bytes(data)
        with zipfile.ZipFile(cache / "pkg.nupkg") as z:
            for name in ("lib/net462/Microsoft.Web.WebView2.Core.dll", "lib/net462/Microsoft.Web.WebView2.WinForms.dll"):
                z.extract(name, cache)
    return lib


# ------------------------------------------------------------- stand-ins

KEY = "unraid-good-key"
TOKEN = "root@pam!portall=1234-abcd"


def unraid_answer(query, older):
    if "vars" in query:
        return 200, {"data": {"vars": {"name": "Tower", "version": "7.2.2"}}}
    if "parityCheckStatus" in query:
        return 200, {"data": {"array": {"parityCheckStatus": {"status": "COMPLETED", "date": "2026-12-01T03:00:00Z", "errors": 0, "progress": 100, "running": False}}}}
    if "array" in query:
        return 200, {"data": {"array": {"state": "STARTED", "capacity": {"kilobytes": {"free": "1", "used": "2", "total": "3"}},
                                        "parities": [], "disks": [{"name": "disk1", "temp": 36, "size": 100, "fsSize": 90, "fsUsed": 45, "status": "DISK_OK", "isSpinning": True}],
                                        "caches": []}}}
    if "metrics" in query:
        if older:
            return 400, {"errors": [{"message": 'Cannot query field "metrics" on type "Query".'}]}
        return 200, {"data": {"metrics": {"cpu": {"percentTotal": 12.5}, "memory": {"total": 100, "used": 41, "percentTotal": 41}}}}
    if "docker" in query:
        return 200, {"data": {"docker": {"containers": [{"state": "RUNNING"}, {"state": "EXITED"}]}}}
    if "domains" in query:
        if older:
            return 400, {"errors": [{"message": 'Cannot query field "domains" on type "Vms".'}]}
        return 200, {"data": {"vms": {"domains": [{"state": "RUNNING"}]}}}
    if "domain{" in query:
        return 200, {"data": {"vms": {"domain": [{"state": "RUNNING"}, {"state": "SHUTOFF"}]}}}
    return 400, {"errors": [{"message": "unknown"}]}


class Handler(http.server.BaseHTTPRequestHandler):
    older = False
    seen = []

    def log_message(self, *args):
        pass

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        Handler.seen.append(("POST", self.path, self.headers.get("x-api-key"), body.get("query", "")))
        if self.path != "/graphql":
            return self.reply(404, {"error": "not found"})
        if self.headers.get("x-api-key") != KEY:
            return self.reply(401, {"errors": [{"message": "Unauthorized"}]})
        status, answer = unraid_answer(body.get("query", ""), Handler.older)
        self.reply(status, answer)

    def do_GET(self):
        Handler.seen.append(("GET", self.path, self.headers.get("Authorization"), ""))
        if not self.path.startswith("/api2/json/"):
            return self.reply(404, {"error": "not found"})
        if self.headers.get("Authorization") != "PVEAPIToken=" + TOKEN:
            return self.reply(401, {"data": None})
        if self.path == "/api2/json/version":
            return self.reply(200, {"data": {"version": "9.1"}})
        self.reply(200, {"data": [
            {"type": "node", "node": "pve", "status": "online", "cpu": 0.08, "maxcpu": 16, "mem": 50, "maxmem": 100, "uptime": 100},
            {"type": "qemu", "vmid": 100, "name": "homeassistant", "status": "running", "mem": 10, "node": "pve"}]})


def serve(context=None):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if context:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def certificate(directory, name):
    key, cert = directory / (name + ".key"), directory / (name + ".pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert),
                    "-days", "1", "-subj", "/CN=pve", "-addext", "subjectAltName=IP:127.0.0.1"],
                   check=True, capture_output=True)
    der = ssl.PEM_cert_to_DER_cert(cert.read_text())
    pin = ":".join("%02X" % b for b in hashlib.sha256(der).digest())
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert), str(key))
    return context, pin


def main():
    for tool in ("mcs", "mono", "openssl"):
        if not shutil.which(tool):
            print(f"{tool} is needed: apt install mono-mcs mono-devel openssl")
            return 2
    work = pathlib.Path(tempfile.mkdtemp(prefix="widgetshost-"))
    home = work / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))
    lib = webview2()
    exe = work / "HostTest.exe"
    resources = [f"-resource:{p},widgets/{p.name}" for p in sorted((HOST / "widgets").iterdir()) if p.is_file()]
    build = subprocess.run(["mcs", "-langversion:5", "-nowarn:618", "-out:" + str(exe),
                            "-r:System.dll", "-r:System.Core.dll", "-r:System.Drawing.dll", "-r:System.Windows.Forms.dll",
                            "-r:System.Security.dll", "-r:System.Web.Extensions.dll",
                            "-r:" + str(lib / "Microsoft.Web.WebView2.Core.dll"), "-r:" + str(lib / "Microsoft.Web.WebView2.WinForms.dll"),
                            *resources, str(HOST / "PortallWidgets.cs"), str(ROOT / "tools" / "widgetshost" / "HostTest.cs")],
                           capture_output=True, text=True)
    check("the host compiles as C# 5", build.returncode == 0, build.stdout + build.stderr)
    if build.returncode:
        return 1
    for name in ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"):
        shutil.copy(lib / name, work / name)

    def run(*args):
        out = subprocess.run(["mono", str(exe), *args], capture_output=True, text=True, env=env, timeout=120)
        line = out.stdout.strip().splitlines()[-1] if out.stdout.strip() else ""
        return json.loads(line) if line.startswith("{") else line or out.stderr

    check("its self-test passes: pages inside, addresses checked, a key kept by Windows' encryption", run("selftest") == "ok")

    unraid, uport = serve()
    good = run("look", "unraid", f"http://127.0.0.1:{uport}", KEY)
    raw = json.loads(good["raw"]) if good.get("raw") else {}
    check("Unraid is asked each section on its own", sorted(raw) == ["array", "docker", "metrics", "parity", "vars", "vms"], str(good))
    check("with its key in the header Unraid reads", all(s[2] == KEY for s in Handler.seen if s[0] == "POST"))
    check("its answers come back as they were", raw.get("vars", {}).get("data", {}).get("vars", {}).get("name") == "Tower"
          and raw["metrics"]["data"]["metrics"]["cpu"]["percentTotal"] == 12.5)
    bad = run("look", "unraid", f"http://127.0.0.1:{uport}", "wrong")
    check("a refused key says so in words", bad.get("raw") is None and bad.get("problem") == "clé refusée (401)", str(bad))
    Handler.older = True
    old = run("look", "unraid", f"http://127.0.0.1:{uport}", KEY)
    raw = json.loads(old["raw"]) if old.get("raw") else {}
    check("an older Unraid without a section costs that section only", "errors" in raw.get("metrics", {}) and "data" in raw.get("array", {}), str(old))
    check("and its virtual machines are asked again the older way", raw.get("vms", {}).get("data", {}).get("vms", {}).get("domain") is not None, str(raw.get("vms")))
    Handler.older = False
    missing = run("look", "unraid", f"http://127.0.0.1:{uport}/graphql/", KEY)
    check("the address is cut to scheme, host and port", missing.get("raw") is not None, str(missing))

    context, pin = certificate(work, "pve")
    pve, pport = serve(context)
    url = f"https://127.0.0.1:{pport}"
    untrusted = run("look", "proxmox", url, TOKEN)
    check("a self-signed certificate is not taken on trust", untrusted.get("problem") == "certificat non reconnu", str(untrusted))
    pinned = run("look", "proxmox", url, TOKEN, pin)
    resources = json.loads(pinned["raw"])["resources"]["data"] if pinned.get("raw") else []
    check("the certificate seen when the server was added is", len(resources) == 2, str(pinned))
    check("with the token in Proxmox's own header", any(s[2] == "PVEAPIToken=" + TOKEN for s in Handler.seen if s[0] == "GET"))
    other = run("look", "proxmox", url, TOKEN, "AA:" + pin[3:])
    check("a certificate that changed afterwards is refused, and said", other.get("problem") == "le certificat du serveur a changé depuis son ajout", str(other))
    refused = run("look", "proxmox", url, "root@pam!portall=nope", pin)
    check("a refused token says so in words", refused.get("problem") == "jeton refusé (401)", str(refused))

    added = run("add", "proxmox", url, TOKEN, "Labo")
    lines = [json.loads(x) for x in added.get("lines", [])] if isinstance(added, dict) else []
    result = [x for x in lines if x.get("t") == "server-result"]
    check("adding a server tries it and takes its certificate once", result and result[0].get("ok") and result[0].get("fingerprint", "").startswith(pin[:23]), str(result))
    servers = [x for x in lines if x.get("t") == "servers"]
    check("the pages are told the new list, without its key", servers and servers[-1]["list"][0]["name"] == "Labo"
          and TOKEN not in json.dumps(servers), str(servers[-1:]))
    data = [x for x in lines if x.get("t") == "server"]
    check("and get its first answer at once", data and data[0].get("ok") and data[0]["raw"]["resources"]["data"][0]["node"] == "pve", str(data[:1]))
    stored = json.loads(added.get("stored") or "[]") if isinstance(added, dict) else []
    check("the key is kept encrypted, never as typed", stored and stored[0]["key"] and TOKEN not in json.dumps(stored)
          and "1234-abcd" not in json.dumps(stored), str(stored))
    check("and so is the certificate's fingerprint", stored and stored[0]["pin"] == pin)
    check("no message to a page carries the key", TOKEN not in json.dumps(lines) and "1234-abcd" not in json.dumps(lines))

    wrong = run("add", "unraid", f"http://127.0.0.1:{uport}", "wrong", "Tower")
    lines = [json.loads(x) for x in wrong.get("lines", [])] if isinstance(wrong, dict) else []
    result = [x for x in lines if x.get("t") == "server-result"]
    check("a server whose key is refused is not added", result and not result[0]["ok"] and result[0]["error"] == "clé refusée (401)"
          and "Tower" not in (wrong.get("stored") or ""), str(result))
    files_checks(run, work, home)
    print("\n%d failure(s)" % len(failures) if failures else "\nall passed")
    shutil.rmtree(work, ignore_errors=True)
    return 1 if failures else 0


def files_checks(run, work, home):
    """The screens' downloads offered to the widgets: the add-on's own
    listener (portall/portall_files.py) as shipped, asked by the shipped
    WidgetAddon over the same pinned TLS and saved key as the picture."""
    sys.path.insert(0, str(ROOT / "portall"))
    import io as _io
    import portall_display as pd
    import portall_files
    from PIL import Image

    root = work / "downloads"
    (root / "salon").mkdir(parents=True)
    (root / "cuisine").mkdir()
    big = _io.BytesIO()
    Image.new("RGB", (1600, 1000), (200, 80, 30)).save(big, "JPEG", quality=90)
    (root / "salon" / "cerise.jpg").write_bytes(big.getvalue())
    png = _io.BytesIO()
    Image.new("RGB", (64, 64), (10, 120, 200)).save(png, "PNG")
    (root / "cuisine" / "ciel.png").write_bytes(png.getvalue())
    (root / "salon" / "notes.txt").write_text("pas une image")
    (root / "salon" / "film.mp4").write_bytes(b"\x00" * 64)
    (root / "salon" / "arrive.jpg.part").write_bytes(big.getvalue())
    names = [e["ref"] for e in portall_files.listing(str(root))]
    check("the add-on offers the screens' downloaded pictures and nothing else", sorted(names) == ["cuisine/ciel.png", "salon/cerise.jpg"], str(names))

    (work / "addon").mkdir()
    context, pin = pd.make_context(str(work / "addon"))
    key = os.urandom(32)
    credential = work / "addon" / "paired-pc.key"
    credential.write_bytes(key)
    import socket as _socket
    probe = _socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    portall_files.PORT = port
    stop = threading.Event()
    portall_files.start("127.0.0.1", context, credential, str(root), pd.exact, lambda ip: True, stop, lambda line: None)
    import time as _time
    _time.sleep(0.5)
    pairing = (pin + key).hex()
    gallery = run("gallery", "127.0.0.1", str(port), pairing)
    items = gallery.get("items") if isinstance(gallery, dict) else None
    check("the PC is shown them, each with a small picture", items and [i["ref"] for i in items] == names
          and all(i.get("thumb", "").startswith("data:image/jpeg;base64,") for i in items), str(gallery)[:300])
    if items:
        import base64
        thumb = Image.open(_io.BytesIO(base64.b64decode(items[0]["thumb"].split(",", 1)[1])))
        check("a small picture is small", max(thumb.size) <= 320, str(thumb.size))
    fetched = run("fetch", "127.0.0.1", str(port), pairing, "salon/cerise.jpg")
    url = fetched.get("url", "") if isinstance(fetched, dict) else ""
    files_dir = pathlib.Path(subprocess.run(["mono", str(work / "HostTest.exe"), "files"], capture_output=True, text=True,
                                            env=dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))).stdout.strip())
    kept = files_dir / url.rsplit("/", 1)[-1] if url else None
    check("one chosen is copied to the PC, the way a picture from the PC is", url.startswith("https://files.portall.example/")
          and url.endswith(".jpg") and kept is not None and kept.read_bytes() == big.getvalue(), str(fetched))
    sneaky = run("fetch", "127.0.0.1", str(port), pairing, "salon/../../addon/paired-pc.key")
    check("a name the listing never gave is not served", sneaky.get("error") == "Cette image n'est plus sur l'add-on.", str(sneaky))
    wrong = run("gallery", "127.0.0.1", str(port), (pin + os.urandom(32)).hex())
    check("a PC with another key is told to pair again", "refaites l'appairage" in (wrong.get("error") or ""), str(wrong))
    other = run("gallery", "127.0.0.1", str(port), (hashlib.sha256(b"another").digest() + key).hex())
    check("an add-on with another certificate is not believed", "certificat" in (other.get("error") or ""), str(other))
    gone = run("gallery", "127.0.0.1", "1", pairing)
    check("an add-on that does not answer on its port says what to update", "mettez-le à jour" in (gone.get("error") or ""), str(gone))
    stop.set()

    class Site(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/wall.png":
                body, kind = png.getvalue(), "image/png"
            elif self.path == "/moved":
                self.send_response(302)
                self.send_header("Location", "/wall.png")
                self.end_headers()
                return
            elif self.path == "/page":
                body, kind = b"<!doctype html><title>wallpapers</title>", "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{site.server_address[1]}"
    linked = run("link", base + "/wall.png")
    check("a picture by its link is fetched once and kept", (linked.get("url") or "").endswith(".png"), str(linked))
    check("a link that moves is followed", (run("link", base + "/moved").get("url") or "") == linked.get("url"))
    page = run("link", base + "/page")
    check("a link to a page rather than a picture says so", "pas à une image" in (page.get("error") or ""), str(page))
    check("a missing one says what the site answered", run("link", base + "/missing").get("error") == "Le site a répondu 404.")
    check("only http and https", "http://" in (run("link", "file:///etc/passwd").get("error") or ""))
    site.shutdown()


if __name__ == "__main__":
    sys.exit(main())
