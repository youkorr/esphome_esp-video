# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""The pictures downloaded on the screens, for the paired PC's widgets.

Portall Widgets on the PC can take a page's background from what was
downloaded on a panel -- the same files the Files tile shows and a launcher
wallpaper can be. Only the PC paired with Portall Display reaches them: TLS
with the same certificate and the same saved key as the picture's own
connection (7251), on a listener of its own, because a picture stream holds
that one for as long as it runs.

PF01R + key(32)  ->  1 byte, 1 if the key is the saved one
then any number of requests, one byte each:
  L                    ->  !I length + JSON: the pictures, newest first
  T + !H length + ref  ->  !I length + a small JPEG of it (0: none)
  G + !H length + ref  ->  !I length + the file itself (0: none)

A ref is only ever one the listing gave: nothing is joined to a path that the
listing did not make.
"""
import hmac
import io
import json
import socket
import struct
import threading

import files

PORT = 7253
MAGIC = b"PF01R"
LISTED = 120
THUMB = (320, 320)
MAX_FILE = 50 * 1024 * 1024
IDLE_S = 30


def pictures(root):
    """What the PC may choose from: the screens' downloaded images."""
    return [entry for entry in files.entries(root) if entry["kind"] == "image"][:LISTED]


def listing(root):
    return [{"ref": e["ref"], "name": e["name"], "screen": e["screen"],
             "size": e["size"], "when": int(e["when"])} for e in pictures(root)]


def find(root, ref):
    for entry in pictures(root):
        if entry["ref"] == ref:
            return entry
    return None


_thumbs = {}
_thumbs_lock = threading.Lock()


def thumbnail(entry):
    """A small JPEG of a listed picture, or b"" when it cannot be read."""
    key = (entry["path"], entry["size"], entry["when"])
    with _thumbs_lock:
        if key in _thumbs:
            return _thumbs[key]
    try:
        from PIL import Image, ImageOps
        with Image.open(entry["path"]) as image:
            image.draft("RGB", (THUMB[0] * 2, THUMB[1] * 2))
            image = ImageOps.exif_transpose(image)
            image.thumbnail(THUMB)
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=75)
            data = out.getvalue()
    except Exception:  # noqa: BLE001 - a picture Pillow cannot open has no thumbnail
        data = b""
    with _thumbs_lock:
        if len(_thumbs) > 2 * LISTED:
            _thumbs.clear()
        _thumbs[key] = data
    return data


def whole(entry):
    if entry["size"] > MAX_FILE:
        return b""
    try:
        with open(entry["path"], "rb") as stream:
            data = stream.read(MAX_FILE + 1)
    except OSError:
        return b""
    return data if len(data) <= MAX_FILE else b""


def serve(conn, credential_file, root, exact):
    """One paired PC's requests, until it hangs up or goes quiet."""
    if exact(conn, 5) != MAGIC:
        return False
    supplied = exact(conn, 32)
    try:
        stored = credential_file.read_bytes()
    except OSError:
        stored = b""
    ok = len(stored) == 32 and hmac.compare_digest(stored, supplied)
    conn.sendall(b"\x01" if ok else b"\x00")
    if not ok:
        return False
    while True:
        try:
            kind = exact(conn, 1, IDLE_S)
        except (EOFError, socket.timeout, OSError):
            return True
        if kind == b"L":
            body = json.dumps(listing(root)).encode("utf-8")
        elif kind in (b"T", b"G"):
            size = struct.unpack("!H", exact(conn, 2))[0]
            if not 0 < size <= 1024:
                return True
            ref = exact(conn, size).decode("utf-8", "replace")
            entry = find(root, ref)
            body = b"" if entry is None else thumbnail(entry) if kind == b"T" else whole(entry)
        else:
            return True
        conn.sendall(struct.pack("!I", len(body)) + body)


def start(address, context, credential_file, root, exact, lan_ipv4, stop, log):
    """A listener of its own; nothing here can stop the picture."""
    def run():
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind((address, PORT))
                server.listen(2)
                server.settimeout(0.5)
                log(f"Portall Widgets: the screens' downloaded pictures at {address}:{PORT}, for the paired PC")
                while not stop.is_set():
                    try:
                        raw, peer = server.accept()
                    except socket.timeout:
                        continue
                    with raw:
                        if not lan_ipv4(peer[0]):
                            continue
                        try:
                            raw.settimeout(5)
                            with context.wrap_socket(raw, server_side=True) as conn:
                                serve(conn, credential_file, root, exact)
                        except (OSError, EOFError, ValueError):
                            pass
        except OSError as error:
            log(f"Portall Widgets: the downloaded pictures are unavailable: {error}")
    threading.Thread(target=run, name="portall-files", daemon=True).start()
