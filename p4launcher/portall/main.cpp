// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
//
// Portall for the ESP32-P4 Launcher: the screen side of Portall as a PAPP2
// app. The Home Assistant add-on renders a page in a browser and sends it to
// TCP port 5000 as JPEG rectangles; this app decodes them with the P4's
// hardware JPEG engine, draws them, plays the page's sound, and sends the
// touches back. It speaks exactly what the ESPHome `portall` component
// speaks, so the add-on treats it as one more Portall screen.
//
// Wire format (components/portall/udisp_send.py is the one definition):
//   in:  16-byte header <HBBHHHHI: crc, type, cmd, x, y, w, h,
//        packed = frame id | payload length << 10, then the payload.
//        type 3 a JPEG rectangle at x,y; 0x10 PCM (w = channels, 0 = mono;
//        h = rate, 0 = 48000); 0xFF a heartbeat with no payload.
//   out: 'T' count, then id, x16, y16 per finger (little-endian);
//        'S' 1 awake; 'C' 16 (colour depth); 'A' kHz, 50 Hz steps.
//
// Ways back to the launcher: the launcher's own HOME (or Select + Start held),
// three fingers held 1.5 s while a picture shows, and the button on the
// waiting screen.

#include <papp/papp.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "glyphs.h"

extern "C" {
__attribute__((section(".papp_manifest"),
               used)) extern const papp_manifest_t __papp_manifest = {
    .magic = PAPP_MANIFEST_MAGIC,
    .sdk_version = PAPP_SDK_VERSION,
    .id = "tool.portall",
    .name = "Portall",
    .version = PAPP_APP_VERSION,
    .main_stack = 16384};
}

static const uint16_t PORT = 5000;
static const int HEADER = 16;
static const uint8_t TYPE_JPEG = 3, TYPE_PCM = 0x10, TYPE_END = 0xFF;
static const size_t PAYLOAD_MAX = 1u << 20;   // a whole panel is under 300 KiB
static const int64_t SILENCE_US = 30000000;   // the add-on beats every 3 s
static const int64_t EXIT_HOLD_US = 1500000;  // three fingers, as long as this
static const int64_t PRESENT_US = 16000;      // at most one present a frame

// ── Screen ──────────────────────────────────────────────────────────────
static papp_disp_info_t disp;
static papp_surface_t *surface;
static uint16_t *fb;  // the surface's own pixels: decoded straight into
static int stride;
// Two buffers, because the launcher then presents in a task of its own and
// returns at once: the next picture decodes while the last one is copied to
// the panel (with one, present() blocks for the copy and a vsync, ~38 ms on a
// Waveshare 7B). The buffer handed back after a present holds the picture of
// two presents ago, so anything that does not cover the whole screen first
// brings it up to date from the one just shown.
static uint16_t *shown;
static bool fresh = true;
static int W, H;

