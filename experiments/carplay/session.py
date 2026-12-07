# SPDX-License-Identifier: MIT
"""Simulator-only contract for a future authorized CarPlay backend.

This is not a CarPlay protocol implementation. No listener or authentication.
"""
from collections import deque
import math
import threading
import time

MAX_FRAME = 2_000_000
MAX_TOUCH = 32


class Session:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._generation = 0
        self._active = False
        self._frame = None
        self._touch = deque()
        self._pressed = False

    def start_simulator(self):
        with self._lock:
            self._generation += 1
            self._active = True
            self._clear()
            return self._generation

    def _clear(self):
        self._frame = None
        self._touch.clear()
        self._pressed = False

    def _current(self, generation):
        return self._active and type(generation) is int and generation == self._generation

    def stop(self, generation):
        with self._lock:
            if not self._current(generation):
                return False
            self._active = False
            self._clear()
            return True

    def state(self):
        with self._lock:
            return {"mode": "simulator", "active": self._active,
                    "apple_authenticated": False, "generation": self._generation}

    def publish(self, generation, jpeg):
        # Marker/size sanity only. Backend owns full image validation.
        if (type(jpeg) is not bytes or not 4 <= len(jpeg) <= MAX_FRAME
                or not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9")):
            return False
        with self._lock:
            if not self._current(generation):
                return False
            self._frame = (self._clock(), jpeg)
            return True

    def latest(self, generation):
        with self._lock:
            if not self._current(generation) or self._frame is None:
                return None
            timestamp, frame = self._frame
            return frame if 0 <= self._clock() - timestamp <= 1 else None

    def touch(self, generation, phase, x, y):
        if phase not in ("down", "move", "up", "cancel"):
            return False
        if not all(type(v) in (float, int) and 0 <= v <= 1 and math.isfinite(v)
                   for v in (x, y)):
            return False
        with self._lock:
            if not self._current(generation):
                return False
            if phase == "down" and self._pressed:
                return False
            if phase != "down" and not self._pressed:
                return False
            # Coalesce consecutive moves; never silently drop a release.
            event = (phase, float(x), float(y))
            if phase == "move" and self._touch and self._touch[-1][0] == "move":
                self._touch[-1] = event
                return True
            if len(self._touch) >= MAX_TOUCH:
                self._touch.clear()
                self._touch.append(("cancel", float(x), float(y)))
                self._pressed = False
                return False
            self._touch.append(event)
            self._pressed = phase in ("down", "move")
            return True

    def take_touch(self, generation):
        with self._lock:
            if not self._current(generation):
                return []
            result = list(self._touch)
            self._touch.clear()
            return result
