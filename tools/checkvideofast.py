#!/usr/bin/env python3
"""Check where the film capture applies and CDP slot accounting; benchmark local synthetic video."""
import os
import pathlib
import sys
import time
import statistics
import io
from unittest.mock import patch
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "components" / "portall"))
import ha_send as sender
from checkscreencast import Clock, Session, Page

watch = "https://www.youtube.com/tv#/watch?v=fixture"
normal = dict(awake=True, main=True, overlay=False, waiting=False)
assert sender.video_fast_profile(watch, 1/60, **normal)
for url in ("http://127.0.0.1:8123/launcher", "http://ha.local/lovelace",
            "https://www.youtube.com/tv#/browse", "https://youtube.com.evil/tv#/watch?v=x",
            "https://www.youtube.com/watch?v=x", "https://www.youtube.com/tv#/search"):
    assert not sender.video_fast_profile(url, 1/60, **normal), url
assert not sender.video_fast_profile(watch, 1/30, **normal)
assert not sender.video_fast_profile(watch, 0, **normal)
for key in normal:
    assert not sender.video_fast_profile(watch, 1/60, **{**normal, key: not normal[key]})
for capacity in (1, 2, 3):
    for inside in (False, True):
        clock, session = Clock(), Session(capacity, inside)
        with patch.object(sender.time, "monotonic", clock):
            cast = sender.Screencast(Page(session), 800, 1280, 90)
            for slots in (1, 2, 1, 2, 1):
                before = cast.produced
                for _ in range(40):
                    clock.tick()
                    cast.take()
                    cast.request(slots=slots)
                    session.fill()
                    assert len(cast._unacked) == session.outstanding
                    assert cast._in_flight_seen == capacity
                assert cast.produced >= before + 40
            session.moving = False
            before = cast.produced
            for _ in range(40):
                clock.tick()
                cast.take()
                cast.request()
            assert cast.produced == before
            assert cast.recaptured <= 1
print("PASS: profile isolation and 1200 slot transitions")

# A real browser with locally generated video, same composition/compare/encode
# in both modes. This is a microbenchmark, not a physical panel or YouTube.
from playwright.sync_api import sync_playwright
from PIL import Image
import numpy as np

def bench(browser, slots, pump):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    try:
        page.set_content('<body style="margin:0"><video id="video" autoplay muted playsinline style="width:1280px;height:800px"></video>')
        page.evaluate("""async () => {
          const c=document.createElement('canvas'); c.width=1280; c.height=800;
          const g=c.getContext('2d'); let n=0;
          function draw(){ n++;
            g.fillStyle='#132f54'; g.fillRect(0,0,1280,800);
            for(let i=0;i<180;i++){g.fillStyle='hsl('+((i*19+n*2)%360)+',65%,50%)';
              g.fillRect((i*53+n*7)%1280,(i*37+n*3)%800,80,65);}
            requestAnimationFrame(draw);}
          draw(); video.srcObject=c.captureStream(60); await video.play();
        }""")
        cast = sender.Screencast(page,1280,800,90)
        page.wait_for_timeout(400)
        start=time.monotonic(); previous=None; count=0; costs=[]; size=0
        while time.monotonic()-start<5:
            page.wait_for_timeout(pump)
            shot=cast.take()
            cast.request(slots=slots)
            if shot is None: continue
            t=time.monotonic()
            image=Image.open(io.BytesIO(shot)).convert("RGB")
            current=np.asarray(image)
            if previous is not None: sender.changed_rectangles(previous,current)
            buf=io.BytesIO(); image.save(buf,format="JPEG",quality=80)
            previous=current; size+=len(buf.getvalue()); count+=1
            costs.append((time.monotonic()-t)*1000)
        elapsed=time.monotonic()-start
        assert count>0 and cast._in_flight_seen<=3
        print(f"slots={slots} pump={pump}ms: {count/elapsed:.2f} fps; "
              f"processing median={statistics.median(costs):.2f}ms; {size/count/1024:.2f}KiB/image")
    finally: page.close()

with sync_playwright() as pw:
    # $CHROMIUM names a browser of one's own, as the other checks take it.
    browser=pw.chromium.launch(args=sender.BROWSER_ARGS,
                               executable_path=os.environ.get("CHROMIUM") or None)
    try:
        for slots,pump in ((1,8),(2,4),(2,4),(1,8)): bench(browser,slots,pump)
    finally: browser.close()