// The surface is the size of the pictures, which is the panel's unless the
// add-on renders smaller (render_width / render_height on this screen): the
// launcher's PPA then scales it up as it presents, for nothing. Decoding is
// what bounds full motion here (~50 ms for a whole 1024x600 picture on a
// Waveshare 7B whatever the quality), and a quarter of the pixels is a
// quarter of that.
static bool make_surface(int w, int h) {
  if (surface)
    papp_disp_surface_destroy(surface);
  W = w;
  H = h;
  papp_surface_cfg_t cfg{};
  cfg.width = (uint16_t)W;
  cfg.height = (uint16_t)H;
  cfg.format = PAPP_PIXFMT_RGB565;
  cfg.scale = (W == disp.width && H == disp.height) ? PAPP_SCALE_NONE
                                                     : PAPP_SCALE_STRETCH;
  cfg.buffers = 2;
  surface = papp_disp_surface_create(&cfg);
  if (!surface)
    return false;
  fb = (uint16_t *)papp_disp_lock(surface, &stride);
  shown = NULL;
  fresh = true;
  return fb != NULL;
}
static bool open_screen() {
  return papp_disp_info(&disp) && make_surface(disp.width, disp.height);
}
static void make_fresh() {
  if (fresh || !shown || shown == fb)
    return;
  for (int y = 0; y < H; y++)
    memcpy(fb + y * stride, shown + y * stride, (size_t)W * 2);
  fresh = true;
}
static void draw_stats();
static void present() {
  draw_stats();
  papp_disp_present(surface);
  shown = fb;
  fb = (uint16_t *)papp_disp_lock(surface, &stride);
  fresh = fb == shown;
}
static void fill(int x, int y, int w, int h, uint16_t c) {
  if (x < 0) { w += x; x = 0; }
  if (y < 0) { h += y; y = 0; }
  if (x + w > W) w = W - x;
  if (y + h > H) h = H - y;
  if (x == 0 && y == 0 && w == W && h == H)
    fresh = true;  // everything is about to be drawn
  else
    make_fresh();
  for (int j = 0; j < h; j++) {
    uint16_t *row = fb + (y + j) * stride + x;
    for (int i = 0; i < w; i++)
      row[i] = c;
  }
}
static uint16_t blend(uint16_t bg, uint16_t fg, unsigned a) {  // a 0..15
  unsigned r = ((fg >> 11) * a + (bg >> 11) * (15 - a)) / 15;
  unsigned g = (((fg >> 5) & 63) * a + ((bg >> 5) & 63) * (15 - a)) / 15;
  unsigned b = ((fg & 31) * a + (bg & 31) * (15 - a)) / 15;
  return (uint16_t)(r << 11 | g << 5 | b);
}
// Draws s with its baseline at y; returns the width drawn.
static int text(int x, int y, const char *s, bool large, uint16_t color,
                bool measure = false) {
  const glyph_t *font = large ? font_large : font_small;
  const uint8_t *bits = large ? font_large_bits : font_small_bits;
  if (!measure)
    make_fresh();
  int start = x;
  for (; *s; s++) {
    unsigned c = (unsigned char)*s;
    if (c < 32 || c > 126)
      c = '?';
    const glyph_t &g = font[c - 32];
    if (!measure) {
      for (int j = 0; j < g.h; j++)
        for (int i = 0; i < g.w; i++) {
          unsigned n = (unsigned)j * g.w + i;
          unsigned a = bits[g.offset + n / 2];
          a = (n & 1) ? (a & 15) : (a >> 4);
          int px = x + i, py = y + g.top + j;
          if (a && px >= 0 && px < W && py >= 0 && py < H) {
            uint16_t *p = fb + py * stride + px;
            *p = blend(*p, color, a);
          }
        }
    }
    x += g.advance;
  }
  return x - start;
}
static void centred(int y, const char *s, bool large, uint16_t color) {
  text((W - text(0, 0, s, large, 0, true)) / 2, y, s, large, color);
}

// ── Waiting screen ──────────────────────────────────────────────────────
static const uint16_t BG = PAPP_RGB565(16, 20, 28), INK = 0xFFFF,
                      FAINT = PAPP_RGB565(150, 160, 175),
                      ACCENT = PAPP_RGB565(56, 132, 255);
static int button_x, button_y, button_w, button_h;

static void ipv4_text(const papp_if_net_t *net, char *out, size_t n) {
  papp_net_info_t info{};
  net->info(&info);
  snprintf(out, n, "%u.%u.%u.%u", info.ip[0], info.ip[1], info.ip[2],
           info.ip[3]);
}
static void waiting_screen(const papp_if_net_t *net, const char *status) {
  fill(0, 0, W, H, BG);
  char ip[20], line[96];
  ipv4_text(net, ip, sizeof ip);
  int y = H / 6;
  centred(y + 40, "Portall", true, INK);
  centred(y + 90, "Waiting for the Portall add-on in Home Assistant", false,
          FAINT);
  snprintf(line, sizeof line, "host: %s    port: %u", ip, PORT);
  centred(y + 150, line, true, ACCENT);
  snprintf(line, sizeof line,
           "In the add-on, add a screen with this host, width %d, height %d",
           W, H);
  centred(y + 200, line, false, FAINT);
  centred(y + 228, status, false, INK);
  button_w = W / 3 < 260 ? 260 : W / 3;
  button_h = 64;
  button_x = (W - button_w) / 2;
  button_y = H - button_h - H / 10;
  fill(button_x, button_y, button_w, button_h, PAPP_RGB565(44, 52, 66));
  const char *back = "Back to the launcher";
  text(button_x + (button_w - text(0, 0, back, false, 0, true)) / 2,
       button_y + 40, back, false, INK);
  centred(H - 18,
          "Or hold three fingers on the screen, or press HOME. "
          "Four fingers: measurements",
          false, FAINT);
  present();
}
static bool button_pressed() {
  papp_touch_point_t p[1];
  if (papp_disp_touch(surface, p, 1) < 1)
    return false;
  return p[0].x >= button_x && p[0].x < button_x + button_w &&
         p[0].y >= button_y && p[0].y < button_y + button_h;
}

