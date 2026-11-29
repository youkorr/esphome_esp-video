// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
/* A panel_buffers stream on a workstation: the SHIPPED portall.cpp, pipeline.cpp
 * and direct_panel.cpp, the display driver's real ScanoutBuffers, and a scan-out
 * that selects the current buffer at every vsync, at the Guition's 51.97 Hz.
 *
 * What it answers: how many pictures the board COUNTS as drawn against how many
 * the glass really scans, refresh by refresh -- the one thing no log on the
 * board or the add-on can show.
 *
 * Fake: the JPEG engine (a sleep whose length rides in the payload), the cache
 * syncs the driver does around a direct buffer (a sleep each), and the link (a
 * byte rate, with optional stalls). Real: everything Portall does with bytes,
 * frames, buffers and the order of the calls. */
#include "portall.h"
#include "esphome/core/version.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <random>
#include <string>
#include <thread>
#include <vector>

using namespace esphome;
using Clock = std::chrono::steady_clock;
static const Clock::time_point T0 = Clock::now();
static uint64_t now_us() { return std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - T0).count(); }
static void sleep_us(uint64_t us) { std::this_thread::sleep_for(std::chrono::microseconds(us)); }
static void sleep_until_us(uint64_t t) { std::this_thread::sleep_until(T0 + std::chrono::microseconds(t)); }

static std::mutex g_log_lock;
static std::vector<std::string> g_log;
namespace esphome {
uint32_t micros() { return (uint32_t) now_us(); }
uint32_t millis() { return (uint32_t) (now_us() / 1000); }
uint64_t millis_64() { return now_us() / 1000; }
void delay(uint32_t ms) { sleep_us(ms * 1000ull); }
void delayMicroseconds(uint32_t us) { sleep_us(us); }
uint32_t arch_get_cpu_cycle_count() { return micros(); }
void esp_log_printf_(int, const char *, int, const char *format, ...) {
  char line[512];
  va_list args;
  va_start(args, format);
  vsnprintf(line, sizeof(line), format, args);
  va_end(args);
  std::lock_guard<std::mutex> lock(g_log_lock);
  g_log.emplace_back(line);
  if (getenv("STREAMTEST_LOG"))
    printf("    | %s\n", line);
}
void esp_log_str_(int level, const char *tag, int line, const char *message) {
  esp_log_printf_(level, tag, line, "%s", message);
}
}  // namespace esphome

// ---------------------------------------------------------------------------
static std::atomic<uint64_t> g_decode_busy_us{0};
extern "C" {
const char *esp_err_to_name(esp_err_t) { return "ESP_FAIL"; }
esp_err_t jpeg_new_decoder_engine(const jpeg_decode_engine_cfg_t *, jpeg_decoder_handle_t *out) {
  *out = (jpeg_decoder_handle_t) 1;
  return ESP_OK;
}
void *jpeg_alloc_decoder_mem(size_t size, const jpeg_decode_memory_alloc_cfg_t *, size_t *allocated) {
  size = (size + 127) & ~(size_t) 127;
  *allocated = size;
  return aligned_alloc(128, size);
}
// The payload starts with the picture number and how long its decode takes.
esp_err_t jpeg_decoder_process(jpeg_decoder_handle_t, const jpeg_decode_cfg_t *, const uint8_t *in, uint32_t,
                               uint8_t *out, uint32_t, uint32_t *out_size) {
  uint32_t seq, us;
  memcpy(&seq, in, 4);
  memcpy(&us, in + 4, 4);
  const uint64_t from = now_us();
  sleep_until_us(from + us);
  g_decode_busy_us += now_us() - from;
  memcpy(out, &seq, 4);
  *out_size = 4;
  return ESP_OK;
}
int ppa_register_client(const ppa_client_config_t *, ppa_client_handle_t *out) {
  *out = (ppa_client_handle_t) 1;
  return ESP_OK;
}
int ppa_do_scale_rotate_mirror(ppa_client_handle_t, const ppa_srm_oper_config_t *) { return ESP_OK; }
size_t heap_caps_get_free_size(unsigned) { return 0; }
void *heap_caps_aligned_alloc(size_t align, size_t size, unsigned) {
  return aligned_alloc(align, (size + align - 1) & ~(align - 1));
}
void heap_caps_free(void *p) { free(p); }
}

