#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Send a region of this computer's screen to an ESPHome portall board.

The board speaks Espressif's udisp protocol over a USB vendor interface: a
16-byte header followed by a JPEG of the whole region. Espressif ship a Windows
driver for this; the point of the script is to not need it -- pyusb works on
Linux, macOS and Windows alike.

    ./udisp_send.py --width 1024 --height 600

It waits for the board rather than failing when it is not plugged in, and goes
back to waiting if it is unplugged or reflashed, so it can be left running. To
have it start at every login on Windows, add --install-startup to the options
you want; --uninstall-startup takes it back out.

Requirements:

    pip install pyusb mss pillow libusb-package

libusb-package is what supplies the libusb library pyusb needs. On Linux and
macOS the system one is used if it is already installed, so it is optional
there; on Windows it is the easy way out of hunting for a DLL.

Access to the device:

  Linux   a udev rule, or run as root. Without it pyusb cannot claim the
          interface. Example, as /etc/udev/rules.d/99-udisp.rules:
              SUBSYSTEM=="usb", ATTR{idVendor}=="303a", ATTR{idProduct}=="4001", MODE="0666"
  macOS    libusb is enough (brew install libusb); nothing claims a vendor
          interface, so it is free to take.
  Windows  the interface needs the WinUSB driver. The board advertises
          Microsoft OS 2.0 descriptors, so Windows 8 and later bind WinUSB by
          themselves the first time it is plugged in. Zadig is only the
          fallback for when that did not happen -- and it binds the same
          WinUSB, so a board already set up with it keeps working.