// ── Sound ───────────────────────────────────────────────────────────────
static papp_audio_stream_t *audio;
static unsigned audio_rate, audio_channels;
static void play(const uint8_t *pcm, size_t len, unsigned channels,
                 unsigned rate) {
  if (!audio || rate != audio_rate || channels != audio_channels) {
    if (audio)
      papp_audio_close(audio);
    papp_audio_cfg_t c{};
    c.rate = rate;
    c.channels = (uint8_t)channels;
    c.format = PAPP_AUDIO_S16;
    c.latency_ms = 200;  // a Wi-Fi hiccup is longer than the default 100
    audio = papp_audio_open(&c);
    audio_rate = rate;
    audio_channels = channels;
    if (!audio)
      return;
  }
  // Never wait: sound that does not fit is sound whose moment has passed,
  // and the picture must not stop for it.
  papp_audio_write(audio, pcm, len / (2 * channels), 0);
}

// ── Measurements ────────────────────────────────────────────────────────
// Shown on the screen while four fingers have switched them on, because the
// add-on's stats only see the network from its side: they cannot say whether
// the board's time goes to the decoder, the display or the link.
static struct {
  int64_t decode_us, present_us;
  uint32_t bytes;  // 32 bits: the reader adds to it, and RV32 has no 64-bit atomics
  uint32_t decodes, decoded_px, presents, dropped;
} stat;
static bool show_stats;
static char stats_line[160];
static int64_t stats_since;

static void stats_tick(int64_t now, unsigned queued) {
  if (now - stats_since < 1000000)
    return;
  double s = (now - stats_since) / 1e6;
  snprintf(stats_line, sizeof stats_line,
           "%.1f img/s  decode %.1f ms (%.0f%% panel)  present %.1f ms  "
           "%.0f KiB/s in  queued %u  skipped %u",
           stat.presents / s,
           stat.decodes ? stat.decode_us / 1000.0 / stat.decodes : 0.0,
           stat.decodes ? 100.0 * stat.decoded_px / stat.decodes / (W * H) : 0.0,
           stat.presents ? stat.present_us / 1000.0 / stat.presents : 0.0,
           stat.bytes / 1024.0 / s, queued, (unsigned)stat.dropped);
  papp_log("Portall: %s", stats_line);
  memset(&stat, 0, sizeof stat);
  stats_since = now;
}
static void draw_stats() {
  if (!show_stats || !stats_line[0])
    return;
  make_fresh();
  fill(0, 0, text(0, 0, stats_line, false, 0, true) + 16, 30, 0);
  text(8, 22, stats_line, false, 0xFFE0);
}

// ── Pictures ────────────────────────────────────────────────────────────
static const papp_if_codc_t *codec;
static unsigned refused;
static bool draw_jpeg(const uint8_t *jpg, size_t len, int x, int y, int w,
                      int h) {
  if (x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > W || y + h > H)
    return false;
  bool whole = x == 0 && y == 0 && w == W && h == H;
  if (!whole)
    make_fresh();
  uint16_t *out = fb + y * stride + x;
  size_t room = ((size_t)(H - y) * stride - x) * 2;
  uint16_t dw = 0, dh = 0;
  int64_t t = papp_time_us();
  int rc = codec->jpeg_decode(jpg, len, out, stride, room, &dw, &dh);
  stat.decode_us += papp_time_us() - t;
  stat.decodes++;
  stat.decoded_px += (uint32_t)w * h;
  if (rc != PAPP_E_OK || dw != w || dh != h) {
    if (!refused++)
      papp_log("Portall: a %dx%d picture was not decoded (%d)", w, h, rc);
    return false;
  }
  if (whole)
    fresh = true;
  return true;
}