class FakeDisplay : public display::Display {
 public:
  FakeDisplay(int w, int h) : w_(w), h_(h) {}
  void update() override {}
  void draw_pixel_at(int, int, Color) override {}
  display::DisplayType get_display_type() override { return display::DISPLAY_TYPE_COLOR; }
  int get_width_internal() override { return w_; }
  int get_height_internal() override { return h_; }
#if ESPHOME_VERSION_CODE >= VERSION_CODE(2026, 11, 0)
  void draw_pixels_internal(int, int, int, int, const uint8_t *, display::ColorBitness, bool, int, int,
                            int) override {}
#else
  void draw_pixels_at(int, int, int, int, const uint8_t *, display::ColorOrder, display::ColorBitness, bool, int, int,
                      int) override {}
#endif
 private:
  int w_, h_;
};
namespace esphome::portall {
void Portall::setup_network_() {}
}  // namespace esphome::portall

// ---------------------------------------------------------------------------
static const int W = 800, H = 1280;
using esphome::mipi_dsi::ScanoutBuffers;

struct Params {
  double refresh_hz = 51.968;
  double seconds = 8, warmup = 2;
  double decode_ms = 10, decode_jitter = 0.03, decode_us_per_kb = 0;
  double sync_ms = 0;  // each of the driver's two cache syncs (acquire, present)
  double offer_fps = 0;  // 0: as fast as the board takes them (the board behind)
  double link_mbit = 0;  // 0: no limit
  double size_kb = 69, size_jitter = 0.25;
  double stall_every_s = 0, stall_ms = 0;
  // The driver as corrected in youkorr/lvgl_9.5: waiters wake at a completion
  // instead of a tick later, and a present waits for the panel to have taken
  // the picture it replaces (ScanoutBuffers::current_selected()).
  bool fix = false;
};
static Params P;

struct Dsi {
  ScanoutBuffers pool;
  void *buffers[3];
  uint8_t *current;
  std::mutex m;
  std::atomic<bool> running{true};
  std::vector<std::pair<uint64_t, uint32_t>> shown, presented;
  std::thread scanner;
  uint64_t period_us;
  std::atomic<uint32_t> completions{0};
  std::condition_variable refreshed;
  Dsi() {
    for (void *&p : buffers) {
      p = aligned_alloc(128, W * H * 2);
      memset(p, 0, 16);
    }
    pool.init(buffers);
    current = (uint8_t *) buffers[0];
    period_us = (uint64_t) (1e6 / P.refresh_hz);
    scanner = std::thread([this] {
      uint64_t next = now_us() + period_us;
      while (running) {
        sleep_until_us(next);
        {
          // ESP-IDF's DPI ISR picks the link list of the current buffer, THEN
          // calls on_frame_buf_complete, which is ScanoutBuffers::frame_complete.
          std::lock_guard<std::mutex> lock(m);
          uint32_t seq;
          memcpy(&seq, current, 4);
          shown.push_back({next, seq});
        }
        pool.frame_complete();
        completions++;
        refreshed.notify_all();
        next += period_us;
      }
    });
  }
  // The fork's acquire_direct_buffer: try, wait (a tick before the fix, the
  // next completion after it), then a cache write-back and invalidate of the
  // whole buffer.
  uint8_t *acquire(uint32_t timeout_ms) {
    const uint64_t start = now_us();
    do {
      void *p;
      {
        std::unique_lock<std::mutex> lock(m);
        p = pool.acquire();
        if (!p && P.fix)
          refreshed.wait_for(lock, std::chrono::milliseconds(timeout_ms));
      }
      if (p) {
        sleep_us((uint64_t) (P.sync_ms * 1000));
        return (uint8_t *) p;
      }
      if (!P.fix)
        sleep_us(1000);
    } while (now_us() - start < timeout_ms * 1000ull);
    return nullptr;
  }
  // esp_lcd_panel_draw_bitmap on a panel buffer: a cache write-back of the
  // frame, then the NEXT buffer becomes this one; then ScanoutBuffers::presented.
  bool present(uint8_t *b) {
    std::unique_lock<std::mutex> lock(m);
    if (P.fix) {
#ifdef MIPI_DSI_DIRECT_CURRENT_SELECTED
      refreshed.wait_for(lock, std::chrono::milliseconds(60), [this] { return pool.current_selected(); });
#else
      fprintf(stderr, "--fix needs a driver with ScanoutBuffers::current_selected()\n");
      std::_Exit(2);
#endif
    }
    lock.unlock();
    sleep_us((uint64_t) (P.sync_ms * 1000));
    lock.lock();
    if (!pool.leased(b))
      return false;
    current = b;
    if (!pool.presented(b))
      return false;
    uint32_t seq;
    memcpy(&seq, b, 4);
    presented.push_back({now_us(), seq});
    return true;
  }
};
static Dsi *g_dsi;

