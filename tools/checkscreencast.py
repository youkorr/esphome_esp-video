#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
"""Keep capturing when a frame arrives inside a synchronous CDP acknowledgement.

Playwright dispatches events while CDPSession.send() waits for its response.
The browser has already accepted the acknowledgement when its replacement
frame arrives. If the sender still counts the acknowledged frame, it learns
a window larger than the browser's real window and then withholds every ACK.
The picture stops; a touch temporarily frees all slots, while media and sound
have never stopped. The browser below delivers events at that legal boundary.

    python3 tools/checkscreencast.py [--sender PATH]
    python3 tools/checkscreencast.py --browser /usr/bin/google-chrome

It also carries the case of a frame Chrome hands a NEW session after a stop
and a start: learnt as a larger window and kept, it froze every session after
it once a touch's window closed -- a video playing on, with its sound, behind
a picture that stopped, until the add-on was restarted.
"""
import argparse
import base64
import importlib.util
import pathlib
import sys
import time
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Clock:
    def __init__(self):
        self.now = 1.0

    def __call__(self):
        return self.now

    def tick(self):
        self.now += 0.04


class Session:
    def __init__(self, capacity, inside_ack):
        self.capacity = capacity
        self.inside_ack = inside_ack
        self.outstanding = 0
        self.sid = 0
        self.frames = 0
        self.acks = 0
        self.moving = True
        self.running = False
        self.handler = None
        # Chrome tags a frame with the session current when its encode ENDS
        # (ScreencastFrameEncoded reads session_id_). When carry is set, the
        # next start delivers one frame that was being encoded across it: it
        # carries the new session and was never counted in it, so its ack
        # takes the counter below zero, which Chrome allows.
        self.carry = False
        self.carried = 0

    def on(self, event, handler):
        assert event == "Page.screencastFrame"
        self.handler = handler

    def fill(self):
        while self.running and self.moving and self.outstanding < self.capacity:
            self.outstanding += 1
            self.frames += 1
            self.handler({"sessionId": self.sid,
                          "data": base64.b64encode(str(self.frames).encode()).decode()})

    def send(self, method, params=None):
        if method == "Page.startScreencast":
            self.sid += 1
            self.outstanding = 0
            self.carried = 0
            self.running = True
            if self.carry:
                self.carry = False
                self.carried = 1
                self.frames += 1
                self.handler({"sessionId": self.sid,
                              "data": base64.b64encode(str(self.frames).encode()).decode()})
            self.fill()
        elif method == "Page.stopScreencast":
            self.running = False
        elif method == "Page.screencastFrameAck":
            if params["sessionId"] == self.sid:
                assert self.outstanding > -self.carried, "an ACK for a frame already acknowledged"
                self.outstanding -= 1
                self.acks += 1
                if self.inside_ack:
                    # The event arrives before the command's response.
                    self.fill()
        elif method == "Page.captureScreenshot":
            return {"data": base64.b64encode(b"still").decode()}
        return {}


class Page:
    def __init__(self, session):
        self.session = session
        self.context = self

    def new_cdp_session(self, page):
        return self.session


def browser_check(sender, executable, check):
    """Real video/compositor/events; hold the ACK reply open for 45 ms.

    This controls event timing, not frame counts or the browser's real window.
    A canvas supplies a local video track, so no account or media download is
    needed. The page changes no visible DOM while the video is playing.
    """
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=executable, args=sender.BROWSER_ARGS)
        try:
            page = browser.new_page(viewport={"width": 480, "height": 320})
            page.set_content('<body style="margin:0"><video id="video" autoplay muted playsinline '
                             'style="width:480px;height:320px"></video>')
            page.evaluate("""async () => {
                const canvas = document.createElement('canvas');
                canvas.width = 480; canvas.height = 320;
                const ctx = canvas.getContext('2d'); let n = 0;
                function draw() {
                    ctx.fillStyle = `rgb(${n++ % 200},50,120)`;
                    ctx.fillRect(0,0,480,320);
                    requestAnimationFrame(draw);
                }
                draw(); video.srcObject = canvas.captureStream(30);
                await video.play();
            }""")
            raw = page.context.new_cdp_session(page)

            class SlowReply:
                def on(self, *args):
                    return raw.on(*args)

                def send(self, method, params=None):
                    reply = raw.send(method, params)
                    if method == "Page.screencastFrameAck":
                        # Pump real events before returning control to request().
                        page.wait_for_timeout(45)
                    return reply

            cast = sender.Screencast(Page(SlowReply()), 480, 320, 90)
            page.wait_for_timeout(150)
            start = last = time.monotonic()
            received = 0
            pictures = set()
            while time.monotonic() - start < 4:
                page.wait_for_timeout(8)
                now = time.monotonic()
                if now - last < 1 / 15:
                    continue
                shot = cast.take()
                if shot is not None:
                    received += 1
                    pictures.add(shot)
                cast.request()
                last = now
            decoded = page.evaluate("video.getVideoPlaybackQuality().totalVideoFrames")
            check("real browser: video advances without a touch", decoded >= 60,
                  f"{decoded} video frames")
            check("real browser: changing pictures keep arriving", received >= 30 and len(pictures) >= 20,
                  f"{received} pictures, {len(pictures)} different")
            check("real browser: reentrant events do not inflate the window", cast._in_flight_seen <= 3,
                  f"learnt {cast._in_flight_seen}")
        finally:
            browser.close()