// ── Touch out ───────────────────────────────────────────────────────────
static uint8_t last_touch[2 + 5 * 5];
static size_t last_touch_len;
static bool send_all(const papp_if_net_t *net, papp_sock_t *s,
                     const void *data, size_t len) {
  const uint8_t *p = (const uint8_t *)data;
  while (len) {
    int n = net->send(s, p, len, 200);
    if (n <= 0)
      return false;
    p += n;
    len -= (size_t)n;
  }
  return true;
}
// Sends the fingers when they changed; returns how many are down.
static int touches(const papp_if_net_t *net, papp_sock_t *s, bool *failed) {
  papp_touch_point_t p[5];
  int n = papp_disp_touch(surface, p, 5);
  if (n < 0)
    n = 0;
  uint8_t msg[sizeof last_touch];
  size_t at = 0;
  msg[at++] = 'T';
  msg[at++] = (uint8_t)n;
  for (int i = 0; i < n; i++) {
    // The add-on maps contacts from the panel's own size, whatever it
    // renders at.
    p[i].x = (uint16_t)(p[i].x * disp.width / W);
    p[i].y = (uint16_t)(p[i].y * disp.height / H);
    msg[at++] = p[i].id;
    msg[at++] = (uint8_t)(p[i].x & 0xFF);
    msg[at++] = (uint8_t)(p[i].x >> 8);
    msg[at++] = (uint8_t)(p[i].y & 0xFF);
    msg[at++] = (uint8_t)(p[i].y >> 8);
  }
  // A finger resting still says the same thing fifty times a second.
  if (at != last_touch_len || memcmp(msg, last_touch, at)) {
    memcpy(last_touch, msg, at);
    last_touch_len = at;
    if (!send_all(net, s, msg, at))
      *failed = true;
  }
  return n;
}

// ── One session with the add-on ─────────────────────────────────────────
// Two threads, because one cannot keep up: while the main thread decodes a
// picture and waits for the display, nothing would read the socket, the
// board's TCP window fills and the add-on waits ("panel wait" in its stats).
// The reader only reads: whole packets go into SLOTS buffers, in order, and
// the main thread decodes, draws, plays and sends the touches meanwhile.
static const int SLOTS = 4;
struct Item {
  uint8_t slot, type;  // type CLOSED: the reader stopped (closed or failed)
  uint16_t x, y, w, h;
  uint32_t len;
};
static const uint8_t CLOSED = 0xEE;
static uint8_t *slot_mem[SLOTS];
struct Reader {
  const papp_if_net_t *net;
  papp_sock_t *sock;
  papp_queue_t *free_q, *ready_q;
  volatile bool stop;
  volatile int64_t heard;
};

// Reads exactly len bytes into to (NULL: drops them). False: closed, failed
// or told to stop.
static bool read_exact(Reader *r, uint8_t *to, size_t len) {
  uint8_t sink[1024];
  while (len) {
    if (r->stop)
      return false;
    size_t want = to ? len : (len < sizeof sink ? len : sizeof sink);
    int n = r->net->recv(r->sock, to ? to : sink, want, 100);
    if (n == PAPP_E_TIMEOUT)
      continue;
    if (n <= 0)  // 0: the add-on closed; below: the link failed
      return false;
    r->heard = papp_time_us();
    if (to)
      to += n;
    len -= (size_t)n;
    __atomic_add_fetch(&stat.bytes, (uint32_t)n, __ATOMIC_RELAXED);
  }
  return true;
}
static int reader_main(void *arg) {
  Reader *r = (Reader *)arg;
  uint8_t header[HEADER];
  while (read_exact(r, header, HEADER)) {
    Item it{};
    it.type = header[2];
    it.x = (uint16_t)(header[4] | header[5] << 8);
    it.y = (uint16_t)(header[6] | header[7] << 8);
    it.w = (uint16_t)(header[8] | header[9] << 8);
    it.h = (uint16_t)(header[10] | header[11] << 8);
    uint32_t packed = header[12] | header[13] << 8 |
                      (uint32_t)header[14] << 16 | (uint32_t)header[15] << 24;
    it.len = packed >> 10;
    if (!it.len || it.type == TYPE_END)
      continue;  // a heartbeat, or nothing
    if (it.len > PAYLOAD_MAX || (it.type != TYPE_JPEG && it.type != TYPE_PCM)) {
      if (!read_exact(r, NULL, it.len))  // not ours, or too big: step over
        break;
      continue;
    }
    uint8_t slot;
    bool got = false;
    while (!r->stop && !(got = papp_queue_recv(r->free_q, &slot, 100)))
      ;
    if (!got)
      break;
    if (!read_exact(r, slot_mem[slot], it.len)) {
      papp_queue_send(r->free_q, &slot, 0);
      break;
    }
    it.slot = slot;
    papp_queue_send(r->ready_q, &it, PAPP_WAIT_FOREVER);
  }
  Item end{};
  end.type = CLOSED;
  papp_queue_send(r->ready_q, &end, PAPP_WAIT_FOREVER);
  return 0;
}