static void send_picture(portall::Portall *p, uint32_t seq, size_t bytes, uint32_t decode_us, double link_bps,
                         uint64_t &link_clock) {
  static std::vector<uint8_t> buf;
  buf.assign(sizeof(udisp_frame_header_t) + bytes, 0);
  auto *h = (udisp_frame_header_t *) buf.data();
  h->type = UDISP_TYPE_JPG;
  h->x = 0;
  h->y = 0;
  h->width = W;
  h->height = H;
  h->frame_id = seq & 0x3FF;
  h->payload_total = bytes;
  uint8_t *payload = buf.data() + sizeof(udisp_frame_header_t);
  memcpy(payload, &seq, 4);
  memcpy(payload + 4, &decode_us, 4);
  // In reads of up to 32768 bytes, as network.cpp does; a link rate spaces them.
  for (size_t at = 0; at < buf.size();) {
    const size_t n = std::min<size_t>(32768, buf.size() - at);
    if (link_bps > 0) {
      link_clock = std::max<uint64_t>(link_clock, now_us()) + (uint64_t) (n * 8 / link_bps * 1e6);
      sleep_until_us(link_clock);
    }
    p->feed_(buf.data() + at, n, true);
    at += n;
  }
}

int main(int argc, char **argv) {
  for (int i = 1; i + 1 < argc; i += 2) {
    const std::string k = argv[i];
    const double v = atof(argv[i + 1]);
    if (k == "--hz") P.refresh_hz = v;
    else if (k == "--seconds") P.seconds = v;
    else if (k == "--decode") P.decode_ms = v;
    else if (k == "--jitter") P.decode_jitter = v;
    else if (k == "--per-kb") P.decode_us_per_kb = v;
    else if (k == "--sync") P.sync_ms = v;
    else if (k == "--offer") P.offer_fps = v;
    else if (k == "--link") P.link_mbit = v;
    else if (k == "--size") P.size_kb = v;
    else if (k == "--stall-every") P.stall_every_s = v;
    else if (k == "--stall") P.stall_ms = v;
    else if (k == "--fix") P.fix = v != 0;
  }
  g_dsi = new Dsi;
  auto *display = new FakeDisplay(W, H);
  auto *dsi = g_dsi;
  mipi_dsi::g_direct_panel = {display, dsi, W, H, 2, (size_t) W * H * 2,
                              [](void *p, uint32_t t) { return static_cast<Dsi *>(p)->acquire(t); },
                              [](void *p, uint8_t *b) { return static_cast<Dsi *>(p)->present(b); },
                              [](void *p, uint8_t *b) {
                                auto *d = static_cast<Dsi *>(p);
                                std::lock_guard<std::mutex> lock(d->m);
                                d->pool.cancel(b);
                              }};
  auto *panel = new portall::Portall;
  panel->set_display(display);
  panel->set_resolution(W, H);
  panel->set_frame_buffers(4);
  panel->set_max_frame_bytes(500000);
  panel->set_max_fps(60);
  panel->set_decode_buffers(2);
  panel->set_panel_buffers(true);
  panel->setup();

  std::mt19937 rng(7);
  std::uniform_real_distribution<double> u(-1, 1);
  const uint64_t start = now_us(), end = start + (uint64_t) (P.seconds * 1e6);
  uint64_t link_clock = 0, next_offer = start, next_stall = P.stall_every_s > 0 ? start + (uint64_t) (P.stall_every_s * 1e6) : ~0ull;
  uint32_t seq = 1;
  std::vector<uint64_t> sent_at(1, 0);
  while (now_us() < end) {
    if (now_us() >= next_stall) {
      sleep_us((uint64_t) (P.stall_ms * 1000));
      next_stall += (uint64_t) (P.stall_every_s * 1e6);
    }
    if (P.offer_fps > 0) {
      sleep_until_us(next_offer);
      next_offer += (uint64_t) (1e6 / P.offer_fps);
      // a sender that fell behind does not burst to catch up: it drops
      if (now_us() > next_offer)
        next_offer = now_us();
    }
    const double kb = P.size_kb * (1 + P.size_jitter * u(rng));
    double dec = P.decode_ms * 1000 + P.decode_us_per_kb * kb;
    dec *= 1 + P.decode_jitter * u(rng);
    sent_at.push_back(now_us());
    send_picture(panel, seq++, (size_t) (kb * 1024), (uint32_t) dec, P.link_mbit * 1e6, link_clock);
  }
  sleep_us(300000);
  dsi->running = false;
  dsi->scanner.join();

  // ------------------------------------------------------------------ results
  const uint64_t w0 = start + (uint64_t) (P.warmup * 1e6), w1 = end;
  const double dur = (w1 - w0) / 1e6;
  std::vector<std::pair<uint64_t, uint32_t>> S, Pr;
  for (auto &s : dsi->shown)
    if (s.first >= w0 && s.first < w1) S.push_back(s);
  for (auto &p : dsi->presented)
    if (p.first >= w0 && p.first < w1) Pr.push_back(p);
  std::map<uint32_t, int> scans;
  for (auto &s : S) scans[s.second]++;
  uint32_t last_scanned = S.empty() ? 0 : S.back().second;
  int lost = 0;
  for (auto &p : Pr)
    if (p.second < last_scanned && !scans.count(p.second)) lost++;
  int rep = 0, d1 = 0, d2 = 0, d3 = 0;
  for (size_t i = 1; i < S.size(); i++) {
    const int d = (int) S[i].second - (int) S[i - 1].second;
    if (d <= 0) rep++;
    else if (d == 1) d1++;
    else if (d == 2) d2++;
    else d3++;
  }
  std::vector<double> lat;
  for (auto &p : Pr)
    if (scans.count(p.second) && p.second < sent_at.size())
      for (auto &s : S)
        if (s.second == p.second) {
          lat.push_back((s.first - sent_at[p.second]) / 1000.0);
          break;
        }
  std::sort(lat.begin(), lat.end());
  std::string board, panelbuf;
  {
    std::lock_guard<std::mutex> lock(g_log_lock);
    for (auto &l : g_log) {
      if (l.find("us/decode") != std::string::npos) board = l;
      if (l.find("panel buffers:") != std::string::npos) panelbuf = l;
    }
  }
  printf("{\"counted\": %.1f, \"on_glass\": %.1f, \"never_shown\": %.1f, \"repeats\": %.1f, \"step1\": %.1f, "
         "\"step2\": %.1f, \"step3\": %.1f, \"latency_ms\": %.0f, \"sent\": %.1f, \"decode_busy\": %.0f, "
         "\"board\": \"%s\", \"panelbuf\": \"%s\"}\n",
         Pr.size() / dur, scans.size() / dur, lost / dur, rep / dur, d1 / dur, d2 / dur, d3 / dur,
         lat.empty() ? 0.0 : lat[lat.size() / 2], (seq - 1) / P.seconds,
         g_decode_busy_us.load() / 10.0 / P.seconds / 1000.0, board.c_str(), panelbuf.c_str());
  fflush(stdout);
  std::_Exit(0);
}
