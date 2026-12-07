"""Local, unencrypted H.264 test fixture -> bounded RGB frames -> Portall JPEG.

No network input, Apple encryption, DRM support or integration with live Windows
sessions. The fixture is decoded by FFmpeg; the transport/bridge is our own.
"""
import io
import pathlib
import subprocess
import threading
import time

from PIL import Image


class LatestJPEG:
    def __init__(self):
        self.lock = threading.Lock()
        self.frame = None
        self.sequence = 0
        self.at = 0.0

    def publish(self, rgb, width, height, quality=65):
        if not (1 <= width <= 1920 and 1 <= height <= 1920 and width*height <= 1920*1080):
            raise ValueError("invalid geometry")
        if len(rgb) != width*height*3 or not 20 <= quality <= 90:
            raise ValueError("invalid RGB or quality")
        out = io.BytesIO()
        Image.frombytes("RGB", (width, height), rgb).save(out, format="JPEG", quality=quality)
        frame = out.getvalue()
        if len(frame)>2*1024*1024:
            raise ValueError("oversized JPEG")
        with self.lock:
            self.frame = frame
            self.sequence += 1
            self.at = time.monotonic()
        return frame

    def latest(self, after=0):
        with self.lock:
            if after == self.sequence or time.monotonic()-self.at>2:
                return None, self.sequence
            return self.frame, self.sequence


def decode_fixture(path, bridge, width=640, height=360, quality=65, limit=120):
    """Finite local-file smoke test; fixed resolution and frame count, no URL input."""
    path = pathlib.Path(path).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in {".h264", ".264"} or path.stat().st_size>16*1024*1024:
        raise ValueError("expected bounded local H.264 elementary stream")
    if not (1 <= width <= 1280 and 1 <= height <= 1280 and width*height <= 1280*720
            and 1 <= limit <= 120 and 20 <= quality <= 90):
        raise ValueError("invalid fixture limits")
    command = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "1",
               "-protocol_whitelist", "file,pipe", "-f", "h264", "-i", str(path),
               "-an", "-sn", "-dn", "-filter_threads", "1",
               "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2",
               "-frames:v", str(limit), "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    # Bound total wall time. Read only one raw frame at a time; no large
    # communicate() buffer. Decoder is for trusted synthetic lab fixtures only.
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        timer = threading.Timer(20, proc.kill)
        timer.start()
        count = 0
        try:
            n = width*height*3
            while count < limit:
                frame = proc.stdout.read(n)
                if not frame:
                    break
                if len(frame) != n:
                    raise ValueError("truncated raw frame")
                bridge.publish(frame, width, height, quality)
                count += 1
            if proc.wait(timeout=2) != 0 or count == 0:
                raise RuntimeError("fixture decode failed")
            return count
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