// Returns true when the app should end (HOME, or three fingers).
static bool serve(const papp_if_net_t *net, papp_sock_t *s) {
  net->set_opt(s, PAPP_SO_NODELAY, 1);
  net->set_opt(s, PAPP_SO_KEEPALIVE, 10);
  // What a Portall panel says first: awake, 16-bit colour, sound at 48 kHz.
  const uint8_t hello[] = {'S', 1, 'C', 16, 'A', 48, 0};
  if (!send_all(net, s, hello, sizeof hello))
    return false;
  last_touch_len = 0;

  static Reader r;
  r.net = net;
  r.sock = s;
  r.stop = false;
  r.heard = papp_time_us();
  r.free_q = papp_queue_create(SLOTS, 1);
  r.ready_q = papp_queue_create(SLOTS + 1, sizeof(Item));  // + the CLOSED
  for (uint8_t i = 0; i < SLOTS; i++)
    papp_queue_send(r.free_q, &i, 0);
  papp_thread_cfg_t cfg{};
  cfg.name = "portall_rx";
  cfg.stack_size = 8192;
  cfg.prio = PAPP_PRIO_HIGH;
  cfg.core = -1;
  papp_thread_t *reader = papp_thread_create(reader_main, &r, &cfg);
  if (!reader) {
    papp_queue_destroy(r.free_q);
    papp_queue_destroy(r.ready_q);
    return false;
  }

  bool changed = false, failed = false, closed = false, quit = false;
  bool sized = false;
  int64_t presented = 0, three_since = 0, four_since = 0;
  bool four_done = false;
  stats_since = papp_time_us();
  while (!failed && !closed && !(quit = papp_exit_requested())) {
    // Everything that has arrived, so the rectangles of one picture are
    // presented together; wait a little when nothing has.
    Item got[SLOTS + 1];
    int n = 0;
    if (papp_queue_recv(r.ready_q, &got[0], changed ? 0 : 4))
      for (n = 1; n < SLOTS + 1 && papp_queue_recv(r.ready_q, &got[n], 0); n++)
        ;
    // A whole picture makes everything drawn before it pointless: decode
    // only from the newest one. Sound is played whatever comes after it.
    int from = 0;
    for (int i = 0; i < n; i++)
      if (got[i].type == TYPE_JPEG && got[i].x == 0 && got[i].y == 0 &&
          got[i].w == W && got[i].h == H)
        from = i;
    for (int i = 0; i < n; i++) {
      Item &it = got[i];
      if (it.type == CLOSED) {
        closed = true;
        continue;
      }
      // The size comes from the first picture of the session, which the
      // add-on always sends whole. Any later picture at 0,0 may be a mere
      // rectangle of the top left corner, and is never taken for a size.
      bool first = it.type == TYPE_JPEG && !sized;
      if (first)
        sized = true;
      if (first && it.x == 0 && it.y == 0 && (it.w != W || it.h != H) &&
          it.w <= disp.width && it.h <= disp.height && it.w >= 64 &&
          it.h >= 64) {
        papp_log("Portall: pictures are %ux%u, drawn on a %dx%d panel", it.w,
                 it.h, disp.width, disp.height);
        if (!make_surface(it.w, it.h)) {
          papp_log("Portall: no surface of that size");
          closed = true;
        }
      }
      if (it.type == TYPE_JPEG) {
        if (i >= from)
          changed |= draw_jpeg(slot_mem[it.slot], it.len, it.x, it.y, it.w, it.h);
        else
          stat.dropped++;
      } else
        play(slot_mem[it.slot], it.len, it.w ? it.w : 1, it.h ? it.h : 48000);
      papp_queue_send(r.free_q, &it.slot, 0);
    }
    int64_t now = papp_time_us();
    stats_tick(now, papp_queue_count(r.ready_q));
    if ((changed || (show_stats && now - presented > 1000000)) &&
        now - presented >= PRESENT_US) {
      int64_t t = papp_time_us();
      present();
      stat.present_us += papp_time_us() - t;
      stat.presents++;
      presented = now;
      changed = false;
    }
    int fingers = touches(net, s, &failed);
    // Four fingers held a second: the measurements on or off.
    if (fingers >= 4) {
      if (!four_since)
        four_since = now;
      else if (now - four_since >= 1000000 && !four_done) {
        show_stats = !show_stats;
        four_done = true;
        changed = true;
      }
    } else
      four_since = 0, four_done = false;
    if (fingers == 3) {
      if (!three_since)
        three_since = now;
      else if (now - three_since >= EXIT_HOLD_US) {
        quit = true;
        break;
      }
    } else
      three_since = 0;
    if (now - r.heard > SILENCE_US) {
      papp_log("Portall: nothing from the add-on for 30 s, waiting again");
      break;
    }
  }
  r.stop = true;
  // The reader may be waiting to hand over an item: take them until it ends.
  Item it;
  while (!papp_thread_join(reader, 20, NULL))
    while (papp_queue_recv(r.ready_q, &it, 0))
      if (it.type != CLOSED)
        papp_queue_send(r.free_q, &it.slot, 0);
  papp_queue_destroy(r.free_q);
  papp_queue_destroy(r.ready_q);
  return quit || papp_exit_requested();
}

