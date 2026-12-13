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
static const size_t PAYLOAD_MAX = 2u << 20;   // what a whole panel ever weighs
static const int64_t SILENCE_US = 30000000;   // the add-on beats every 3 s
static const int64_t EXIT_HOLD_US = 1500000;  // three fingers, as long as this
static const int64_t PRESENT_US = 16000;      // at most one present a frame

// ── Screen ──────────────────────────────────────────────────────────────
static papp_disp_info_t disp;
static papp_surface_t *surface;
static uint16_t *fb;  // the surface's own pixels: decoded straight into
static int stride;
static int W, H;

static bool open_screen() {
  if (!papp_disp_info(&disp))
    return false;
  W = disp.width;
  H = disp.height;
  papp_surface_cfg_t cfg{};
  cfg.width = (uint16_t)W;
  cfg.height = (uint16_t)H;
  cfg.format = PAPP_PIXFMT_RGB565;
  cfg.scale = PAPP_SCALE_NONE;
  cfg.buffers = 1;  // what a rectangle does not cover stays as it was
  surface = papp_disp_surface_create(&cfg);
  if (!surface)
    return false;
  fb = (uint16_t *)papp_disp_lock(surface, &stride);
  return fb != NULL;
}
static void present() {
  papp_disp_present(surface);
  fb = (uint16_t *)papp_disp_lock(surface, &stride);
}
static void fill(int x, int y, int w, int h, uint16_t c) {
  if (x < 0) { w += x; x = 0; }
  if (y < 0) { h += y; y = 0; }
  if (x + w > W) w = W - x;
  if (y + h > H) h = H - y;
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
  centred(H - 18, "Or hold three fingers on the screen, or press HOME", false,
          FAINT);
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

// ── Pictures ────────────────────────────────────────────────────────────
static const papp_if_codc_t *codec;
static unsigned refused;
static bool draw_jpeg(const uint8_t *jpg, size_t len, int x, int y, int w,
                      int h) {
  if (x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > W || y + h > H)
    return false;
  uint16_t *out = fb + y * stride + x;
  size_t room = ((size_t)(H - y) * stride - x) * 2;
  uint16_t dw = 0, dh = 0;
  int rc = codec->jpeg_decode(jpg, len, out, stride, room, &dw, &dh);
  if (rc != PAPP_E_OK || dw != w || dh != h) {
    if (!refused++)
      papp_log("Portall: a %dx%d picture was not decoded (%d)", w, h, rc);
    return false;
  }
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
static uint8_t *payload;

// Returns true when the app should end (HOME, or three fingers).
static bool serve(const papp_if_net_t *net, papp_sock_t *s) {
  net->set_opt(s, PAPP_SO_NODELAY, 1);
  net->set_opt(s, PAPP_SO_KEEPALIVE, 10);
  // What a Portall panel says first: awake, 16-bit colour, sound at 48 kHz.
  const uint8_t hello[] = {'S', 1, 'C', 16, 'A', 48, 0};
  if (!send_all(net, s, hello, sizeof hello))
    return false;
  last_touch_len = 0;

  uint8_t header[HEADER];
  size_t have = 0, want = HEADER, skip = 0;
  bool in_payload = false, changed = false, failed = false;
  unsigned type = 0, x = 0, y = 0, w = 0, h = 0;
  int64_t heard = papp_time_us(), presented = 0, three_since = 0;
  while (!papp_exit_requested() && !failed) {
    // Read whatever is waiting, a header or a payload at a time.
    for (int burst = 0; burst < 64; burst++) {
      int n;
      if (skip) {
        uint8_t sink[1024];
        n = net->recv(s, sink, skip < sizeof sink ? skip : sizeof sink, 0);
        if (n > 0)
          skip -= (size_t)n;
      } else {
        uint8_t *to = in_payload ? payload + have : header + have;
        n = net->recv(s, to, want - have, 0);
        if (n > 0)
          have += (size_t)n;
      }
      if (n == PAPP_E_TIMEOUT)
        break;
      if (n <= 0) {  // 0: the add-on closed; below: the link failed
        failed = true;
        break;
      }
      heard = papp_time_us();
      if (skip || have < want)
        continue;
      if (!in_payload) {
        type = header[2];
        x = header[4] | header[5] << 8;
        y = header[6] | header[7] << 8;
        w = header[8] | header[9] << 8;
        h = header[10] | header[11] << 8;
        uint32_t packed = header[12] | header[13] << 8 |
                          (uint32_t)header[14] << 16 |
                          (uint32_t)header[15] << 24;
        size_t len = packed >> 10;
        have = 0;
        want = HEADER;
        if (!len || type == TYPE_END)
          continue;
        if (len > PAYLOAD_MAX ||
            (type != TYPE_JPEG && type != TYPE_PCM)) {
          skip = len;  // not ours, or too big to hold: step over it
          continue;
        }
        in_payload = true;
        want = len;
        continue;
      }
      if (type == TYPE_JPEG)
        changed |= draw_jpeg(payload, want, (int)x, (int)y, (int)w, (int)h);
      else
        play(payload, want, w ? w : 1, h ? h : 48000);
      in_payload = false;
      have = 0;
      want = HEADER;
    }
    if (failed)
      break;

    int64_t now = papp_time_us();
    if (changed && now - presented >= PRESENT_US) {
      present();
      presented = now;
      changed = false;
    }
    int fingers = touches(net, s, &failed);
    if (fingers >= 3) {
      if (!three_since)
        three_since = now;
      else if (now - three_since >= EXIT_HOLD_US)
        return true;
    } else
      three_since = 0;
    if (now - heard > SILENCE_US) {
      papp_log("Portall: nothing from the add-on for 30 s, waiting again");
      break;
    }
    papp_delay_ms(1);
  }
  return papp_exit_requested();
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
  payload = (uint8_t *)papp_alloc(PAYLOAD_MAX, PAPP_MEM_LARGE, 64);
  if (!payload)
    return -1;
  fill(0, 0, W, H, BG);
  centred(H / 2, "Joining the network...", false, INK);
  present();
  if (net->up && net->up(20000) != PAPP_E_OK) {
    papp_ui_message("Portall",
                    "No network. Join a Wi-Fi network in Settings first.");
    papp_free(payload);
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
    papp_free(payload);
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
  }
  net->close(listener);
  papp_free(payload);
  papp_disp_surface_destroy(surface);
  return 0;
}