"""

import argparse
import io
import os
import struct
import sys
import time

# Payload types from Espressif's udisp protocol. Only JPEG is implemented on
# the board side; the others exist in their header and are listed for context.
UDISP_TYPE_RGB565 = 0
UDISP_TYPE_RGB888 = 1
UDISP_TYPE_YUV420 = 2
UDISP_TYPE_JPG = 3
# Portall's own addition to Espressif's set: a block of PCM for the panel's
# speaker, so the sound of the page arrives with the picture of it. Home
# Assistant's own audio does not come this way -- the board has a media_player
# of its own and always did.
UDISP_TYPE_PCM = 0x10
AUDIO_RATE = 48000
AUDIO_BITS = 16
AUDIO_CHANNELS = 1
# Not a picture: the host marking the end of what it was sending. The board
# counts its payload out and says nothing, which makes an empty one a heartbeat.
UDISP_TYPE_END = 0xFF
# Not Portall's: the "SVP Relay" receiver in the P4 Launcher's Workspace app
# reads this same header, and keeps its touches to itself until the sender
# sends this one with no payload and x = 1. Read off workspace.papp's own
# relay parser (type - 3 indexes its control table; 0x21 stores x != 0 as
# "send input"). A Portall board never receives it: --relay-input only.
UDISP_TYPE_RELAY_INPUT = 0x21

# crc16, type, cmd, x, y, width, height, then a packed word holding a 10-bit
# frame id and a 22-bit payload length. Little-endian, 16 bytes, and it is
# Espressif's layout -- the firmware parses it byte for byte.
_HEADER = struct.Struct("<HBBHHHHI")

DEFAULT_VID = 0x303A
DEFAULT_PID = 0x4001


def build_header(width, height, payload_len, frame_id, x=0, y=0):
    """One rectangle's header.

    x and y default to the top left because this sender redraws the whole panel
    every time. They exist because the protocol has always carried them: a
    sender that knows what changed sends only that rectangle, and every
    rectangle of one picture shares its frame_id so the board admits or drops
    them together.
    """
    if payload_len >= 1 << 22:
        raise ValueError(
            f"payload of {payload_len} bytes does not fit the 22-bit length field"
        )
    packed = (frame_id & 0x3FF) | ((payload_len & 0x3FFFFF) << 10)
    # crc16 and cmd are unused by the board; it validates on the geometry and
    # the length instead.
    return _HEADER.pack(0, UDISP_TYPE_JPG, 0, x, y, width, height, packed)


def build_audio_header(payload_len, channels=AUDIO_CHANNELS, rate=AUDIO_RATE,
                       explicit=False):
    """One block of sound's header.

    The same sixteen bytes as a rectangle, and deliberately so: one definition
    of the wire format is worth more than a tidier one for each kind of thing
    on it. A rectangle's geometry means nothing here, so x, y, width and height
    go out as zero and the board reads only the length -- and the frame id goes
    out as zero too, because sound is not admitted or dropped in pictures.

    What follows is signed 16-bit little-endian samples at AUDIO_RATE, one
    channel. Mono because these panels have one speaker, and because it halves
    what the network carries: 96 KiB/s beside a picture that can want two
    megabytes.

    Stereo is the one exception to "the geometry goes out as zero": WIDTH
    carries the channel count, interleaved left then right, and is left at 0
    for mono, so a mono header is byte for byte what it always was. A board
    that predates this reads 0 there too and plays mono -- which is also why
    stereo must not be turned on before the board is flashed.

    HEIGHT is the sample rate, left at 0 for AUDIO_RATE for the same reason.
    A sender only sends another rate when the board asked for it (b"A" on the
    return channel), so a board that cannot read this field is never sent one.
    """
    if payload_len >= 1 << 22:
        raise ValueError(
            f"payload of {payload_len} bytes does not fit the 22-bit length field"
        )
    if channels not in (1, 2):
        raise ValueError(f"{channels} channels: a panel plays one or two")
    if not 0 < rate < 1 << 16:
        raise ValueError(f"a rate of {rate} Hz does not fit the height field")
    packed = (payload_len & 0x3FFFFF) << 10
    # explicit: Workspace's relay receiver refuses a block whose width is not
    # 1 or 2 and whose height is not 8000-48000, so both are written out.
    width = channels if channels > 1 or explicit else 0
    height = rate if rate != AUDIO_RATE or explicit else 0
    return _HEADER.pack(0, UDISP_TYPE_PCM, 0, 0, 0, width, height, packed)


UDISP_TYPE_RELAY_NOTHING = 0x00


def build_heartbeat(relay=False):
    """Sixteen bytes that say "still here" and nothing else.

    For Workspace's relay (relay=True) the type is 0 instead: its receiver
    closes the connection on any type it does not know, 0xFF among them
    ("Unsupported relay stream"), and a still page sends a heartbeat every
    few seconds -- so the link dropped and came back over and over, and the
    touches it carries were lost with it. Type 0 with no payload is a
    control message it accepts and ignores (relay.c, header_check).

    A sender that only transmits what changed is silent while nothing changes,
    and a board cannot tell that apart from a sender that has died. This is the
    protocol's end-of-frame marker carrying no payload: the board counts out
    zero bytes and carries on, so it costs one header and means only that the
    connection is alive.
    """
    kind = UDISP_TYPE_RELAY_NOTHING if relay else UDISP_TYPE_END
    return _HEADER.pack(0, kind, 0, 0, 0, 0, 0, 0)


def build_relay_input(enable=True):
    """Ask a Workspace relay receiver to send its touches back.

    Sixteen bytes, no payload. Only for --relay-input: a Portall board has no
    use for it.
    """
    return _HEADER.pack(0, UDISP_TYPE_RELAY_INPUT, 0, 1 if enable else 0,
                        0, 0, 0, 0)


def _bundled_backend():
    """The libusb that libusb-package ships, if it is installed.

    pyusb is only a wrapper: it needs a libusb shared library, and finds one on
    Linux and macOS through the system package manager. Windows has no such
    thing, so rather than sending people to copy a DLL by hand, pick up the one
    libusb-package bundles when it is available.
    """
    try:
        import libusb_package
    except ImportError:
        return None
    for name in ("get_libusb1_backend", "get_libusb1_backend_"):
        getter = getattr(libusb_package, name, None)
        if getter is not None:
            try:
                return getter()
            except Exception:  # noqa: BLE001 - any failure just means "no bundled backend"
                return None
    return None


def find_endpoint(vid, pid):
    import usb.core
    import usb.util

    backend = _bundled_backend()
    try:
        device = usb.core.find(idVendor=vid, idProduct=pid, backend=backend)
    except usb.core.NoBackendError as err:
        raise SystemExit(
            "pyusb found no libusb backend.\n"
            "  Windows  pip install libusb-package   (it bundles the DLL)\n"
            "  Linux    install libusb-1.0-0 from your package manager\n"
            "  macOS    brew install libusb"
        ) from err

    if device is None:
        return None, None

    # Linux binds nothing to a vendor interface, but be explicit rather than
    # failing on a busy interface somewhere else.
    try:
        if device.is_kernel_driver_active(0):
            device.detach_kernel_driver(0)
    except (NotImplementedError, usb.core.USBError):
        pass

    device.set_configuration()
    interface = device.get_active_configuration()[(0, 0)]
    endpoint = usb.util.find_descriptor(
        interface,
        custom_match=lambda e: (
            usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT
        ),
    )
    if endpoint is None:
        raise SystemExit("The device has no bulk OUT endpoint on its first interface")
    return device, endpoint


# What a remote's or a gamepad's button becomes in a browser.
#
# THE TABLE IS HERE AND NOT ON THE BOARD, which is the one design decision in
# this whole path: the far end of this socket is a browser, and "ArrowDown" is
# the browser's word rather than the board's. The board sends the HID usage the
# device itself reported, so this table can be corrected -- or a key added --
# by rebuilding the add-on, which happens on its own, instead of by reflashing
# every panel in the house.
#
# Keyed on (usage page, usage). Page 0x07 is HID's Keyboard/Keypad page and
# these codes are the specification's, not anybody's invention.
BROWSER_KEYS = {
    (0x07, 0x52): "ArrowUp",
    (0x07, 0x51): "ArrowDown",
    (0x07, 0x50): "ArrowLeft",
    (0x07, 0x4F): "ArrowRight",
    (0x07, 0x28): "Enter",
    (0x07, 0x29): "Escape",
    (0x07, 0x2B): "Tab",
    (0x07, 0x2C): " ",
    (0x07, 0x4B): "PageUp",
    (0x07, 0x4E): "PageDown",
}

# What a transport button does to whatever plays on the page. Page 0x0C is
# HID's Consumer page and these are its own usages (HID Usage Tables, section
# 15): a car's steering wheel and a headset arrive here through AVRCP on the
# board, a remote's media row and a Shield through HID, all as one vocabulary.
#
# NOT browser keys, and that is measured: Playwright refuses "MediaPlayPause"
# outright ("Unknown key"), so a press sent that way was an exception and
# nothing else. The names are the Media Session API's actions, which is what
# the sender asks the page's own player to do before it touches an element.
MEDIA_ACTIONS = {
    (0x0C, 0xCD): "playpause",
    (0x0C, 0xB0): "play",
    (0x0C, 0xB1): "pause",
    (0x0C, 0xB7): "stop",
    (0x0C, 0xB5): "nexttrack",
    (0x0C, 0xB6): "previoustrack",
    (0x0C, 0xB3): "seekforward",
    (0x0C, 0xB4): "seekbackward",
}


_unknown_keys = set()


def parse_messages(buffer):
    """Pull whole messages out of a byte buffer from the board.

    Two kinds travel this way, and they are told apart by their first byte:

      b"T", a contact count, then five bytes per contact -- an identifier and a
      little-endian x and y, in the panel's own pixels, already corrected by the
      touch screen's own transform. A count of zero is a release.

      b"S", then 1 if the panel is awake and 0 if it has gone to sleep. A
      sleeping panel is showing nothing to nobody, so there is no sense
      rendering or sending for it.

      b"H", then a reserved byte: the board asking to go back to this panel's
      own page. The board no longer sends it -- the portall.home action that
      did was removed, because the corner gesture is how a panel comes home
      and nobody was calling it from YAML. This half stays deliberately: a
      board is flashed by hand and this sender is fetched when the add-on's
      image is built, so the two are not updated together, and the tolerant
      end is the one to keep. It was the portall.home action, so a button,
      presence sensor can do what until now only a finger on the corner could.
      Two bytes like b"S" rather than one, because two is the shortest thing
      this parser can recognise at all.

      b"K", then a HID usage page and a usage, both little-endian: five bytes,
      one key press. A remote or a gamepad paired to the board through
      portall_bt, replayed into the page with the browser's own keyboard --
      which is the only way a panel with no keys can drive an interface built
      for arrows, YouTube's television one above all.

      b"A", then a sample rate as whole kilohertz and the rest in steps of
      50 Hz: 44100 is 44, 2. The board asking for the page's sound at the rate
      of the mixer behind its speaker, so nothing on the panel has to convert
      it. Sent once, when a sender connects.

      b"C", then 16 or 24: the colour depth the panel draws in. Sent once,
      when a sender connects. A board that never says it draws in 16, which
      is what every panel did before it could say anything else.

    A b"K" on the Consumer page whose usage is in MEDIA_ACTIONS is a
    transport button rather than a key, and comes out as ("media", action).

    Returns ("touch", contacts), ("awake", bool), ("home", True), ("key",
    name), ("media", action), ("rate", hertz) and ("depth", bits) pairs, and
    whatever tail is still short of a whole message so the caller can hand it
    back next time.
    """
    messages = []
    at = 0
    while True:
        if len(buffer) - at < 2:
            break
        kind = buffer[at]
        if kind == ord("S"):
            messages.append(("awake", bool(buffer[at + 1])))
            at += 2
            continue
        if kind == ord("H"):
            messages.append(("home", True))
            at += 2
            continue
        if kind == ord("A"):
            if len(buffer) - at < 3:
                break
            messages.append(("rate", buffer[at + 1] * 1000 + buffer[at + 2] * 50))
            at += 3
            continue
        if kind == ord("C"):
            messages.append(("depth", 24 if buffer[at + 1] == 24 else 16))
            at += 2
            continue
        # Workspace's relay receiver (P4 Launcher) sends three more, which a
        # Portall board never does: "P" a pointer (x, y little-endian, a
        # wheel step, buttons -- 7 bytes), "R" the reply to its ping (3) and
        # "X" a key as a keysym (5). Skipped whole, because skipping them a
        # byte at a time could read an x coordinate of 0x54 as a "T".
        size = {ord("P"): 7, ord("R"): 3, ord("X"): 5}.get(kind)
        if size is not None:
            if len(buffer) - at < size:
                break
            at += size
            continue
        if kind == ord("K"):
            if len(buffer) - at < 5:
                break
            page = buffer[at + 1] | (buffer[at + 2] << 8)
            usage = buffer[at + 3] | (buffer[at + 4] << 8)
            # The name is resolved here rather than by the caller, so a usage
            # this sender has never heard of is dropped at the one place that
            # knows what the table holds -- and says so once, because a button
            # that does nothing is exactly the silence this project keeps
            # having to break.
            action = MEDIA_ACTIONS.get((page, usage))
            if action is not None:
                messages.append(("media", action))
                at += 5
                continue
            name = BROWSER_KEYS.get((page, usage))
            if name is None:
                if (page, usage) not in _unknown_keys:
                    _unknown_keys.add((page, usage))
                    print(f"Key: HID usage {page:#06x}/{usage:#06x} arrived and "
                          f"this sender has no browser key for it")
            else:
                messages.append(("key", name))
            at += 5
            continue
        if kind != ord("T"):
            # Not a message boundary: skip a byte rather than reading a length
            # out of the middle of something.
            at += 1
            continue
        count = buffer[at + 1]
        end = at + 2 + count * 5
        if len(buffer) < end:
            break
        contacts = []
        for i in range(count):
            base = at + 2 + i * 5
            contacts.append(
                (
                    buffer[base],
                    buffer[base + 1] | (buffer[base + 2] << 8),
                    buffer[base + 3] | (buffer[base + 4] << 8),
                )
            )
        messages.append(("touch", contacts))
        at = end
    return messages, buffer[at:]


class _TcpEndpoint:
    """A socket dressed as the endpoint object the send loop already uses.

    It also drains the board's return channel. This sender does nothing with
    the touches -- it mirrors a desktop that already has its own pointer, and
    over the cable the same contacts arrive as HID, which every operating
    system understands by itself. Draining still matters: a socket nobody reads
    fills its window and eventually costs the board a send. read_touches() is
    where a sender that renders its own page picks them up instead.
    """

    def __init__(self, sock):
        self._sock = sock
        self._tail = b""

    def write(self, data):
        self._sock.sendall(data)

    def tcp_diagnostics(self):
        """Linux TCP_INFO snapshot; fields are optional on older kernels."""
        import socket
        import struct
        import sys

        if not sys.platform.startswith("linux") or not hasattr(socket, "TCP_INFO"):
            return ""
        try:
            info = self._sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 256)
        except OSError:
            return ""
        fields = []
        # Linux UAPI struct tcp_info, native byte order, fixed-width members.
        for name, offset, scale in (("rtt", 68, 1000), ("rttvar", 72, 1000),
                                    ("unacked", 24, 1), ("retrans_total", 100, 1),
                                    ("unsent", 144, 1), ("snd_wnd", 228, 1)):
            if len(info) >= offset + 4:
                value = struct.unpack_from("=I", info, offset)[0]
                if scale == 1000:
                    fields.append(f"{name} {value / scale:.1f} ms")
                else:
                    fields.append(f"{name} {value}")
        return ", ".join(fields)

    def read_messages(self):
        """Whatever the board has said since the last call. Never blocks.

        select() rather than MSG_DONTWAIT, which Windows does not have.
        """
        import select

        while True:
            try:
                readable, _, _ = select.select([self._sock], [], [], 0)
            except OSError:
                break
            if not readable:
                break
            try:
                chunk = self._sock.recv(4096)
            except OSError:
                break
            if not chunk:
                break
            self._tail += chunk
        messages, self._tail = parse_messages(self._tail)
        return messages

    def read_touches(self):
        """Only the contacts, for a sender with no use for the rest."""
        return [body for kind, body in self.read_messages() if kind == "touch"]

    def close(self):
        # Wake a writer still blocked in sendall before releasing the fd.
        import socket

        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._sock.close()


# The most a sender lets wait unsent in its own kernel. See connect_tcp.
UNSENT_LIMIT = 64 * 1024


def connect_tcp(host, port):
    """Wait for the board to answer, the same way the USB path waits for it."""
    import socket

    announced = False
    while True:
        try:
            sock = socket.create_connection((host, port), timeout=5)
            # Restore the 4.62.3 blocking send path; keep TCP diagnostics.
            sock.settimeout(None)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            # What may WAIT in this machine's kernel, not what may be in
            # flight. Linux grows a send buffer to megabytes when nothing
            # bounds it, and a panel that takes pictures slower than they are
            # made then shows each one seconds after it was painted: measured
            # against a fake panel draining 1200 KiB/s, 3.3 s, against 0.7 s
            # with this -- the rest is the board's own receive window -- and
            # the same throughput either way, at that rate and flat out. A
            # link that cannot keep up costs pictures instead, which the
            # writer counts as skipped. Not on Windows, which has no such
            # option. tools/checklag.py.
            if hasattr(socket, "TCP_NOTSENT_LOWAT"):
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NOTSENT_LOWAT,
                                    UNSENT_LIMIT)
                except OSError:
                    pass
            print(f"Connected to {host}:{port}")
            return _TcpEndpoint(sock)
        except OSError as err:
            if not announced:
                announced = True
                print(f"Waiting for {host}:{port} ({err})")
            time.sleep(1.0)


def try_connect_audio(host, port):
    """Opt-in second socket. A legacy panel or wrong service stays on PCM/TCP video."""
    import socket

    sock = None
    try:
        sock = socket.create_connection((host, port), timeout=2)
        hello = b"PORTALL-AUDIO/1\n"
        received = bytearray()
        while len(received) < len(hello):
            part = sock.recv(len(hello) - len(received))
            if not part:
                raise OSError("audio handshake closed")
            received.extend(part)
        if received != hello:
            raise OSError("unrecognised audio handshake")
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        # Do not hide seconds of stale PCM in a large local socket queue.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16384)
        if hasattr(socket, "TCP_NOTSENT_LOWAT"):
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NOTSENT_LOWAT, 4096)
            except OSError:
                pass
        sock.settimeout(2)
        print(f"Split audio connected to {host}:{port}", flush=True)
        return _TcpEndpoint(sock)
    except OSError as err:
        if sock is not None:
            sock.close()
        print(f"Split audio unavailable ({err}); using legacy shared TCP", flush=True)
        return None


def wait_for_endpoint(vid, pid):
    """Block until the board is there, however long that takes.

    Exiting when the board is absent means the sender has to be started after
    the board, by hand, every time -- and started again after every unplug.
    Waiting instead is what lets this run unattended from login.
    """
    announced = False
    while True:
        device, endpoint = find_endpoint(vid, pid)
        if device is not None:
            return device, endpoint
        if not announced:
            announced = True
            print(
                f"Waiting for {vid:04x}:{pid:04x}.\n"
                "  - Is the board on its OTG port, running a portall firmware?\n"
                "  - On Windows the display interface needs WinUSB. The board asks\n"
                "    for it itself, but Windows caches that answer per device\n"
                "    revision and never asks twice, so a board that enumerated\n"
                "    before it grew those descriptors stays without a driver even\n"
                "    though its drive mounts. Clear the cache, as administrator:\n"
                f"      Remove-Item -Recurse -Force 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\usbflags\\{vid:04X}{pid:04X}0201'\n"
                "    then unplug and plug it back in. Zadig, pointed at the\n"
                "    interface rather than the device, does the same by hand."
            )
        time.sleep(1.0)


STARTUP_SCRIPT_NAME = "esphome_udisp_send.vbs"


def _startup_path():
    """Where Windows looks for things to run at login, or None elsewhere."""
    if sys.platform != "win32":
        return None
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return os.path.join(
        appdata,
        "Microsoft",
        "Windows",
        "Start Menu",
        "Programs",
        "Startup",
        STARTUP_SCRIPT_NAME,
    )


def _require_startup_path():
    path = _startup_path()
    if path is None:
        raise SystemExit(
            "Starting at login is only wired up for Windows here. Elsewhere, run "
            "the same command line from a systemd user unit (Linux) or a launchd "
            "agent (macOS)."
        )
    return path


def _install_copy():
    """Put a copy of this script somewhere that will still be there at login.

    This is normally run straight off the board's own drive, and that drive only
    exists while the board is plugged in -- and not always under the same
    letter. A login task pointing at it would work until it did not, in a way
    that would look like the board being broken. Copy it to the user's own
    directory and point at the copy.
    """
    target_dir = os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "esphome-udisp"
    )
    os.makedirs(target_dir, exist_ok=True)
    target = os.path.join(target_dir, "udisp_send.py")

    source = os.path.abspath(__file__)
    if os.path.normcase(source) != os.path.normcase(target):
        with open(source, "rb") as src, open(target, "wb") as dst:
            dst.write(src.read())
    return target


def install_startup(args):
    """Run this sender at every login, without a console window.

    A one-line VBScript in the Startup folder rather than a shortcut or a
    registry key: it is the only one of the three that can start a program with
    its window hidden, and it is a text file the user can read and delete.
    """
    path = _require_startup_path()

    # pythonw.exe is the interpreter without a console; fall back to the one
    # running this if the installation has no windowed build.
    interpreter = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(interpreter):
        interpreter = sys.executable

    copied = _install_copy()
    parts = [
        interpreter,
        copied,
        "--width",
        str(args.width),
        "--height",
        str(args.height),
        "--monitor",
        str(args.monitor),
        "--fps",
        str(args.fps),
        "--quality",
        str(args.quality),
        "--rotate",
        str(args.rotate),
    ]
    # The transport the run was told to use, so a login task keeps it. Without
    # this a network sender came back at the next login looking for USB.
    if args.host:
        parts += ["--host", args.host, "--port", str(args.port)]
    else:
        parts += ["--vid", hex(args.vid), "--pid", hex(args.pid)]
    # Quote every part for the shell, then double the quotes again because the
    # whole command is about to become a VBScript string literal.
    command = " ".join(f'"{part}"' for part in parts).replace('"', '""')

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(
            "' Sends this screen to an ESPHome portall board at login.\r\n"
            "' Delete this file, or run udisp_send.py --uninstall-startup, to stop.\r\n"
            f'CreateObject("WScript.Shell").Run "{command}", 0, False\r\n'
        )
    print(f"Installed: {path}")
    print(f"Running:   {copied}")
    print("It starts at the next login, and waits for the board rather than")
    print("failing when it is not plugged in yet.")
    return 0


def uninstall_startup():
    path = _require_startup_path()
    if not os.path.exists(path):
        print(f"Nothing installed at {path}")
        return 0
    os.remove(path)
    print(f"Removed: {path}")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    # Not required=True, so --uninstall-startup does not have to be handed a
    # geometry it will not use.
    parser.add_argument(
        "--width",
        type=int,
        help="must match the width: of the portall component",
    )
    parser.add_argument(
        "--height",
        type=int,
        help="must match the height: of the portall component",
    )
    parser.add_argument(
        "--monitor", type=int, default=1, help="which monitor to capture (1 = primary)"
    )
    parser.add_argument(
        "--rotate",
        type=int,
        choices=(0, 90, 180, 270),
        default=0,
        help="rotate the image clockwise before sending, for a panel that is not "
        "mounted the right way up. 90 and 270 swap the aspect ratio, so --width "
        "and --height (and the component) have to be the rotated size",
    )
    parser.add_argument(
        "--fps", type=float, default=30.0, help="frames per second to aim for"
    )
    parser.add_argument("--quality", type=int, default=80, help="JPEG quality, 1..95")
    parser.add_argument(
        "--host",
        help="send over the network to a board listening on this address, "
        "instead of over USB. Use with the component's port: option",
    )
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument(
        "--show-touches",
        action="store_true",
        help="print the contacts the board sends back over the network. Nothing "
        "here acts on them -- this is how to see that the return channel works",
    )
    parser.add_argument("--vid", type=lambda v: int(v, 0), default=DEFAULT_VID)
    parser.add_argument("--pid", type=lambda v: int(v, 0), default=DEFAULT_PID)
    parser.add_argument(
        "--install-startup",
        action="store_true",
        help="run this sender at every login with the options given here, then "
        "exit. Windows only",
    )
    parser.add_argument(
        "--uninstall-startup",
        action="store_true",
        help="undo --install-startup and exit",
    )
    args = parser.parse_args()

    if args.uninstall_startup:
        return uninstall_startup()
    if args.width is None or args.height is None:
        parser.error("--width and --height are required")
    if args.install_startup:
        return install_startup(args)

    try:
        import mss
        from PIL import Image
    except ImportError as err:
        raise SystemExit(
            f"{err}. Install the dependencies: pip install pyusb mss pillow"
        ) from err

    # Pillow's ROTATE_n turn counter-clockwise, and moved into an enum in 9.1
    # while staying reachable from the module for compatibility. Transposing is
    # a memory shuffle where rotate() goes through the resampling machinery, so
    # take the cheap one.
    transposes = getattr(Image, "Transpose", Image)
    transpose = {
        0: None,
        90: transposes.ROTATE_270,
        180: transposes.ROTATE_180,
        270: transposes.ROTATE_90,
    }[args.rotate]

    import usb.core
    import usb.util

    interval = 1.0 / args.fps if args.fps > 0 else 0.0
    frame_id = 0

    # mss.mss() is a deprecated alias for mss.MSS(), which older versions do not
    # have.
    screenshotter = getattr(mss, "MSS", None) or mss.mss

    try:
        with screenshotter() as sct:
            monitor = sct.monitors[args.monitor]
            # Outer loop: one pass per connection. Unplugging the board, or
            # reflashing it, ends the inner loop and comes back here to wait for
            # it rather than ending the program.
            while True:
                if args.host:
                    device, endpoint = None, connect_tcp(args.host, args.port)
                else:
                    device, endpoint = wait_for_endpoint(args.vid, args.pid)
                print(
                    f"Sending {args.width}x{args.height} at up to {args.fps:g} fps to "
                    f"{args.vid:04x}:{args.pid:04x}"
                    + (f", rotated {args.rotate} degrees" if args.rotate else "")
                )

                frames = 0
                total_bytes = 0
                stats_at = time.monotonic()
                try:
                    while True:
                        started = time.monotonic()

                        shot = sct.grab(monitor)
                        image = Image.frombytes("RGB", shot.size, shot.rgb)
                        # Rotate before scaling, so a quarter turn is fitted to
                        # the panel's shape rather than to the desktop's.
                        if transpose is not None:
                            image = image.transpose(transpose)
                        # The board draws the frame as it arrives and rejects any
                        # other size, so scaling happens here.
                        if image.size != (args.width, args.height):
                            image = image.resize(
                                (args.width, args.height), Image.BILINEAR
                            )

                        buffer = io.BytesIO()
                        image.save(buffer, format="JPEG", quality=args.quality)
                        payload = buffer.getvalue()

                        endpoint.write(
                            build_header(
                                args.width, args.height, len(payload), frame_id
                            )
                            + payload
                        )
                        frame_id = (frame_id + 1) & 0x3FF

                        # Keep the return channel empty. This sender mirrors a
                        # desktop, so it has nothing to do with the contacts,
                        # but leaving them unread would eventually cost the
                        # board a send.
                        if hasattr(endpoint, "read_touches"):
                            for contacts in endpoint.read_touches():
                                if not args.show_touches:
                                    continue
                                if contacts:
                                    print(
                                        "touch "
                                        + ", ".join(
                                            f"#{i} at {x},{y}" for i, x, y in contacts
                                        )
                                    )
                                else:
                                    print("touch released")

                        frames += 1
                        total_bytes += len(payload)
                        now = time.monotonic()
                        if now - stats_at >= 5.0:
                            elapsed = now - stats_at
                            print(
                                f"{frames / elapsed:.1f} fps, {total_bytes / frames / 1024:.0f} KiB/frame, "
                                f"{total_bytes / elapsed / 1024 / 1024:.1f} MiB/s"
                            )
                            frames = 0
                            total_bytes = 0
                            stats_at = now

                        remaining = interval - (time.monotonic() - started)
                        if remaining > 0:
                            time.sleep(remaining)
                except (usb.core.USBError, OSError) as err:
                    print(f"Lost the board ({err}), waiting for it to come back")
                finally:
                    if device is not None:
                        usb.util.dispose_resources(device)
                    else:
                        endpoint.close()
    except KeyboardInterrupt:
        print("\nStopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