def run(cast, session, clock, turns, eager=False):
    """Turns of the loop: take what came, ask for the next, let the browser paint."""
    before = cast.produced
    for _ in range(turns):
        clock.tick()
        cast.take()
        cast.request(eager=eager)
        session.fill()
    return cast.produced - before


def carried_cases(sender, check):
    """A frame carried across a restart must not freeze the sessions after it."""
    for how in ("restart", "wake"):
        clock = Clock()
        session = Session(3, False)
        with patch.object(sender.time, "monotonic", clock):
            cast = sender.Screencast(Page(session), 480, 320, 90)
            run(cast, session, clock, 30)
            session.carry = True
            cast.restart()
            session.fill()
            run(cast, session, clock, 30)
            label = f"a frame carried into a new session, then a {how}"
            check(label + ": that session's window is one larger", cast._in_flight_seen == 4,
                  f"learnt {cast._in_flight_seen}")
            # The next session has the real window of three.
            if how == "restart":
                cast.restart()
            else:
                cast.pause()
                clock.tick()
                cast.resume()
            session.fill()
            # 0.5 s of the loop: well inside the safety net's second, so this
            # is the window being learnt again, not the net.
            got = run(cast, session, clock, 12)
            check(label + ": pictures go on without a touch (4.69.0: three, then none)",
                  got >= 12, f"{got} frames in 0.5 s")
            check(label + ": the window is learnt again", cast._in_flight_seen == 3,
                  f"learnt {cast._in_flight_seen}")
            check(label + ": no safety net was needed", getattr(cast, "unstuck", 0) == 0)

    # The safety net, for whatever else makes the window look larger than it
    # is: here the browser's own limit drops from three to two mid-session.
    clock = Clock()
    session = Session(3, False)
    with patch.object(sender.time, "monotonic", clock):
        cast = sender.Screencast(Page(session), 480, 320, 90)
        run(cast, session, clock, 30)
        session.capacity = 2
        got = run(cast, session, clock, 50)   # two seconds
        check("a window that shrinks under the sender: pictures come back within a second",
              got >= 20 and getattr(cast, "unstuck", 0) >= 1,
              f"{got} frames in 2 s, {getattr(cast, 'unstuck', 0)} unstuck")
        # A still page also holds its frames and sends nothing; the net may
        # give one back, which is no stall and must not be counted as one.
        session.capacity = 3
        cast.request(eager=True)
        session.fill()
        cast.unstuck = 0
        session.moving = False
        before, shots = cast.produced, cast.recaptured
        run(cast, session, clock, 100)        # four seconds of nothing
        shots = cast.recaptured - shots
        check("a still page: no frame is made", cast.produced == before)
        check("a still page: not counted as a stall", cast.unstuck == 0, f"{cast.unstuck}")
        check("a still page: no screenshot loop", shots <= 1, f"{shots} screenshots")
        session.moving = True
        got = run(cast, session, clock, 25)
        check("a still page that moves again: pictures at once", got >= 20, f"{got} frames in 1 s")


