// SPDX-License-Identifier: MIT
#pragma once
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace esphome::portall_carplay::video {
constexpr uint16_t WIDTH = 320, HEIGHT = 192;
constexpr uint16_t PANEL_W = 800, PANEL_H = 1280;
constexpr uint16_t SCALE = 2;
constexpr uint16_t LEFT = (PANEL_W - WIDTH * SCALE) / 2;
constexpr uint16_t TOP = (PANEL_H - HEIGHT * SCALE) / 2;
constexpr size_t PIXELS = WIDTH * HEIGHT;
constexpr size_t I420_SIZE = PIXELS * 3 / 2;
constexpr size_t PANEL_BYTES = PANEL_W * PANEL_H * sizeof(uint16_t);
constexpr uint32_t DURATION_MS = 12000;
constexpr uint32_t FRAME_MS = 125;
constexpr uint32_t NO_TOUCH = UINT32_MAX;

// Inverse of the video placement. The black borders have no touch target.
inline uint32_t map_touch(uint16_t x, uint16_t y) {
  if (x < LEFT || y < TOP || x >= LEFT + WIDTH * SCALE || y >= TOP + HEIGHT * SCALE)
    return NO_TOUCH;
  return ((y - TOP) / SCALE) * WIDTH + (x - LEFT) / SCALE;
}

inline uint16_t rgb565(uint8_t y, uint8_t u, uint8_t v) {
  // BT.601 limited range, as used to encode the fixture.
  const int luma = 298 * (int(y) - 16) + 128;
  const int cb = int(u) - 128, cr = int(v) - 128;
  const auto channel = [](int c) -> uint16_t { return c <= 0 ? 0 : c > 65535 ? 255 : c >> 8; };
  return ((channel(luma + 409 * cr) >> 3) << 11) |
         ((channel(luma - 100 * cb - 208 * cr) >> 2) << 5) |
         (channel(luma + 516 * cb) >> 3);
}

// Render one decoder-owned frame before the next decode invalidates it.
// Portall already owns full-size RGB565 buffers. No intermediate RGB surface.
inline bool render(const uint8_t *i420, size_t size, uint16_t w, uint16_t h, uint16_t *out, size_t room,
                   uint32_t touch, uint32_t elapsed) {
  if (!i420 || size != I420_SIZE || w != WIDTH || h != HEIGHT || !out || room < PANEL_BYTES)
    return false;
  std::memset(out, 0, PANEL_BYTES);
  for (uint32_t y = 0; y < HEIGHT; ++y) {
    auto *row = out + (TOP + y * SCALE) * PANEL_W + LEFT;
    for (uint32_t x = 0; x < WIDTH; ++x) {
      const size_t chroma = PIXELS + (y / 2) * (WIDTH / 2) + x / 2;
      uint16_t pixel = rgb565(i420[y * WIDTH + x], i420[chroma], i420[chroma + PIXELS / 4]);
      if (touch < PIXELS) {
        const int dx = int(x) - int(touch % WIDTH), dy = int(y) - int(touch / WIDTH);
        const int r2 = dx * dx + dy * dy;
        if (r2 <= 9 || (r2 >= 49 && r2 <= 81))
          pixel = 0xFFFF;
        else if (r2 <= 100)
          pixel = 0x0000;
      }
      row[x * 2] = row[x * 2 + 1] = pixel;
    }
    std::memcpy(row + PANEL_W, row, WIDTH * SCALE * sizeof(uint16_t));
  }
  const uint32_t done = elapsed >= DURATION_MS ? WIDTH * SCALE : elapsed * WIDTH * SCALE / DURATION_MS;
  for (unsigned y = TOP + HEIGHT * SCALE + 16; y < TOP + HEIGHT * SCALE + 22; y++)
    for (unsigned x = 0; x < WIDTH * SCALE; x++)
      out[y * PANEL_W + LEFT + x] = x < done ? (touch == NO_TOUCH ? 0x4DFF : 0x36F4) : 0x18E5;
  return true;
}

// The loop owns touch events, the network task sends S0/S1 to the Portall
// sender, and only the decoder task may draw. Keep this independent of iAP2.
class Trial {
 public:
  bool running() const { return active_.load(); }
  bool paused() const { return paused_.load(); }
  void set_connected(bool connected) {
    connected_.store(connected);
    if (!connected) {
      paused_.store(false);
      cancel();
    }
  }
  void sent_pause(bool paused) { paused_.store(paused); }
  bool begin(bool awake, bool ready) {
    if (running() || paused() || restoring_.load()) return false;
    if (!ready || !connected_.load() || !awake || held_) {
      result_.store("attente_portall");
      return false;
    }
    touch_.store(NO_TOUCH);
    cancel_.store(false);
    result_.store("preparation");
    active_.store(true);
    return true;
  }
  void cancel() { cancel_.store(true); }
  bool cancelled() const { return cancel_.load() || !connected_.load(); }
  void shown() {
    restoring_.store(true);
    result_.store("lecture");
  }
  void finish(const char *result) {
    result_.store(result);
    active_.store(false);
  }
  // Small rectangles may already be queued when the sender sees S0. Only
  // a complete Portall page after resume may receive a new gesture.
  void host_drawn(bool full_page) {
    if (full_page && !running() && !paused()) restoring_.store(false);
  }
  bool contact(uint16_t x, uint16_t y) {
    held_ = true;
    const bool active = running(), visible = restoring_.load();
    if (!active && !visible && !swallow_) return false;
    swallow_ = true;
    if (active && visible) {
      const uint32_t index = map_touch(x, y);
      if (index != NO_TOUCH) touch_.store(index);
    }
    return true;
  }
  bool release() {
    held_ = false;
    const bool consume = swallow_ || running() || restoring_.load();
    swallow_ = false;
    return consume;
  }
  bool suppress() const { return swallow_ || running() || restoring_.load(); }
  uint32_t touch() const { return touch_.load(); }
  const char *status() const {
    return !running() && restoring_.load() ? "retour_portall" : result_.load();
  }

 private:
  std::atomic<bool> connected_{false}, active_{false}, paused_{false}, cancel_{false}, restoring_{false};
  std::atomic<uint32_t> touch_{NO_TOUCH};
  std::atomic<const char *> result_{"repos"};
  bool held_{false}, swallow_{false};  // Loop only.
};
}  // namespace esphome::portall_carplay::video
