// SPDX-License-Identifier: MIT
#define USE_PORTALL_VIDEO_TEST
#include "../../components/portall_carplay/video_fixture.h"
#include "../../components/portall_carplay/video_test.h"
#include <cassert>
#include <cstdio>
#include <vector>

using namespace esphome::portall_carplay;
using namespace esphome::portall_carplay::video;

static void fixture_packets() {
  using namespace fixture;
  assert(OFFSETS[0] == 0 && OFFSETS[FRAME_COUNT] == sizeof(DATA));
  for (uint32_t frame = 0; frame < FRAME_COUNT; ++frame) {
    const auto offset = OFFSETS[frame];
    const auto len = OFFSETS[frame + 1] - offset;
    assert(len >= 5 && len <= MAX_PACKET && offset <= sizeof(DATA) - len);
    assert(std::memcmp(DATA + offset, "\0\0\0\1", 4) == 0);
    assert((DATA[offset + 4] & 31) == (frame == 0 ? 7 : 1));
  }
}

static void pixels() {
  assert(rgb565(16, 128, 128) == 0 && rgb565(235, 128, 128) == 0xffff);
  assert(rgb565(81, 90, 240) == 0xf800);
  assert(rgb565(145, 54, 34) == 0x07e0);
  assert(rgb565(41, 240, 110) == 0x001f);
  assert(map_touch(LEFT - 1, TOP) == NO_TOUCH);
  assert(map_touch(LEFT, TOP - 1) == NO_TOUCH);
  assert(map_touch(PANEL_W - LEFT, TOP) == NO_TOUCH);
  assert(map_touch(LEFT, PANEL_H - TOP) == NO_TOUCH);
  assert(map_touch(LEFT, TOP) == 0 && map_touch(LEFT + 1, TOP + 1) == 0);
  assert(map_touch(PANEL_W - LEFT - 1, PANEL_H - TOP - 1) == PIXELS - 1);
  assert(map_touch(65535, 65535) == NO_TOUCH);
  std::vector<uint8_t> in(I420_SIZE, 128);
  std::vector<uint16_t> out(PANEL_BYTES / 2 + 2, 0xaaaa);
  auto *dst = out.data() + 1;
  assert(!render(nullptr, I420_SIZE, WIDTH, HEIGHT, dst, PANEL_BYTES, NO_TOUCH, 0));
  assert(!render(in.data(), I420_SIZE - 1, WIDTH, HEIGHT, dst, PANEL_BYTES, NO_TOUCH, 0));
  assert(!render(in.data(), I420_SIZE, HEIGHT, WIDTH, dst, PANEL_BYTES, NO_TOUCH, 0));
  assert(!render(in.data(), I420_SIZE, WIDTH, HEIGHT, dst, PANEL_BYTES - 1, NO_TOUCH, 0));
  assert(dst[0] == 0xaaaa);
  in[0] = 235;
  in[PIXELS - 1] = 16;
  const auto top_left = TOP * PANEL_W + LEFT;
  const auto bottom_right = (PANEL_H - TOP) * PANEL_W - LEFT - 1;
  assert(render(in.data(), in.size(), WIDTH, HEIGHT, dst, PANEL_BYTES, NO_TOUCH, 0));
  assert(dst[0] == 0 && dst[top_left - 1] == 0);
  assert(dst[top_left] == 0xffff && dst[top_left + PANEL_W + 1] == 0xffff);
  assert(dst[top_left + 2] == rgb565(128, 128, 128) && dst[bottom_right] == 0);
  assert(render(in.data(), in.size(), WIDTH, HEIGHT, dst, PANEL_BYTES, PIXELS - 1, UINT32_MAX));
  assert(dst[bottom_right] == 0xffff && dst[bottom_right + 1] == 0);
  assert(out.front() == 0xaaaa && out.back() == 0xaaaa);
}

static void handover() {
  Trial t;
  assert(!t.begin(true, true));
  t.set_connected(true);
  assert(!t.begin(false, true) && !t.begin(true, false));
  assert(!t.contact(100, 550) && !t.begin(true, true));
  assert(!t.release());
  assert(t.begin(true, true) && !t.begin(true, true));
  assert(t.contact(LEFT, TOP) && t.touch() == NO_TOUCH && t.release());
  t.sent_pause(true);
  t.shown();
  assert(t.contact(10, 10) && t.touch() == NO_TOUCH && t.release());
  assert(t.contact(LEFT + 2, TOP + 2) && t.touch() == WIDTH + 1);
  t.finish("video_et_tactile");
  t.host_drawn(true);
  assert(t.suppress() && !t.begin(true, true));
  t.sent_pause(false);
  t.host_drawn(false);
  assert(std::strcmp(t.status(), "retour_portall") == 0);
  t.host_drawn(true);
  assert(std::strcmp(t.status(), "video_et_tactile") == 0);
  assert(t.contact(200, 580) && t.release());  // Old gesture cannot reach HA.
  assert(!t.suppress() && !t.contact(200, 580) && !t.release());
  assert(t.begin(true, true));
  t.cancel();
  assert(t.cancelled());
  t.finish("interrompu");
  assert(t.begin(true, true) && !t.cancelled());
  t.sent_pause(true);
  t.shown();
  t.set_connected(false);
  assert(t.cancelled() && !t.paused());
  t.finish("interrompu");
  assert(t.suppress() && t.contact(100, 600) && t.release());
  t.set_connected(true);
  t.host_drawn(true);
  assert(!t.suppress() && t.begin(true, true));
}

int main() {
  fixture_packets();
  pixels();
  handover();
  std::puts("Guition video fixture, I420/RGB565, touch and handover OK");
}