def restart_check(sender, executable, check):
    """The real Chrome: restarts and wakes while a video plays.

    About one stop-and-start in eight, measured on Chrome 153, hands the new
    session a frame encoded across it. Thirty rounds make that near certain,
    and every round after it must keep its pictures.
    """
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=executable, args=sender.BROWSER_ARGS)
        try:
            page = browser.new_page(viewport={"width": 640, "height": 400})
            page.set_content('<body style="margin:0"><video id="video" autoplay muted playsinline '
                             'style="width:640px;height:400px"></video>')
            page.evaluate("""async () => {
                const c = document.createElement('canvas'); c.width = 640; c.height = 400;
                const x = c.getContext('2d'); let n = 0;
                (function d() { n++;
                  for (let i = 0; i < 400; i++) {
                    x.fillStyle = `rgb(${(i * n) % 255},${n % 255},${i % 255})`;
                    x.fillRect((i * 37 + n) % 640, (i * 53 + n) % 400, 20, 20);
                  }
                  requestAnimationFrame(d); })();
                video.srcObject = c.captureStream(30); await video.play(); }""")
            cast = sender.Screencast(page, 640, 400, 60)

            def loop(seconds):
                got, last = 0, 0.0
                end = time.monotonic() + seconds
                while time.monotonic() < end:
                    page.wait_for_timeout(8)
                    now = time.monotonic()
                    if cast.take() is not None:
                        got += 1
                    if now - last >= 1 / 30:
                        cast.request()
                        last = now
                return got

            loop(1.0)
            frozen, larger = [], 0
            for round_ in range(30):
                if round_ % 2:
                    cast.pause()
                    page.wait_for_timeout(200)
                    cast.resume()
                else:
                    cast.restart()
                got = loop(0.8)
                larger += cast._in_flight_seen > 3
                if got < 8:
                    frozen.append(f"round {round_}: {got}")
            check("real Chrome: every restart and wake keeps its pictures", not frozen,
                  "; ".join(frozen) or "30 rounds")
            if not larger:
                print("  note   no frame was carried into a new session in this run, "
                      "so the case above proved nothing; run it again")
            else:
                print(f"  note   {larger} round(s) ended with a window of four learnt")
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sender", type=pathlib.Path,
                        default=ROOT / "components" / "portall" / "ha_send.py")
    parser.add_argument("--browser", help="also reproduce ACK event interleaving in this Chrome/Chromium")
    args = parser.parse_args()
    sys.path.insert(0, str(args.sender.resolve().parent))
    spec = importlib.util.spec_from_file_location("sender_under_test", args.sender)
    sender = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sender)
    failures = 0

    def check(label, good, detail=""):
        nonlocal failures
        print(("  ok     " if good else "  ECHEC  ") + label + (f" ({detail})" if detail else ""))
        failures += not good

    for capacity in (1, 2, 3):
        for inside in (False, True):
            clock = Clock()
            session = Session(capacity, inside)
            with patch.object(sender.time, "monotonic", clock):
                cast = sender.Screencast(Page(session), 480, 320, 90)
                for _ in range(30):
                    clock.tick()
                    cast.take()
                    cast.request()
                    session.fill()  # events after the response, if not delivered inside it
                label = f"window {capacity}, frames {'inside' if inside else 'after'} ACK response"
                check(label + ": frames continue without touching", cast.produced >= 30,
                      f"{cast.produced} frames")
                check(label + ": the learnt window stays real", cast._in_flight_seen == capacity,
                      f"learnt {cast._in_flight_seen}")
                check(label + ": ledger matches the browser", len(cast._unacked) == session.outstanding)

                # A touch opens eager capture, then ordinary pacing takes over.
                cast.request(discard=True)
                session.fill()
                before = cast.produced
                for _ in range(10):
                    clock.tick()
                    cast.take()
                    cast.request()
                    session.fill()
                check(label + ": releasing a touch does not freeze capture",
                      cast.produced >= before + 10)

                # A still dashboard must remain still, without a screenshot loop.
                session.moving = False
                before = cast.produced
                for _ in range(30):
                    clock.tick()
                    cast.take()
                    cast.request()
                check(label + ": an idle page makes no new frames", cast.produced == before)
                check(label + ": catch-up stays bounded", cast.recaptured <= 1,
                      f"{cast.recaptured} screenshots")

                cast.pause()
                clock.tick()
                before = cast.produced
                check(label + ": sleeping stops capture", not session.running)
                session.moving = True
                cast.resume()
                for _ in range(10):
                    clock.tick()
                    cast.take()
                    cast.request()
                    session.fill()
                check(label + ": waking resumes capture", cast.produced >= before + 10)

    carried_cases(sender, check)
    if args.browser:
        browser_check(sender, args.browser, check)
        restart_check(sender, args.browser, check)
    print("all good" if not failures else f"{failures} failure(s)")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