static void free_slots() {
  for (int i = 0; i < SLOTS; i++)
    if (slot_mem[i]) {
      papp_free(slot_mem[i]);
      slot_mem[i] = NULL;
    }
}

int main(int, char **) {
  if (!open_screen()) {
    papp_log("Portall: no display");
    return -1;
  }
  const papp_if_net_t *net = papp_net();
  codec = papp_codc();
  if (!codec || !codec->jpeg_decode) {
    papp_ui_message("Portall",
                    "This launcher has no hardware JPEG decoder for apps.\n"
                    "Update the P4 Launcher to 0.37 or later.");
    return -1;
  }
  if (!net) {
    papp_ui_message("Portall", "This launcher has no network service.");
    return -1;
  }
  for (int i = 0; i < SLOTS; i++)
    if (!(slot_mem[i] = (uint8_t *)papp_alloc(PAYLOAD_MAX, PAPP_MEM_LARGE, 64)))
      return -1;
  fill(0, 0, W, H, BG);
  centred(H / 2, "Joining the network...", false, INK);
  present();
  if (net->up && net->up(20000) != PAPP_E_OK) {
    papp_ui_message("Portall",
                    "No network. Join a Wi-Fi network in Settings first.");
    free_slots();
    return -1;
  }
  papp_sock_t *listener = net->socket(PAPP_SOCK_TCP, NULL);
  if (listener)
    net->set_opt(listener, PAPP_SO_REUSEADDR, 1);  // back at once after a quit
  if (!listener || net->bind(listener, PORT) != PAPP_E_OK ||
      net->listen(listener, 1) != PAPP_E_OK) {
    papp_ui_message("Portall", "Port 5000 is not free on this device.");
    if (listener)
      net->close(listener);
    free_slots();
    return -1;
  }

  const char *status = "Not connected yet";
  bool quit = false;
  while (!quit && !papp_exit_requested()) {
    waiting_screen(net, status);
    papp_sock_t *client = NULL;
    while (!client && !papp_exit_requested()) {
      papp_addr_t from;
      int err = 0;
      client = net->accept(listener, &from, 50, &err);
      if (!client && button_pressed()) {
        quit = true;
        break;
      }
    }
    if (!client)
      break;
    papp_log("Portall: the add-on connected");
    quit = serve(net, client);
    net->close(client);
    if (audio) {
      papp_audio_close(audio);
      audio = NULL;
    }
    status = "The add-on disconnected. It reconnects by itself.";
    if (!quit && (W != disp.width || H != disp.height) &&
        !make_surface(disp.width, disp.height))
      break;
  }
  net->close(listener);
  free_slots();
  papp_disp_surface_destroy(surface);
  return 0;
}
