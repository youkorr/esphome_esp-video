// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
//
// The P4 Launcher's PAPP2 calls that p4launcher/portall/main.cpp makes, on
// Linux: a framebuffer in memory, BSD sockets, libjpeg for the hardware JPEG
// engine. Enough to run the app against the real add-on sender.
//   STUB_SECONDS   how long the app runs before papp_exit_requested()
//   STUB_TOUCH     "t0,t1,x,y": one finger at x,y between t0 and t1 seconds
//   STUB_FINGERS   "t0,t1,n": n fingers held between t0 and t1 seconds
//   STUB_DUMP      a PPM of the screen as last presented, written at exit
//   STUB_W/STUB_H  the display (default 1024x600)
//   STUB_DECODE_MS each decode takes at least this (the P4's engine: ~6-10)
//   STUB_PRESENT_MS each present waits this (a vsync: ~16)
//   STUB_RCVBUF    the accepted socket's receive buffer, in bytes
#include <papp/papp.h>
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdio.h>
#include <jpeglib.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
#include <chrono>
#include <condition_variable>
#include <deque>
#include <mutex>
#include <thread>
#include <vector>

static int64_t t0;
static double since() { return (papp_time_us() - t0) / 1e6; }
extern "C" {
int64_t papp_time_us(void) {
  timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (int64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}
void papp_delay_ms(uint32_t ms) { usleep(ms * 1000); }
bool papp_exit_requested(void) {
  const char *s = getenv("STUB_SECONDS");
  return s && since() > atof(s);
}
void papp_log(const char *fmt, ...) {
  va_list a;
  va_start(a, fmt);
  fprintf(stderr, "[app] ");
  vfprintf(stderr, fmt, a);
  fprintf(stderr, "\n");
  va_end(a);
}
void papp_ui_message(const char *t, const char *m) { papp_log("%s: %s", t, m); }
void *papp_alloc(size_t n, uint32_t, size_t align) {
  void *p = NULL;
  return posix_memalign(&p, align < 16 ? 16 : align, n) ? NULL : p;
}
void papp_free(void *p) { free(p); }

/* Display */
// buffers 2 as the launcher does it: lock() hands one buffer, present()
// shows it and the next lock() hands the other, as it was two presents ago.
struct papp_surface { uint16_t *buf[2], *shown; int w, h, nbuf, cur; };
static papp_surface surf;
static int presents;
bool papp_disp_info(papp_disp_info_t *o) {
  o->width = getenv("STUB_W") ? atoi(getenv("STUB_W")) : 1024;
  o->height = getenv("STUB_H") ? atoi(getenv("STUB_H")) : 600;
  o->refresh_hz = 60;
  t0 = t0 ? t0 : papp_time_us();
  return true;
}
papp_surface_t *papp_disp_surface_create(const papp_surface_cfg_t *c) {
  surf.w = c->width;
  surf.h = c->height;
  surf.nbuf = c->buffers > 1 ? 2 : 1;
  surf.cur = 0;
  for (int i = 0; i < surf.nbuf; i++)
    surf.buf[i] = (uint16_t *)calloc(surf.w * surf.h, 2);
  surf.shown = (uint16_t *)calloc(surf.w * surf.h, 2);
  return &surf;
}
void papp_disp_surface_destroy(papp_surface_t *s) {
  const char *dump = getenv("STUB_DUMP");
  if (dump) {
    FILE *f = fopen(dump, "wb");
    fprintf(f, "P6\n%d %d\n255\n", s->w, s->h);
    for (int i = 0; i < s->w * s->h; i++) {
      uint16_t v = s->shown[i];
      unsigned char rgb[3] = {(unsigned char)((v >> 11) << 3),
                              (unsigned char)(((v >> 5) & 63) << 2),
                              (unsigned char)((v & 31) << 3)};
      fwrite(rgb, 1, 3, f);
    }
    fclose(f);
  }
  fprintf(stderr, "[stub] %d presents\n", presents);
}
void *papp_disp_lock(papp_surface_t *s, int *stride) {
  *stride = s->w;
  return s->buf[s->cur];
}
static void stall(const char *var) {
  const char *v = getenv(var);
  if (v)
    usleep((useconds_t)(atof(v) * 1000));
}
// One buffer: the copy and the vsync happen inside present(). Two: the
// launcher hands the copy to a task of its own, and a present only waits for
// the one before it to be out (lx_comp.c present_pixels, s_idle).
static int64_t job_end;
int papp_disp_present(papp_surface_t *s) {
  const char *v = getenv("STUB_PRESENT_MS");
  int64_t cost = v ? (int64_t)(atof(v) * 1000) : 0;
  if (s->nbuf < 2) {
    stall("STUB_PRESENT_MS");
  } else {
    int64_t now = papp_time_us();
    if (job_end > now)
      usleep((useconds_t)(job_end - now));
    job_end = papp_time_us() + cost;
  }
  memcpy(s->shown, s->buf[s->cur], s->w * s->h * 2);
  s->cur = (s->cur + 1) % s->nbuf;
  presents++;
  return 0;
}
static int disp_w() { return getenv("STUB_W") ? atoi(getenv("STUB_W")) : 1024; }
static int disp_h() { return getenv("STUB_H") ? atoi(getenv("STUB_H")) : 600; }
static int touch_raw(papp_touch_point_t *p, int max);
// As lx_comp_touch_read: the panel's contacts in the surface's own pixels.
int papp_disp_touch(papp_surface_t *s, papp_touch_point_t *p, int max) {
  int n = touch_raw(p, max);
  for (int i = 0; i < n; i++) {
    p[i].x = (uint16_t)(p[i].x * s->w / disp_w());
    p[i].y = (uint16_t)(p[i].y * s->h / disp_h());
  }
  return n;
}
static int touch_raw(papp_touch_point_t *p, int max) {
  double t = since(), a, b;
  int x, y, n;
  const char *f = getenv("STUB_FINGERS");
  if (f && sscanf(f, "%lf,%lf,%d", &a, &b, &n) == 3 && t >= a && t < b) {
    for (int i = 0; i < n && i < max; i++)
      p[i] = {(uint16_t)(100 + 50 * i), 100, 30, (uint8_t)i, 0};
    return n < max ? n : max;
  }
  const char *s = getenv("STUB_TOUCH");
  if (s && sscanf(s, "%lf,%lf,%d,%d", &a, &b, &x, &y) == 4 && t >= a &&
      t < b && max > 0) {
    p[0] = {(uint16_t)x, (uint16_t)y, 30, 0, 0};
    return 1;
  }
  return 0;
}

/* Audio */
static size_t frames_played;
struct papp_audio_stream { int x; };
static papp_audio_stream_t stream;
papp_audio_stream_t *papp_audio_open(const papp_audio_cfg_t *c) {
  fprintf(stderr, "[stub] audio %u Hz, %u ch\n", c->rate, c->channels);
  return &stream;
}
void papp_audio_close(papp_audio_stream_t *) {
  fprintf(stderr, "[stub] %zu audio frames\n", frames_played);
}
size_t papp_audio_write(papp_audio_stream_t *, const void *, size_t f,
                        uint32_t) {
  frames_played += f;
  return f;
}

/* JPEG through libjpeg, refusing what the P4's engine refuses */
struct jerr { jpeg_error_mgr pub; jmp_buf jb; };
static void on_error(j_common_ptr c) { longjmp(((jerr *)c->err)->jb, 1); }
static int jpeg_info(const void *, size_t, uint16_t *, uint16_t *) {
  return PAPP_E_UNSUPPORTED;
}
static int decodes;
static int jpeg_decode(const void *jpg, size_t len, uint16_t *out, int stride,
                       size_t out_size, uint16_t *w, uint16_t *h) {
  jpeg_decompress_struct d;
  jerr e;
  d.err = jpeg_std_error(&e.pub);
  e.pub.error_exit = on_error;
  if (setjmp(e.jb)) {
    jpeg_destroy_decompress(&d);
    return PAPP_E_IO;
  }
  jpeg_create_decompress(&d);
  jpeg_mem_src(&d, (const unsigned char *)jpg, len);
  jpeg_read_header(&d, TRUE);
  if (d.image_width % 8 || d.image_height % 8) {
    jpeg_destroy_decompress(&d);
    return PAPP_E_UNSUPPORTED;
  }
  if (((size_t)(d.image_height - 1) * stride + d.image_width) * 2 > out_size) {
    jpeg_destroy_decompress(&d);
    return PAPP_E_LIMIT;
  }
  d.out_color_space = JCS_RGB;
  jpeg_start_decompress(&d);
  unsigned char *row = (unsigned char *)malloc(d.output_width * 3);
  while (d.output_scanline < d.output_height) {
    uint16_t *o = out + d.output_scanline * stride;
    jpeg_read_scanlines(&d, &row, 1);
    for (unsigned i = 0; i < d.output_width; i++)
      o[i] = (uint16_t)((row[i * 3] >> 3) << 11 | (row[i * 3 + 1] >> 2) << 5 |
                        row[i * 3 + 2] >> 3);
  }
  free(row);
  if (w) *w = d.output_width;
  if (h) *h = d.output_height;
  jpeg_finish_decompress(&d);
  jpeg_destroy_decompress(&d);
  decodes++;
  stall("STUB_DECODE_MS");
  return PAPP_E_OK;
}
static papp_if_codc_t codc;
const papp_if_codc_t *papp_codc(void) {
  codc.jpeg_info = jpeg_info;
  codc.jpeg_decode = jpeg_decode;
  return &codc;
}

/* Network over BSD sockets */
struct papp_sock { int fd; };
static int up(uint32_t) { return PAPP_E_OK; }
static void info(papp_net_info_t *o) {
  memset(o, 0, sizeof *o);
  o->ip[0] = 127; o->ip[3] = 1;
}
static papp_sock_t *sock_new(int type, int *) {
  auto *s = new papp_sock;
  s->fd = socket(AF_INET, type == PAPP_SOCK_TCP ? SOCK_STREAM : SOCK_DGRAM, 0);
  return s;
}
static int bind_(papp_sock_t *s, uint16_t port) {
  sockaddr_in a{};
  a.sin_family = AF_INET;
  a.sin_port = htons(port);
  a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  return bind(s->fd, (sockaddr *)&a, sizeof a) ? PAPP_E_IO : PAPP_E_OK;
}
static int listen_(papp_sock_t *s, int n) {
  return listen(s->fd, n) ? PAPP_E_IO : PAPP_E_OK;
}
static bool ready(int fd, int ev, uint32_t ms) {
  pollfd p{fd, (short)ev, 0};
  return poll(&p, 1, (int)ms) > 0;
}
static papp_sock_t *accept_(papp_sock_t *s, papp_addr_t *, uint32_t ms,
                            int *err) {
  if (!ready(s->fd, POLLIN, ms)) {
    if (err) *err = PAPP_E_TIMEOUT;
    return NULL;
  }
  int fd = accept(s->fd, NULL, NULL);
  if (fd < 0) return NULL;
  if (getenv("STUB_RCVBUF")) {
    int v = atoi(getenv("STUB_RCVBUF"));
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &v, sizeof v);
  }
  auto *c = new papp_sock;
  c->fd = fd;
  return c;
}
static int send_(papp_sock_t *s, const void *b, size_t n, uint32_t ms) {
  if (!ready(s->fd, POLLOUT, ms)) return PAPP_E_TIMEOUT;
  ssize_t r = send(s->fd, b, n, MSG_NOSIGNAL);
  return r < 0 ? PAPP_E_RESET : (int)r;
}
static int recv_(papp_sock_t *s, void *b, size_t n, uint32_t ms) {
  if (!ready(s->fd, POLLIN, ms)) return PAPP_E_TIMEOUT;
  ssize_t r = recv(s->fd, b, n, 0);
  return r < 0 ? PAPP_E_RESET : (int)r;
}
static int set_opt(papp_sock_t *s, int opt, int v) {
  if (opt == PAPP_SO_REUSEADDR)
    setsockopt(s->fd, SOL_SOCKET, SO_REUSEADDR, &v, sizeof v);
  if (opt == PAPP_SO_NODELAY)
    setsockopt(s->fd, IPPROTO_TCP, TCP_NODELAY, &v, sizeof v);
  return PAPP_E_OK;
}
static void close_(papp_sock_t *s) { close(s->fd); delete s; }
static papp_if_net_t net;
const papp_if_net_t *papp_net(void) {
  net.up = up;
  net.info = info;
  net.socket = sock_new;
  net.bind = bind_;
  net.listen = listen_;
  net.accept = accept_;
  net.send = send_;
  net.recv = recv_;
  net.set_opt = set_opt;
  net.close = close_;
  return &net;
}

/* Threads and queues */
struct papp_thread {
  std::thread t;
  std::mutex m;
  std::condition_variable cv;
  bool done = false;
  int code = 0;
};
papp_thread_t *papp_thread_create(papp_thread_fn_t fn, void *arg,
                                  const papp_thread_cfg_t *) {
  auto *t = new papp_thread;
  t->t = std::thread([t, fn, arg] {
    int c = fn(arg);
    std::lock_guard<std::mutex> g(t->m);
    t->code = c;
    t->done = true;
    t->cv.notify_all();
  });
  return t;
}
bool papp_thread_join(papp_thread_t *t, uint32_t ms, int *code) {
  {
    std::unique_lock<std::mutex> g(t->m);
    if (!t->cv.wait_for(g, std::chrono::milliseconds(ms), [t] { return t->done; }))
      return false;
  }
  t->t.join();
  if (code) *code = t->code;
  delete t;
  return true;
}
struct papp_queue {
  std::mutex m;
  std::condition_variable cv;
  std::deque<std::vector<uint8_t>> items;
  uint32_t length, size;
};
papp_queue_t *papp_queue_create(uint32_t length, uint32_t size) {
  auto *q = new papp_queue;
  q->length = length;
  q->size = size;
  return q;
}
void papp_queue_destroy(papp_queue_t *q) { delete q; }
uint32_t papp_queue_count(papp_queue_t *q) {
  std::lock_guard<std::mutex> g(q->m);
  return (uint32_t)q->items.size();
}
bool papp_queue_send(papp_queue_t *q, const void *item, uint32_t ms) {
  std::unique_lock<std::mutex> g(q->m);
  auto room = [q] { return q->items.size() < q->length; };
  if (ms == PAPP_WAIT_FOREVER) q->cv.wait(g, room);
  else if (!q->cv.wait_for(g, std::chrono::milliseconds(ms), room)) return false;
  q->items.emplace_back((const uint8_t *)item, (const uint8_t *)item + q->size);
  q->cv.notify_all();
  return true;
}
bool papp_queue_recv(papp_queue_t *q, void *item, uint32_t ms) {
  std::unique_lock<std::mutex> g(q->m);
  auto some = [q] { return !q->items.empty(); };
  if (ms == PAPP_WAIT_FOREVER) q->cv.wait(g, some);
  else if (!q->cv.wait_for(g, std::chrono::milliseconds(ms), some)) return false;
  memcpy(item, q->items.front().data(), q->size);
  q->items.pop_front();
  q->cv.notify_all();
  return true;
}
}  // extern "C"
extern int main(int, char **);
