#!/usr/bin/env python3
"""Video rate feedback: actual JPEG sizes, simulated timing/pressure, no hardware claims."""
import io
import pathlib
import statistics
import sys
from PIL import Image
import numpy as np
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "components" / "portall"))
from ha_send import RateControl, video_fast_profile

R = 4123
I = 1 / 60
WANTED = 90
rc = RateControl(R)
rc.quality(WANTED)
rc.note(R * 1024 * I * 2, I, I, WANTED, now=0)
ordinary = rc.current
assert ordinary == 75
rc.set_video(True, 0.01)
assert rc.video and rc.quality(WANTED) == WANTED
rc.note(400 * 1024, I, I, WANTED, now=0.01)
debt = rc._credit(0.01)
assert debt < 0
rc.set_video(False, 0.01)
assert rc._credit(0.01) == debt and rc.quality(WANTED) == ordinary
rc.set_video(True, 0.01)
assert rc._credit(0.01) == debt
assert not rc.allows(0.01)
rc.set_video(False, 0.01)
off = RateControl(0)
off.set_video(True, 0)
assert off.video is None and off.quality(90) == 90

rc = RateControl(R)
rc.set_video(True, 0)
for n in range(1000):
    t = n * 0.005
    rc.observe_video(t, False, True)
assert rc.video.rate == R * 1024 * 0.75
for n in range(1000, 5000):
    rc.observe_video(n * 0.005, True, False)
assert abs(rc.video.rate - R * 1024) < 1e-6
assert rc.video.rate <= rc.rate

rc = RateControl(R)
rc.set_video(True, 0)
for n in range(600):
    t = n * I
    q = rc.quality(90)
    rc.note(200 * 1024, I, I, 90, now=t)
    assert 45 <= rc.current <= 90 and q - rc.current <= 4
assert rc.current == 45 and rc.video_interval(I) > I
rc.quality(35)
rc.note(200 * 1024, I, I, 35, now=11)
assert rc.current == 35
print("PASS: disabled profile, preserved debt, quality floor, pressure and recovery")

# Actual Pillow JPEG lengths at 1280x800. Fixed seeded fixtures with different
# spatial complexity; every quality is encoded once, then used for replay.
rng = np.random.default_rng(467)
yy, xx = np.indices((800, 1280))
base = np.stack(((xx // 7 + yy // 4) % 256,
                 (xx // 5 + 30) % 256, (yy // 4 + 50) % 256), axis=2)
noise = rng.normal(0, 1, base.shape[:2])[:, :, None]
sizes = []
for amplitude in (1, 12, 35, 65):
    frame = Image.fromarray(np.clip(base + amplitude * noise, 0, 255).astype("uint8"))
    table = {}
    for q in range(25, 91):
        buf = io.BytesIO()
        frame.save(buf, format="JPEG", quality=q)
        table[q] = len(buf.getvalue())
    sizes.append(table)

def replay(smooth):
    rc = RateControl(R)
    rc.set_video(smooth, 0)
    next_at = 0
    last = 0
    sent = 0
    qualities = []
    times = []
    # Five 8 s scenes, with an interval of simulated writer unavailability.
    for n in range(20000):
        t = n * 0.002
        scene = (0, 2, 3, 1, 0)[min(4, int(t / 8))]
        busy = 12 <= t < 24 and n % 20 < 4
        rc.observe_video(t, not busy, busy and n % 20 == 0)
        interval = rc.video_interval(I)
        if busy or t < next_at or not rc.allows(t):
            continue
        q = rc.quality(WANTED)
        size = sizes[scene][q]
        rc.note(size, max(I, t - last), I, WANTED, now=t)
        sent += size
        qualities.append(q)
        times.append(t)
        next_at = (max(next_at + interval, t + interval * 0.75) if smooth
                   else max(next_at + I, t))
        last = t
    assert len(qualities) > 100
    assert sent <= R * 1024 * (40 + 0.15) + max(max(x.values()) for x in sizes)
    steps = [abs(b-a) for a,b in zip(qualities, qualities[1:])]
    gaps = sorted((b-a)*1000 for a,b in zip(times,times[1:]))
    if smooth:
        assert min(qualities) >= 45 and max(steps) <= 4
    print(f"{'smooth' if smooth else 'legacy'}: {len(times)/40:.2f} fps, "
          f"{sent/40/1024:.1f} KiB/s, quality {min(qualities)}-{max(qualities)}, "
          f"mean quality {statistics.mean(qualities):.1f}, "
          f"mean quality step {statistics.mean(steps):.2f}, "
          f"p95 gap {gaps[int(.95*len(gaps))]:.1f} ms")
replay(False)
replay(True)
print("PASS: actual JPEG-size replay and bounded byte budget")
