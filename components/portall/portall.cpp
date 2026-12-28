// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
#include "portall.h"

#include "esphome/core/log.h"
#include "esphome/core/hal.h"
#include "esphome/core/version.h"

#include "esp_heap_caps.h"
#include "esp_timer.h"
#ifdef USE_LVGL
#include "esp_cache.h"
#include "esp_memory_utils.h"
#endif

#include <cmath>
#include <cstdio>
#include <cstring>

extern "C" {
#include "sdkconfig.h"
#include "freertos/task.h"
/* Both of these belong to being a USB DEVICE, and `usb: false` builds a board
 * that is not one -- see usb_descriptors.h, which keeps the wire format on the
 * other side of the same guard because the network path needs it. */
#if CONFIG_USB_DISPLAY_DEVICE
#include "esp_private/usb_phy.h"
#include "tusb.h"
#endif
#include "usb_descriptors.h"
}

namespace esphome {
namespace portall {

static const char *const TAG = "portall";

static constexpr uint32_t STATS_INTERVAL_MS = 5000;
// Long enough for a host to enumerate, load a driver and start it, short enough
// to be in the same screenful of log as the startup lines.
static constexpr uint32_t UNCLAIMED_WARNING_MS = 10000;
// Longer for a panel fed over the network, because the thing that feeds it
// starts with the house: Wi-Fi has to come up, then Home Assistant, then the
// add-on, then a browser. Ten seconds would say "nothing is feeding this
// panel" to somebody whose panel is about to light up perfectly.
static constexpr uint32_t UNFED_INFO_MS = 30000;
// How far the frame rate has to move before it is worth another line.
static constexpr float STATS_FPS_EPSILON = 1.0f;
// Silence longer than this is the host having stopped, not a gap between
// buffers. Half a second is far more than any scheduling hiccup and far less
// than a listener would notice.
static constexpr uint32_t AUDIO_IDLE_MS = 500;
// How long a transport that can be made to wait will wait for a free frame
// buffer. Long enough to ride out a burst -- a whole page arrives as several
// rectangles at once and the decoder is momentarily behind -- and short enough
// that a decoder which has genuinely stopped does not hold the socket shut.
static constexpr uint32_t FRAME_WAIT_MS = 250;
#ifdef USE_LVGL
// The longest the decoder waits for LVGL to finish drawing the last picture
// before it copies the next one anyway. A bound rather than a promise: an LVGL
// that is paused, or a canvas on a page nobody is showing, must not stop the
// decoder for good -- one picture a second is what it then gets.
static constexpr uint32_t CANVAS_WAIT_MS = 1000;
// Video mode (see portall.h): this many whole pictures, each within
// VIDEO_GAP_MS of the last, pause LVGL and send them straight to the display;
// VIDEO_LEAVE_MS with no whole picture gives LVGL back. Three at the rate a
// page moves is a tenth of a second -- a dashboard changing view gets a few
// whole pictures in a burst and may enter too, which costs nothing: they are
// drawn faster, and a second later LVGL redraws the same screen.
static constexpr uint8_t VIDEO_ENTER_PICTURES = 3;
static constexpr uint32_t VIDEO_GAP_MS = 250;
static constexpr uint32_t VIDEO_LEAVE_MS = 1000;
#endif

// TinyUSB's callbacks are plain C with no context argument, so the one instance
// has to be reachable from file scope. A second portall would need a second
// USB device controller, which the ESP32-P4 does not have; the Python side
// enforces a single instance.
static Portall *g_portall = nullptr;

#if CONFIG_USB_DISPLAY_DEVICE
extern "C" void tud_vendor_rx_cb(uint8_t itf, uint8_t const *buffer, uint16_t bufsize) {
  (void) buffer;
  (void) bufsize;
  if (g_portall != nullptr)
    g_portall->on_vendor_rx(itf);
}

// The device end of enumeration. Whether these fire at all is the difference
// between "the host never saw us" and "the host configured us and the sender
// is the problem", which nothing else here can tell apart.
extern "C" void tud_mount_cb(void) {
  // The speed the bus actually negotiated, which is not necessarily the one the
  // descriptors were built for: the endpoint sizes in tusb_config.h are fixed at
  // compile time, and a High-Speed bulk endpoint on a Full-Speed bus enumerates
  // fine and then never transfers anything. Say it out loud rather than leaving
  // a silent endpoint to be diagnosed from its absence.
  if (g_portall != nullptr)
    g_portall->set_configured();

  const tusb_speed_t speed = tud_speed_get();
  const char *speed_name = (speed == TUSB_SPEED_HIGH)   ? "High Speed"
                           : (speed == TUSB_SPEED_FULL) ? "Full Speed"
                                                        : "Low Speed";
  ESP_LOGI(TAG, "USB: configured by the host at %s", speed_name);

#if CONFIG_USB_DISPLAY_HIGH_SPEED
  const bool as_built = speed == TUSB_SPEED_HIGH;
#else
  const bool as_built = speed == TUSB_SPEED_FULL;
#endif
  if (!as_built) {
    ESP_LOGE(TAG,
             "USB: the bus is %s but this firmware was built with %u byte endpoints; "
             "no data will arrive. Check usb_speed: in the configuration.",
             speed_name, (unsigned) CFG_TUD_VENDOR_EPSIZE);
  }
}
extern "C" void tud_umount_cb(void) { ESP_LOGW(TAG, "USB: unconfigured"); }
extern "C" void tud_suspend_cb(bool remote_wakeup_en) {
  (void) remote_wakeup_en;
  ESP_LOGW(TAG, "USB: suspended by the host");
}
extern "C" void tud_resume_cb(void) { ESP_LOGI(TAG, "USB: resumed"); }

namespace {

void tusb_device_task(void *param) {
  (void) param;
  while (true)
    tud_task();
}

}  // namespace
#endif  // CONFIG_USB_DISPLAY_DEVICE

void Portall::setup() {
  if (this->display_ == nullptr) {
    this->mark_failed(LOG_STR("No display"));
    return;
  }
  g_portall = this;

  // Everything this component keeps lives in external RAM and is allocated
  // exactly once, here. Measuring the difference across setup() is the only
  // way to say how much: jpeg_alloc_decoder_mem() rounds to cache lines and
  // reports its own size, the accelerator's buffer is aligned by hand, and the
  // speaker's block buffer belongs to another file. A log showing free PSRAM
  // standing still while a video plays is showing exactly this -- allocated at
  // boot and reused for every frame, which is the point of it.
  const size_t psram_before = heap_caps_get_free_size(MALLOC_CAP_SPIRAM);

  jpeg_decode_engine_cfg_t engine_cfg = {};
  engine_cfg.intr_priority = 1;
  engine_cfg.timeout_ms = 50;
  esp_err_t err = jpeg_new_decoder_engine(&engine_cfg, &this->jpeg_);
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "jpeg_new_decoder_engine() failed: %s", esp_err_to_name(err));
    this->mark_failed(LOG_STR("JPEG decoder unavailable"));
    return;
  }

  // The decoder works in 16x16 minimum coded units and writes a whole number of
  // them, so it decodes a 1024x600 frame into 1024x608 and refuses a buffer
  // sized for 1024x600. Round both axes up; the real pixels stay at the top
  // left of that area, so drawing skips the padding rather than showing it.
  // Nothing configured means the host draws at the panel's own size.
  if (this->render_width_ == 0 || this->render_height_ == 0) {
    this->render_width_ = this->width_;
    this->render_height_ = this->height_;
  }
  this->scaling_ = this->render_width_ != this->width_ || this->render_height_ != this->height_;

  // The decoder writes what the host sent, which is the render size and not
  // the panel's.
  this->padded_width_ = (this->render_width_ + 15) & ~15;
  this->padded_height_ = (this->render_height_ + 15) & ~15;

  // The driver's own allocator: the decode output is written by DMA, so the
  // buffer has to sit on a cache line and occupy a whole number of them. It
  // reports back how much it really took, which is what the size check wants.
  jpeg_decode_memory_alloc_cfg_t out_cfg = {};
  out_cfg.buffer_direction = JPEG_DEC_ALLOC_OUTPUT_BUFFER;
  const size_t out_wanted = (size_t) this->padded_width_ * this->padded_height_ * this->bytes_per_pixel_;
  this->rgb_buffer_ = (uint8_t *) jpeg_alloc_decoder_mem(out_wanted, &out_cfg, &this->rgb_buffer_len_);
  if (this->rgb_buffer_ == nullptr) {
    ESP_LOGE(TAG, "Could not allocate the %u byte %s buffer", (unsigned) out_wanted,
             this->bytes_per_pixel_ == 3 ? "RGB888" : "RGB565");
    this->mark_failed(LOG_STR("RGB buffer allocation failed"));
    return;
  }

  // A quarter turn swaps what ends up on the panel; a half turn does not.
  const bool quarter_turn = this->rotation_ == 90 || this->rotation_ == 270;
  this->out_width_ = quarter_turn ? this->height_ : this->width_;
  this->out_height_ = quarter_turn ? this->width_ : this->height_;

  // The accelerator is needed for either job, and does both in one pass.
  if ((this->rotation_ != 0 || this->scaling_) && !this->allocate_rotation_()) {
    this->mark_failed(LOG_STR("Rotation setup failed"));
    return;
  }

#ifdef USE_LVGL
  // Video mode draws on the panel itself, so on a turned screen it needs the
  // accelerator plain mode uses. Without it the canvas still works; only
  // video stays at LVGL's pace.
  if (this->canvas_ != nullptr && this->lvgl_pause_ && this->canvas_rotation_ != 0 && !this->allocate_rotation_()) {
    ESP_LOGW(TAG, "No accelerator for the canvas's video mode; video will be drawn by LVGL");
    this->lvgl_pause_ = nullptr;
  }
#endif

  if (!this->allocate_frames_()) {
    this->mark_failed(LOG_STR("Frame buffer allocation failed"));
    return;
  }

#if CFG_TUD_MSC
  // Before tusb_init(): the host can ask for a sector as soon as it has
  // enumerated the drive.
  this->setup_sender_drive_();
#endif
#ifdef USE_TOUCHSCREEN
  if (this->touchscreen_ != nullptr)
    this->setup_touch_();
#endif
#ifdef USE_SPEAKER
  // The blocking buffer and the stream format, needed by both ways in.
  this->setup_speaker_();
#if CFG_TUD_AUDIO
  this->setup_uac_();
#endif
#endif
  this->setup_network_();

#if CONFIG_USB_DISPLAY_DEVICE
  // Device mode on the PHY that matches the speed the descriptors were built
  // for. TinyUSB does not set the PHY up itself.
  //
  // The ESP32-P4 has two internal Full-Speed PHYs and one High-Speed one, and
  // they are separate targets: USB_PHY_TARGET_INT is a Full-Speed PHY,
  // USB_PHY_TARGET_UTMI is the High-Speed one. Picking INT while tusb_config.h
  // declares a 512-byte bulk endpoint does not fail loudly -- the device
  // enumerates and the host configures it, because endpoint 0 is legal at
  // either speed -- but 512 is not a legal bulk packet size at Full Speed, so
  // the OUT pipe never carries a byte and the receive callback never fires.
  usb_phy_handle_t phy = nullptr;
  usb_phy_config_t phy_conf = {};
  phy_conf.controller = USB_PHY_CTRL_OTG;
  phy_conf.otg_mode = USB_OTG_MODE_DEVICE;
#if CONFIG_USB_DISPLAY_HIGH_SPEED
  phy_conf.target = USB_PHY_TARGET_UTMI;
#else
  phy_conf.target = USB_PHY_TARGET_INT;
#endif
  if (usb_new_phy(&phy_conf, &phy) != ESP_OK) {
    this->mark_failed(LOG_STR("USB PHY setup failed"));
    return;
  }
  if (!tusb_init()) {
    this->mark_failed(LOG_STR("tusb_init failed"));
    return;
  }

  // Priority 5 for the USB task: it has to keep draining the endpoint or the
  // host stalls. Core 1 keeps it and the decoder off the core ESPHome's loop
  // runs on.
  xTaskCreatePinnedToCore(tusb_device_task, "usbd", 4096, nullptr, 5, nullptr, 1);
#endif  // CONFIG_USB_DISPLAY_DEVICE
  // The draw task and the second decode buffer, before the decoder starts so
  // it never sees half a pipeline. See pipeline.cpp.
  this->setup_panel_buffers_();
  this->pipelined_ = this->start_pipeline_();
  // Priority 2 for the decoder: above ESPHome's loop (1), BELOW
  // micro_wake_word's inference (3). It was 4, and during a video it is busy
  // most of the time -- 30 whole panels a second at ~20 ms each is 60% of core
  // 1. The wake word's task is created with no affinity, and ESP-IDF pins a
  // task to whichever core it first uses the FPU on, so on about half of boots
  // it shares core 1 with this one, gets what is left, and its 120 ms ring
  // buffer overflows: "Not enough free bytes in ring buffer", from a panel
  // playing YouTube or Jellyfin. A missed wake word is a failure somebody
  // notices; a picture drawn a few milliseconds later is not.
#ifdef USE_PORTALL_VIDEO_TEST
  // The optional software decoder runs on this same task, never on the API loop.
  constexpr size_t decoder_stack = 16384;
#else
  constexpr size_t decoder_stack = 4096;
#endif
  if (xTaskCreatePinnedToCore(Portall::decode_task, "udisp", decoder_stack, this, 2, nullptr, 1) != pdPASS) {
    this->mark_failed(LOG_STR("Could not start the Portall decoder"));
    return;
  }

  const size_t psram_after = heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
  this->psram_taken_ = psram_before > psram_after ? psram_before - psram_after : 0;

  this->stats_since_ms_ = millis();
  this->started_ms_ = millis();
  ESP_LOGI(TAG, "USB extended screen ready: %ux%u, %u frame buffers of %u bytes", (unsigned) this->width_,
           (unsigned) this->height_, (unsigned) this->frame_buffer_count_, (unsigned) this->max_frame_bytes_);
}

bool Portall::allocate_rotation_() {
  ppa_client_config_t ppa_config = {};
  ppa_config.oper_type = PPA_OPERATION_SRM;
  ppa_config.max_pending_trans_num = 1;
  // Left at the driver's default until now, which is not a neutral choice on
  // this part: the accelerator and the display controller read the same
  // external memory, and a long burst holds it for longer at a time. See
  // set_ppa_burst.
  ppa_config.data_burst_length =
      this->ppa_burst_ >= 128 ? PPA_DATA_BURST_LENGTH_128 : PPA_DATA_BURST_LENGTH_64;
  esp_err_t err = ppa_register_client(&ppa_config, &this->ppa_client_);
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "ppa_register_client() failed: %s", esp_err_to_name(err));
    this->ppa_client_ = nullptr;
    return false;
  }

  // The accelerator writes this by DMA, so it wants a whole number of cache
  // lines starting on one.
  this->rot_buffer_len_ =
      ((size_t) this->out_width_ * this->out_height_ * this->bytes_per_pixel_ + 63) & ~(size_t) 63;
  this->rot_buffer_ = (uint8_t *) heap_caps_aligned_alloc(64, this->rot_buffer_len_, MALLOC_CAP_SPIRAM);
  if (this->rot_buffer_ == nullptr) {
    ESP_LOGE(TAG, "Could not allocate the %u byte rotation buffer", (unsigned) this->rot_buffer_len_);
    return false;
  }
  return true;
}

void Portall::place_(const Frame &frame, uint16_t &x, uint16_t &y, uint16_t &w, uint16_t &h) const {
  // The rectangle arrives in the host's coordinates, which are the render size
  // and not always the panel's. Bring it into panel coordinates first, because
  // the turn below is described against the panel.
  //
  // The division is exact by construction, not by luck: the configuration is
  // refused unless a tile-aligned coordinate lands on a whole panel pixel, so
  // there is no rounding here to accumulate into a seam. In 32 bits because
  // 1280 x 800 overflows 16 before the divide.
  const uint16_t fx = (uint16_t) ((uint32_t) frame.x * this->width_ / this->render_width_);
  const uint16_t fy = (uint16_t) ((uint32_t) frame.y * this->height_ / this->render_height_);
  const uint16_t fw = (uint16_t) ((uint32_t) frame.width * this->width_ / this->render_width_);
  const uint16_t fh = (uint16_t) ((uint32_t) frame.height * this->height_ / this->render_height_);

  // Turning the panel moves a rectangle as well as its contents. Everything
  // here is clockwise, the way a mounting is described.
  switch (this->rotation_) {
    case 90:
      x = (uint16_t) (this->height_ - fy - fh);
      y = fx;
      w = fh;
      h = fw;
      break;
    case 180:
      x = (uint16_t) (this->width_ - fx - fw);
      y = (uint16_t) (this->height_ - fy - fh);
      w = fw;
      h = fh;
      break;
    case 270:
      x = fy;
      y = (uint16_t) (this->width_ - fx - fw);
      w = fh;
      h = fw;
      break;
    default:
      x = fx;
      y = fy;
      w = fw;
      h = fh;
      break;
  }
}

bool Portall::rotate_(const Frame &frame, const uint8_t *decoded, uint16_t padded_width, uint16_t padded_height) {
  ppa_srm_rotation_angle_t angle;
  // The accelerator turns counter-clockwise; the configuration is clockwise,
  // the way a panel's mounting is described.
  switch (this->rotation_) {
    case 90:
      angle = PPA_SRM_ROTATION_ANGLE_270;
      break;
    case 180:
      angle = PPA_SRM_ROTATION_ANGLE_180;
      break;
    case 270:
      angle = PPA_SRM_ROTATION_ANGLE_90;
      break;
    default:
      // No turn at all is a legitimate reason to be here: the accelerator is
      // also what scales, and a panel drawn at its own size but rendered
      // smaller needs this pass without needing a rotation.
      if (!this->scaling_)
        return false;
      angle = PPA_SRM_ROTATION_ANGLE_0;
      break;
  }

  const bool quarter_turn = this->rotation_ == 90 || this->rotation_ == 270;
  // What comes out is the rectangle at the panel's scale, which is what will
  // be drawn; place_ works the destination out the same way.
  const uint16_t scaled_w = (uint16_t) ((uint32_t) frame.width * this->width_ / this->render_width_);
  const uint16_t scaled_h = (uint16_t) ((uint32_t) frame.height * this->height_ / this->render_height_);
  const uint16_t out_w = quarter_turn ? scaled_h : scaled_w;
  const uint16_t out_h = quarter_turn ? scaled_w : scaled_h;

  ppa_srm_oper_config_t srm = {};
  // The decoded rectangle sits at the top left of a buffer rounded up to whole
  // 16x16 units, so read it as a block out of the larger picture rather than
  // rotating the padding along with it.
  srm.in.buffer = decoded;
  srm.in.pic_w = padded_width;
  srm.in.pic_h = padded_height;
  srm.in.block_w = frame.width;
  srm.in.block_h = frame.height;
  srm.in.block_offset_x = 0;
  srm.in.block_offset_y = 0;
  // The same format in and out: the accelerator only turns and scales here.
  const ppa_srm_color_mode_t mode =
      this->bytes_per_pixel_ == 3 ? PPA_SRM_COLOR_MODE_RGB888 : PPA_SRM_COLOR_MODE_RGB565;
  srm.in.srm_cm = mode;

  srm.out.buffer = this->rot_buffer_;
  srm.out.buffer_size = this->rot_buffer_len_;
  srm.out.pic_w = out_w;
  srm.out.pic_h = out_h;
  srm.out.block_offset_x = 0;
  srm.out.block_offset_y = 0;
  srm.out.srm_cm = mode;

  srm.rotation_angle = angle;
  srm.scale_x = (float) this->width_ / (float) this->render_width_;
  srm.scale_y = (float) this->height_ / (float) this->render_height_;
  srm.mode = PPA_TRANS_MODE_BLOCKING;

  const uint32_t ppa_started = micros();
  esp_err_t err = ppa_do_scale_rotate_mirror(this->ppa_client_, &srm);
  this->ppa_us_ += micros() - ppa_started;
  if (err != ESP_OK) {
    if (!this->logged_rotate_error_) {
      this->logged_rotate_error_ = true;
      ESP_LOGE(TAG, "PPA rotation failed: %s (%ux%u out of %ux%u, into %ux%u, %u byte buffer)", esp_err_to_name(err),
               (unsigned) frame.width, (unsigned) frame.height, (unsigned) padded_width, (unsigned) padded_height,
               (unsigned) out_w, (unsigned) out_h, (unsigned) this->rot_buffer_len_);
    }
    return false;
  }
  return true;
}

bool Portall::allocate_frames_() {
  this->frames_ = new Frame[this->frame_buffer_count_];
  this->empty_queue_ = xQueueCreate(this->frame_buffer_count_, sizeof(Frame *));
#ifdef USE_PORTALL_VIDEO_TEST
  // One extra slot for the single local presentation command (a null Frame).
  this->filled_queue_ = xQueueCreate(this->frame_buffer_count_ + 1, sizeof(Frame *));
#else
  this->filled_queue_ = xQueueCreate(this->frame_buffer_count_, sizeof(Frame *));
#endif
  if (this->empty_queue_ == nullptr || this->filled_queue_ == nullptr)
    return false;

  // Same allocator for the compressed side: the decoder reads the bit stream by
  // DMA too, so these have the same cache alignment requirement as the output.
  jpeg_decode_memory_alloc_cfg_t in_cfg = {};
  in_cfg.buffer_direction = JPEG_DEC_ALLOC_INPUT_BUFFER;

  for (uint8_t i = 0; i < this->frame_buffer_count_; i++) {
    Frame *frame = &this->frames_[i];
    size_t allocated = 0;
    frame->data = (uint8_t *) jpeg_alloc_decoder_mem(this->max_frame_bytes_, &in_cfg, &allocated);
    if (frame->data == nullptr) {
      ESP_LOGE(TAG, "Could not allocate frame buffer %u of %u bytes", i, (unsigned) this->max_frame_bytes_);
      return false;
    }
    frame->capacity = this->max_frame_bytes_;
    Frame *ptr = frame;
    xQueueSend(this->empty_queue_, &ptr, 0);
  }
  return true;
}

Portall::Frame *Portall::take_empty_(uint32_t wait_ms) {
  Frame *frame = nullptr;
  if (xQueueReceive(this->empty_queue_, &frame, pdMS_TO_TICKS(wait_ms)) != pdTRUE)
    return nullptr;
  frame->received = 0;
  return frame;
}

void Portall::queue_filled_(Frame *frame) {
#ifdef USE_PORTALL_VIDEO_TEST
  // Keep the receiver draining whole packets during the switch. S1 forces
  // the sender to redraw its page instead of continuing with stale deltas.
  if (this->trial_.paused()) {
    xQueueSend(this->empty_queue_, &frame, 0);
    return;
  }
#endif
  if (xQueueSend(this->filled_queue_, &frame, 0) != pdTRUE)
    xQueueSend(this->empty_queue_, &frame, 0);
}

bool Portall::append_(Frame *frame, const uint8_t *data, size_t len) {
  if (len > 0 && frame->received + len <= frame->capacity) {
    memcpy(frame->data + frame->received, data, len);
    frame->received += len;
  } else if (len > 0) {
    // Overlong frame: keep counting so the stream stays in sync, but the
    // payload is no longer usable.
    frame->received += len;
  }
  return frame->received >= frame->total;
}

// ===========================================================================
// USB receive -- runs on the TinyUSB task
// ===========================================================================
// One chunk of the host's stream, whatever carried it here. The USB endpoint
// and any other transport hand bytes to this and nothing below cares which.
//
// This is a byte stream, not a sequence of messages, and the difference is the
// whole reason this function is a loop. A USB transfer usually did arrive with
// one frame in it, which let an earlier version read the header off the front
// of a chunk and hand the rest to the frame. TCP makes no such promise: a read
// can hold half a header, or the tail of one frame followed by the head of the
// next. Assume otherwise and the parser loses its place -- and there is no
// marker in this protocol to find it again with, so it stays lost. The visible
// result is a decoder complaining about impossible geometry, and a panel that
// freezes until something restarts the connection.
void Portall::feed_(const uint8_t *data, size_t len, bool may_wait) {
  if (len == 0)
    return;
  // Two transports can be active at once; a frame half assembled from one must
  // not have the other's bytes appended to it.
  LockGuard lock(this->feed_lock_);

  if (!this->logged_first_bytes_) {
    this->logged_first_bytes_ = true;
    ESP_LOGI(TAG, "First %u bytes from the host", (unsigned) len);
  }

  while (len > 0) {
    // Counting out a frame that cannot be kept. Only its own bytes: whatever
    // follows is the next header and belongs to the next pass.
    if (this->skipping_ > 0) {
      const size_t take = this->skipping_ < len ? this->skipping_ : len;
      this->skipping_ -= take;
      data += take;
      len -= take;
      continue;
    }

#ifdef USE_SPEAKER
    // Handing over samples, again only up to what the payload said. Nothing is
    // gathered here: audio is a stream, so a payload split across two reads is
    // two writes to the speaker and the split is invisible. That is why this
    // sits beside skipping_ rather than beside the frame filling below, which
    // has to hold a whole picture before it means anything.
    if (this->audio_want_ > 0) {
      const size_t take = this->audio_want_ < len ? this->audio_want_ : len;
      if (!may_wait || !this->split_audio_active_.load())
        this->on_audio_samples(data, take, this->pcm_channels_, this->pcm_rate_);
      this->audio_want_ -= take;
      data += take;
      len -= take;
      continue;
    }
#endif

    // Filling a frame, again only up to what it asked for.
    if (this->current_ != nullptr) {
      const size_t want = this->current_->total - this->current_->received;
      const size_t take = want < len ? want : len;
      if (this->append_(this->current_, data, take)) {
        this->queue_filled_(this->current_);
        this->current_ = nullptr;
      }
      data += take;
      len -= take;
      continue;
    }

    // Gathering a header, which may well be split across two reads.
    const size_t need = sizeof(udisp_frame_header_t) - this->header_len_;
    const size_t take = need < len ? need : len;
    memcpy(this->header_buf_ + this->header_len_, data, take);
    this->header_len_ += take;
    data += take;
    len -= take;
    if (this->header_len_ < sizeof(udisp_frame_header_t))
      return;  // the rest of it is in the next read
    this->header_len_ = 0;

    auto *header = (udisp_frame_header_t *) this->header_buf_;
    if (header->type == UDISP_TYPE_END) {
      // Not a frame: the host marking the end of what it was sending. Count its
      // payload out like any other and say nothing -- it is the protocol
      // working, not a rejection.
      this->skipping_ = header->payload_total;
      continue;
    }
#ifdef USE_SPEAKER
    if (header->type == UDISP_TYPE_PCM) {
      // Not a rectangle, so none of the geometry below applies: x and y mean
      // nothing and the length is what matters. Width carries how many
      // channels follow, and 0, which every sender before stereo sends, means
      // one; height carries the rate.
      const unsigned channels = header->width == 0 ? 1 : header->width;
      if (channels > PORTALL_AUDIO_MAX_CHANNELS) {
        if (!this->logged_bad_channels_) {
          this->logged_bad_channels_ = true;
          ESP_LOGW(TAG, "Ignoring sound with %u channels: this panel plays one or two", channels);
        }
        this->skipping_ = header->payload_total;
        continue;
      }
      this->pcm_channels_ = (uint8_t) channels;
      // Height is the other one: the sample rate, and 0 -- every sender
      // before this panel could ask for one -- means 48000.
      this->pcm_rate_ = header->height == 0 ? PORTALL_AUDIO_RATE : header->height;
      this->audio_want_ = header->payload_total;
      continue;
    }
#endif
    // Any rectangle that fits on the panel, not just the whole panel: a sender
    // that redraws only what changed sends small ones, and that is most of
    // where its speed comes from.
    const bool usable = header->type == UDISP_TYPE_JPG && header->width > 0 && header->height > 0 &&
                        header->x + header->width <= this->render_width_ &&
                        header->y + header->height <= this->render_height_ && header->payload_total > 0 &&
                        header->payload_total <= this->max_frame_bytes_;
    if (!usable) {
      // Silently dropping these is how a sender configured for the wrong size
      // looks exactly like a sender that is not running at all.
      if (!this->logged_bad_header_) {
        this->logged_bad_header_ = true;
        ESP_LOGW(TAG,
                 "Ignoring frames: host sends type=%u %ux%u at %u,%u of %u bytes, which is not a JPEG rectangle "
                 "inside %ux%u of at most %u bytes",
                 (unsigned) header->type, (unsigned) header->width, (unsigned) header->height, (unsigned) header->x,
                 (unsigned) header->y, (unsigned) header->payload_total, (unsigned) this->render_width_,
                 (unsigned) this->render_height_, (unsigned) this->max_frame_bytes_);
      }
      // Best effort: if the length is plausible this stays in step, and if it
      // is not there was nothing to stay in step with.
      this->skipping_ = header->payload_total;
      continue;
    }

    // Wait for a buffer where waiting is possible. Not reading the socket for a
    // moment is all the flow control this needs -- the sender blocks, catches
    // up and carries on -- and it costs nothing, where throwing the rectangle
    // away costs the pixels under it until the next full redraw. A whole page
    // arrives as a burst of rectangles and the decoder is briefly behind by
    // definition; that is the moment this matters most.
    Frame *frame = this->take_empty_(may_wait ? FRAME_WAIT_MS : 0);
    if (frame == nullptr) {
      // Nothing free, and nothing to be done about it: count this frame out so
      // the next header is recognised rather than being read out of the middle
      // of a payload.
      this->frames_dropped_++;
      this->dropped_no_buffer_++;
      this->skipping_ = header->payload_total;
      continue;
    }
    frame->x = header->x;
    frame->y = header->y;
    frame->width = header->width;
    frame->height = header->height;
    frame->id = header->frame_id;
    frame->total = header->payload_total;
    frame->paced = may_wait;
    this->current_ = frame;
  }
}

void Portall::on_vendor_rx(uint8_t itf) {
#if CONFIG_USB_DISPLAY_DEVICE
  static uint8_t rx_buf[CFG_TUD_VENDOR_EPSIZE];

  while (tud_vendor_n_available(itf)) {
    int read = tud_vendor_n_read(itf, rx_buf, sizeof(rx_buf));
    if (read <= 0)
      break;
    this->feed_(rx_buf, (size_t) read);
  }
#else
  /* Nothing calls this without TinyUSB -- it is TinyUSB's own callback that
   * does. The definition stays so the declaration in the header needs no
   * guard of its own; CFG_TUD_VENDOR_EPSIZE would not be a number here. */
  (void) itf;
#endif
}

// ===========================================================================
// Decode and draw -- its own task, never ESPHome's loop
// ===========================================================================
void Portall::decode_task(void *param) { static_cast<Portall *>(param)->run_decode_task(); }

void Portall::run_decode_task() {
  jpeg_decode_cfg_t decode_cfg = {};
  // RGB888 when the display is drawn in 24 bits. BGR element order for both:
  // it puts the lowest-addressed byte at blue, which is the little-endian
  // layout esp_lcd's RGB565 and RGB888 frame buffers both read.
  decode_cfg.output_format =
      this->bytes_per_pixel_ == 3 ? JPEG_DECODE_OUT_FORMAT_RGB888 : JPEG_DECODE_OUT_FORMAT_RGB565;
  decode_cfg.rgb_order = JPEG_DEC_RGB_ELEMENT_ORDER_BGR;

  bool canvas_mode = false;
#ifdef USE_LVGL
  canvas_mode = this->canvas_ != nullptr;
#endif

  while (true) {
    Frame *frame = nullptr;
    // In canvas mode the decoder also has to notice when a video has STOPPED,
    // which is an absence of pictures, so it does not wait for ever.
    if (xQueueReceive(this->filled_queue_, &frame, canvas_mode ? pdMS_TO_TICKS(100) : portMAX_DELAY) != pdTRUE) {
#ifdef USE_LVGL
      if (canvas_mode)
        this->video_check_leave_();
#endif
      continue;
    }
#ifdef USE_LVGL
    if (canvas_mode)
      this->video_check_leave_();
#endif

#ifdef USE_PORTALL_VIDEO_TEST
    if (frame == nullptr) {
      const char *result = this->run_video_test_();
      this->trial_.finish(result);
      this->status_pending_ = true;
      ESP_LOGI(TAG, "Guition H.264: %s", result);
      continue;
    }
#endif

    // A host that sends faster than this board can draw is not doing anything
    // wrong -- it has no way to know -- but decoding and rotating a frame that
    // is already stale spends the memory bandwidth the audio needs. Turn it
    // away before any of that work happens, rather than after.
    //
    // Only a whole-panel frame, though, and only from a transport that cannot
    // be asked to wait.
    //
    // A whole-panel frame is a complete picture and the next one replaces it
    // entirely, so dropping one costs a moment of smoothness and nothing else.
    // A smaller rectangle is the opposite: it is the only place its pixels will
    // ever be sent, because a sender that redraws what changed does not repeat
    // what did not. Drop one of those and the area under it keeps the previous
    // page until some later full redraw -- two screens on top of each other,
    // and a wait to come back.
    //
    // And over a socket even a whole-panel frame is worth keeping, because the
    // sender there believes what it sent was drawn and will not send it again:
    // it moves on to the next difference. Turning one away leaves the panel a
    // picture behind with nothing to correct it. Not reading the socket for a
    // moment says "slow down" without losing anything, which is what the wait
    // for a free buffer already does.
    const bool whole_panel = frame->width >= this->render_width_ && frame->height >= this->render_height_;
    //
    // The unit being limited is the picture, not the rectangle. A sender that
    // redraws only what changed splits one picture across several rectangles,
    // all carrying the same identifier; deciding on each of them separately
    // would draw the first and discard the rest, leaving half an update on the
    // panel. So once a picture is admitted the rest of it follows, and once one
    // is turned away the rest of it goes with it.
    bool too_soon = whole_panel && !frame->paced && this->min_frame_interval_ms_ != 0 &&
                    millis() - this->last_draw_ms_ < this->min_frame_interval_ms_;
    if (frame->id == this->drawing_frame_id_) {
      too_soon = false;
    } else if (frame->id == this->gated_frame_id_) {
      too_soon = true;
    }
    if (too_soon) {
      this->gated_frame_id_ = frame->id;
      this->frames_dropped_++;
      this->dropped_too_soon_++;
      xQueueSend(this->empty_queue_, &frame, 0);
      continue;
    }
    this->drawing_frame_id_ = frame->id;

    // The decoder rounds each rectangle up to whole 16x16 units, so the stride
    // follows the rectangle's own width, not the panel's. The buffer is sized
    // for a full-panel rectangle, which is the largest one that can arrive.
    const uint16_t padded_w = (frame->width + 15) & ~15;
    const uint16_t padded_h = (frame->height + 15) & ~15;

    uint8_t *decode_into = this->rgb_buffer_;
    size_t decode_room = this->rgb_buffer_len_;
#ifdef USE_LVGL
    // A TEST, like the rest of canvas mode. With two canvas buffers, a picture
    // that covers the whole canvas -- which is every picture of a video -- is
    // decoded straight into the one LVGL is not showing, and the loop hands it
    // to LVGL afterwards: no copy, and the decoder works on the next picture
    // while LVGL draws this one. Anything smaller is decoded as before and
    // copied into the one being shown. Nothing is written anywhere while a
    // finished picture is still waiting to be handed over, because until then
    // the buffer that is about to become the back is the one LVGL reads.
    bool direct = false;
    // Video mode: LVGL is paused and this task draws on the display itself.
    bool video = false;
    if (this->canvas_ != nullptr) {
      if (!this->canvas_settle_()) {
        this->frames_dropped_++;
        this->dropped_no_buffer_++;
        xQueueSend(this->empty_queue_, &frame, 0);
        continue;
      }
      video = this->video_.load() == VIDEO_ON;
      // Canvas mode refuses rotation: and render sizes, so the picture is the
      // canvas's own size; the accelerator, when there is one, is video mode's.
      direct = this->canvas_zero_copy_() && this->rotation_ == 0 && !this->scaling_ && frame->x == 0 &&
               frame->y == 0 && frame->width == this->out_width_ && frame->height == this->out_height_;
      if (direct) {
        decode_into = this->canvas_back_();
        decode_room = this->canvas_pair_len_;
      }
    }
#endif
    uint8_t *panel_frame = nullptr;
    if (!canvas_mode)
      panel_frame = this->acquire_panel_frame_(*frame, decode_room);
    // Plain mode decodes into whichever buffer the display is not reading.
    // With one buffer that is always the same one, and it is free: the draw
    // that read it ran on this task and finished before this line.
    if (!canvas_mode)
      decode_into = panel_frame != nullptr ? panel_frame : this->take_decode_buffer_();
    uint32_t out_size = 0;
    const uint32_t decode_started = micros();
    esp_err_t err = jpeg_decoder_process(this->jpeg_, &decode_cfg, frame->data, frame->received, decode_into,
                                         decode_room, &out_size);
    this->decode_us_ += micros() - decode_started;
    this->frames_decoded_++;
    if (err != ESP_OK) {
      this->frames_dropped_++;
      this->dropped_decode_++;
      // Every frame failing looks exactly like no frame arriving, because the
      // statistics below only run once something has been drawn. Say it once.
      if (!this->logged_decode_error_) {
        this->logged_decode_error_ = true;
        ESP_LOGE(TAG, "JPEG decode failed: %s (%u bytes in, %ux%u into a %u byte buffer)", esp_err_to_name(err),
                 (unsigned) frame->received, (unsigned) frame->width, (unsigned) frame->height,
                 (unsigned) this->rgb_buffer_len_);
      }
      if (panel_frame != nullptr)
        this->cancel_panel_frame_(panel_frame);
      else if (!canvas_mode)
        this->give_back_(decode_into);
    }
#ifdef USE_LVGL
    else if (canvas_mode) {
      // Before the clock starts: the wait is LVGL's time, not the copy's.
      // Not in video mode, where LVGL is paused and draws nothing to wait for.
      if (!video)
        this->canvas_wait_(frame->id);
      const uint32_t start = micros();
      uint16_t dst_x, dst_y, dst_w, dst_h;
      this->place_(*frame, dst_x, dst_y, dst_w, dst_h);
      // Canvas mode refuses rotation and render sizes, so what was decoded is
      // drawn as it stands; the accelerator, when there is one, is video
      // mode's own, inside video_draw_().
      const uint8_t *pixels = this->rgb_buffer_;
      const int x_pad = padded_w - frame->width;
      if (video) {
        // Kept in the canvas as well, so LVGL has the newest picture when it
        // resumes, then sent to the display the way plain mode sends it.
        bool drawn;
        if (direct) {
          this->video_back_ready_ = true;
          drawn = this->video_draw_(decode_into, this->padded_width_, this->padded_height_, 0, 0, frame->width,
                                    frame->height);
        } else {
          this->copy_into_back_(pixels, dst_x, dst_y, dst_w, dst_h, dst_w + x_pad);
          drawn = this->video_draw_(pixels, padded_w, padded_h, dst_x, dst_y, frame->width, frame->height);
        }
        if (drawn)
          this->video_drawn_++;
      } else if (direct) {
        // Already where LVGL will read it; the loop does the rest.
        this->canvas_publish_();
      } else {
        // Into LVGL's buffer, not onto the panel: LVGL owns the display in
        // this mode and composes the canvas with whatever else is on screen.
        this->copy_to_canvas_(pixels, dst_x, dst_y, dst_w, dst_h, dst_w + x_pad);
      }
      this->draw_us_ += micros() - start;
      this->video_note_(direct);
      this->note_drawn_(*frame, dst_x, dst_y, dst_w, dst_h);
    }
#endif
    else if (panel_frame != nullptr) {
      this->present_panel_frame_(*frame, panel_frame);
    } else {
      // To the draw task, which draws it while this one decodes the next --
      // or drawn right here when there is no draw task.
      this->hand_over_(*frame, decode_into, padded_w, padded_h);
    }

    // The compressed picture is finished with as soon as it is decoded,
    // whichever task draws it: the socket may fill this buffer again now.
    xQueueSend(this->empty_queue_, &frame, 0);

    // With a draw task the line is that task's: it is what finishes pictures.
    if (!this->pipelined_ || panel_frame != nullptr)
      this->report_stats_();
  }
}

void Portall::draw_decoded_(const Frame &frame, const uint8_t *decoded, uint16_t padded_width,
                            uint16_t padded_height) {
  // What the decoder writes is what the display is told it is, so mipi_dsi
  // copies it as it stands rather than converting pixel by pixel.
  const display::ColorBitness bitness =
      this->bytes_per_pixel_ == 3 ? display::COLOR_BITNESS_888 : display::COLOR_BITNESS_565;
  const uint32_t start = micros();
  // The decoded rows are padded_width wide even when fewer pixels are wanted;
  // x_pad tells the display to skip the difference at the end of each line.
  // When the width is already a multiple of 16 there is no padding, and this
  // stays on mipi_dsi's single-transfer path instead of one DMA per line. The
  // rotated buffer never has any.
  uint16_t dst_x, dst_y, dst_w, dst_h;
  this->place_(frame, dst_x, dst_y, dst_w, dst_h);

  const uint8_t *pixels = decoded;
  int x_pad = padded_width - frame.width;
  if (this->ppa_client_ != nullptr) {
    // Drawing the unrotated buffer instead would be worse than dropping the
    // frame: after a quarter turn the axes are swapped, so it would go to the
    // panel at the wrong shape and in the wrong place.
    if (!this->rotate_(frame, decoded, padded_width, padded_height)) {
      this->frames_dropped_++;
      this->dropped_rotate_++;
      return;
    }
    pixels = this->rot_buffer_;
    x_pad = 0;
  }
  // Since ESPHome 2026.11 the ColorOrder overload is the per-pixel fallback,
  // not mipi_dsi's block transfer. With update_interval: never those pixels
  // stay in its software buffer and never reach the panel.
  this->display_->draw_pixels_at(dst_x, dst_y, dst_w, dst_h, pixels,
#if ESPHOME_VERSION_CODE < VERSION_CODE(2026, 11, 0)
                                 display::COLOR_ORDER_RGB,
#endif
                                 bitness, false, 0, 0, x_pad);
  this->draw_us_ += micros() - start;
  this->note_drawn_(frame, dst_x, dst_y, dst_w, dst_h);
}

void Portall::note_drawn_(const Frame &frame, uint16_t x, uint16_t y, uint16_t w, uint16_t h) {
#ifdef USE_PORTALL_VIDEO_TEST
  this->trial_.host_drawn(x == 0 && y == 0 && w == this->width_ && h == this->height_);
#endif
  this->frames_drawn_++;
  this->last_draw_ms_ = millis();
  this->last_frame_w_ = frame.width;
  this->last_frame_h_ = frame.height;
  if (!this->logged_first_frame_) {
    this->logged_first_frame_ = true;
    ESP_LOGI(TAG, "First frame from the host: %u bytes compressed, %ux%u at %u,%u, drawn as %ux%u at %u,%u",
             (unsigned) frame.received, (unsigned) frame.width, (unsigned) frame.height, (unsigned) frame.x,
             (unsigned) frame.y, (unsigned) w, (unsigned) h, (unsigned) x, (unsigned) y);
  }
}

void Portall::report_stats_() {
  const uint32_t elapsed = millis() - this->stats_since_ms_;
  if (elapsed < STATS_INTERVAL_MS || this->frames_drawn_ == 0)
    return;
  const float fps = this->frames_drawn_ * 1000.0f / elapsed;
  // A steady stream says the same thing every five seconds forever, which
  // buries anything worth reading. Report the first measurement, then only
  // when the rate has actually moved -- or when frames start or stop being
  // lost, which is a change of state rather than a running commentary. A host
  // sending faster than this can draw loses frames continuously and perfectly
  // normally; saying so every five seconds is noise.
  const bool dropping = this->frames_dropped_ > 0;
  // Taken whatever is printed, so a window that says nothing does not leave
  // its decodes to be divided into the next one's.
  const uint32_t decoded = this->frames_decoded_.exchange(0);
  const uint32_t decode_us = this->decode_us_.exchange(0);
  const uint32_t waited_us = this->decode_waited_us_.exchange(0);
  if (!this->logged_stats_ || dropping != this->was_dropping_ || fabsf(fps - this->last_fps_) >= STATS_FPS_EPSILON) {
    // The decode beside the draw, so the line says how a picture's time
    // splits -- and with the two overlapped, how long the decoder stood
    // waiting for the display, which says which of them sets the rate.
    char waited[56] = "";
    if (this->pipelined_)
      snprintf(waited, sizeof(waited), ", decoder waited %u ms/s for the display", (unsigned) (waited_us / elapsed));
    ESP_LOGD(TAG,
             "%ux%u @ %.1f fps, %u us/decode, %u us/draw (%u in the PPA at %u-byte bursts)%s, "
             "%u dropped (%u no buffer, %u too soon, %u decode, %u rotate)",
             (unsigned) this->last_frame_w_, (unsigned) this->last_frame_h_, fps,
             (unsigned) (decoded > 0 ? decode_us / decoded : 0), (unsigned) (this->draw_us_ / this->frames_drawn_),
             (unsigned) (this->ppa_us_ / this->frames_drawn_), (unsigned) this->ppa_burst_, waited,
             (unsigned) this->frames_dropped_, (unsigned) this->dropped_no_buffer_,
             (unsigned) this->dropped_too_soon_, (unsigned) this->dropped_decode_, (unsigned) this->dropped_rotate_);
#ifdef USE_LVGL
    // The canvas's own cost, beside the copy the line above counts: how
    // long the decoder stood waiting for LVGL to draw what it was given.
    // Near a second a second is LVGL, not the network, setting the rate.
    // And how many pictures went into the canvas without a copy: every
    // whole one, when the two buffers could be had. None at all means the
    // mode is copying, and the boot log says why.
    if (this->canvas_ != nullptr)
      ESP_LOGD(TAG,
               "  waited %u ms/s for LVGL to draw the canvas, %u whole pictures decoded straight into it, "
               "%u drawn directly with LVGL paused",
               (unsigned) (this->canvas_wait_ms_ * 1000 / elapsed), (unsigned) this->canvas_swaps_.load(),
               (unsigned) this->video_drawn_);
#endif
    if (this->panel_buffers_active_)
      ESP_LOGD(TAG, "  panel buffers: %u whole JPEGs decoded directly, %u ms/s waiting for buffers and earlier blits",
               (unsigned) this->panel_frames_, (unsigned) (this->panel_wait_us_ / elapsed));
    this->logged_stats_ = true;
    this->last_fps_ = fps;
  }
  this->was_dropping_ = dropping;
  this->stats_since_ms_ = millis();
  this->frames_drawn_ = 0;
  this->frames_dropped_ = 0;
  this->dropped_no_buffer_ = 0;
  this->dropped_too_soon_ = 0;
  this->dropped_decode_ = 0;
  this->dropped_rotate_ = 0;
  this->draw_us_ = 0;
  this->ppa_us_ = 0;
  this->panel_frames_ = this->panel_wait_us_ = 0;
#ifdef USE_LVGL
  this->canvas_wait_ms_ = 0;
  this->canvas_swaps_.store(0);
  this->video_drawn_ = 0;
#endif
}

void Portall::reset_stream_() {
  LockGuard lock(this->feed_lock_);
  if (this->current_ != nullptr) {
    xQueueSend(this->empty_queue_, &this->current_, 0);
    this->current_ = nullptr;
  }
  this->skipping_ = 0;
#ifdef USE_SPEAKER
  this->audio_want_ = 0;
#endif
  // Half a header is worth even less than half a payload: keeping it would put
  // the previous connection's bytes in front of the next one's first frame.
  this->header_len_ = 0;
}

void Portall::loop() {
#if CFG_TUD_HID
  this->retry_release_();
#endif
#ifdef USE_LVGL
  if (this->canvas_ != nullptr) {
    this->canvas_tick_();
    this->video_tick_();
  }
#endif

#if CFG_TUD_AUDIO
  // The host does not announce that it has stopped; it simply stops sending.
  // Silence for longer than a few buffers is the only signal there is.
  const bool active = this->last_audio_ms_ != 0 && millis() - this->last_audio_ms_ < AUDIO_IDLE_MS;
  if (active != this->audio_active_) {
    this->audio_active_ = active;
    Trigger<> *trigger = active ? this->audio_start_trigger_ : this->audio_stop_trigger_;
    if (trigger != nullptr)
      trigger->trigger();
  }
#endif

  // A host that has no driver for a device reads its descriptors and stops
  // there: it never selects a configuration, so tud_mount_cb never runs and the
  // only evidence is a line that is missing from the log. Say it instead --
  // "nothing claimed this device" is a completely different problem from
  // "claimed, but no picture arrives", and they look identical otherwise.
  //
  // But only when it is a problem. A panel fed over the network is usually
  // plugged into a charger, and a cable carrying nothing but power looks
  // exactly like a host with no driver: this warned, every boot, at a panel
  // that was working perfectly. So the question asked here is whether
  // ANYTHING is feeding this panel, and the wording follows what was
  // configured.
  const bool fed = this->configured_ || this->net_client_seen_;
  const uint32_t patience = this->port_ != 0 ? UNFED_INFO_MS : UNCLAIMED_WARNING_MS;
  if (!fed && !this->logged_unclaimed_ && millis() - this->started_ms_ > patience) {
    this->logged_unclaimed_ = true;
    if (this->port_ != 0) {
      ESP_LOGI(TAG,
               "Nothing is feeding this panel yet: no sender has connected on port %u, and no USB host has claimed "
               "%04X:%04X either. If the picture comes over the network, check the add-on is running and that its "
               "host: is this board -- the USB half is expected to be silent when the cable only carries power.",
               (unsigned) this->port_, (unsigned) CONFIG_USB_DISPLAY_VID, (unsigned) CONFIG_USB_DISPLAY_PID);
    } else {
      ESP_LOGW(TAG,
               "USB: the host has not configured this device. It read the descriptors and stopped, which is what a "
               "host does when no driver claims the device -- check that one is bound to %04X:%04X.",
               (unsigned) CONFIG_USB_DISPLAY_VID, (unsigned) CONFIG_USB_DISPLAY_PID);
    }
  }
}

#ifdef USE_LVGL
// The two buffers of the zero-copy canvas, from the decoder's own allocator:
// the JPEG engine writes into them by DMA, so they have to sit on cache lines
// the way rgb_buffer_ does, and they are the same size -- a whole canvas,
// rounded up to the decoder's 16x16 units (620 rows is 624 here).
bool Portall::allocate_canvas_pair_() {
  jpeg_decode_memory_alloc_cfg_t out_cfg = {};
  out_cfg.buffer_direction = JPEG_DEC_ALLOC_OUTPUT_BUFFER;
  const size_t wanted = (size_t) this->padded_width_ * this->padded_height_ * 2;
  for (int i = 0; i < 2; i++) {
    size_t got = 0;
    this->canvas_pair_[i] = (uint8_t *) jpeg_alloc_decoder_mem(wanted, &out_cfg, &got);
    if (this->canvas_pair_[i] == nullptr) {
      if (i == 1)
        heap_caps_free(this->canvas_pair_[0]);
      this->canvas_pair_[0] = nullptr;
      ESP_LOGW(TAG, "Could not allocate two %u byte canvas buffers; copying into LVGL's own instead",
               (unsigned) wanted);
      return false;
    }
    this->canvas_pair_len_ = got;
  }
  return true;
}
#endif

#ifdef USE_LVGL
void Portall::canvas_tick_() {
  lv_draw_buf_t *buf = this->canvas_buf_.load();
  if (buf == nullptr) {
    if (this->canvas_refused_)
      return;
    // The lvgl component gives the canvas its buffer in its own setup, which
    // may run after this component's -- so it is looked for here, on the loop,
    // until it exists.
    buf = lv_canvas_get_draw_buf(this->canvas_);
    if (buf == nullptr)
      return;
    // Two things have to agree and nothing else can check them: the decoder
    // writes RGB565, so the canvas has to hold RGB565 (not `transparent:
    // true`, which is ARGB8888, and an LVGL at 16-bit colour); and the host
    // draws at this component's width x height, so the canvas has to be that
    // size. Refusing to draw says what is wrong; drawing anyway would scribble
    // past the end of somebody else's buffer.
    if (buf->header.cf != LV_COLOR_FORMAT_RGB565) {
      ESP_LOGE(TAG,
               "The canvas holds colour format %u, and the picture is RGB565. Give the canvas no `transparent:` and "
               "LVGL `color_depth: 16`. Nothing will be drawn into it.",
               (unsigned) buf->header.cf);
      this->canvas_refused_ = true;
      return;
    }
    if (buf->header.w != this->out_width_ || buf->header.h != this->out_height_) {
      ESP_LOGE(TAG,
               "The canvas is %ux%u and portall draws %ux%u. Set portall's width: and height: to the canvas's size "
               "(and the add-on's panel to the same). Nothing will be drawn into it.",
               (unsigned) buf->header.w, (unsigned) buf->header.h, (unsigned) this->out_width_,
               (unsigned) this->out_height_);
      this->canvas_refused_ = true;
      return;
    }
    ESP_LOGI(TAG, "Drawing into an LVGL canvas of %ux%u", (unsigned) buf->header.w, (unsigned) buf->header.h);
    // REFR_READY is sent at the end of every refresh of that display, after
    // rendering and flushing, and even when nothing was redrawn -- so the one
    // after an invalidate is the one that drew it.
    lv_display_add_event_cb(lv_obj_get_display(this->canvas_), Portall::canvas_rendered_, LV_EVENT_REFR_READY,
                            this);
    if (this->allocate_canvas_pair_()) {
      // LVGL is handed the first of the pair, with whatever the canvas already
      // showed copied into it. The stride is the decoder's padded width, so a
      // whole picture decoded into either buffer is already laid out as LVGL
      // reads it; the rows past the canvas's height are the decoder's slack.
      const uint32_t stride = (uint32_t) this->padded_width_ * 2;
      for (uint32_t row = 0; row < buf->header.h; row++)
        std::memcpy(this->canvas_pair_[0] + row * stride, buf->data + row * buf->header.stride,
                    (size_t) buf->header.w * 2);
      if (esp_ptr_external_ram(this->canvas_pair_[0]))
        esp_cache_msync(this->canvas_pair_[0], this->canvas_pair_len_,
                        ESP_CACHE_MSYNC_FLAG_DIR_C2M | ESP_CACHE_MSYNC_FLAG_TYPE_DATA);
      lv_draw_buf_init(&this->canvas_shown_, buf->header.w, buf->header.h, LV_COLOR_FORMAT_RGB565, stride,
                       this->canvas_pair_[0], this->canvas_pair_len_);
      lv_draw_buf_set_flag(&this->canvas_shown_, LV_IMAGE_FLAGS_MODIFIABLE);
      lv_canvas_set_draw_buf(this->canvas_, &this->canvas_shown_);
      this->canvas_front_ = 0;
      ESP_LOGI(TAG, "  without a copy: two buffers of %u KiB, a whole picture is decoded straight into one",
               (unsigned) (this->canvas_pair_len_ / 1024));
      buf = &this->canvas_shown_;
    }
    this->canvas_buf_.store(buf);
  }

  // A whole picture the decoder has finished: LVGL is given that buffer. This
  // is the loop, the one thread LVGL runs on, so no refresh is part-way
  // through the old front at this moment -- and nothing after this reads it,
  // which is what lets the decoder write into it next. lv_canvas_set_draw_buf
  // drops LVGL's image cache for it and invalidates the whole canvas.
  const int8_t swap = this->canvas_swap_.load();
  if (swap >= 0) {
    this->canvas_shown_.data = this->canvas_pair_[swap];
    lv_canvas_set_draw_buf(this->canvas_, &this->canvas_shown_);
    lv_obj_invalidate(this->canvas_);
    portENTER_CRITICAL(&this->canvas_lock_);
    this->canvas_dirty_ = false;
    portEXIT_CRITICAL(&this->canvas_lock_);
    this->canvas_inflight_.store(true);
    this->canvas_swaps_++;
    this->canvas_swap_.store(-1);
    return;
  }

  // Tell LVGL what the decoder changed. The decoder only marks the area; this
  // is the thread LVGL runs on, and the only one that may call into it.
  lv_area_t area;
  bool dirty;
  portENTER_CRITICAL(&this->canvas_lock_);
  dirty = this->canvas_dirty_;
  area = this->canvas_dirty_area_;
  this->canvas_dirty_ = false;
  portEXIT_CRITICAL(&this->canvas_lock_);
  if (!dirty)
    return;
  // The marked area is in the canvas's own pixels; LVGL wants the screen's.
  lv_area_t coords;
  lv_obj_get_coords(this->canvas_, &coords);
  lv_area_move(&area, coords.x1, coords.y1);
  this->canvas_inflight_.store(true);
  lv_obj_invalidate_area(this->canvas_, &area);
}

void Portall::canvas_rendered_(lv_event_t *event) {
  static_cast<Portall *>(lv_event_get_user_data(event))->canvas_inflight_.store(false);
}

void Portall::canvas_wait_(uint16_t picture) {
  // Only at the first rectangle of a picture: the rest of it follows without
  // waiting, or a picture split in pieces would pay a refresh per piece.
  if (picture == this->canvas_picture_)
    return;
  this->canvas_picture_ = picture;
  const uint32_t began = millis();
  // vTaskDelay rather than a spin: the loop that has to run for this to
  // clear shares the core with this task, at a lower priority.
  while (this->canvas_inflight_.load() && millis() - began < CANVAS_WAIT_MS)
    vTaskDelay(1);
  this->canvas_wait_ms_ += millis() - began;
}

bool Portall::canvas_settle_() {
  // Every picture, whole or not, waits for a swap the loop has not taken:
  // until it is taken the front is about to stop being the front, and the
  // back is the picture about to be shown. Bounded like canvas_wait_(); a
  // loop that never runs costs the picture, never a buffer LVGL is reading.
  const uint32_t began = millis();
  while (this->canvas_swap_.load() >= 0) {
    if (millis() - began >= CANVAS_WAIT_MS)
      return false;
    vTaskDelay(1);
  }
  this->canvas_wait_ms_ += millis() - began;
  return true;
}

void Portall::canvas_publish_() {
  // The back buffer holds a whole picture: it becomes the front the next
  // time the loop runs. From here the decoder's own idea of the front is the
  // new one, and canvas_settle_() stops it writing anywhere until the loop
  // has made that true.
  this->canvas_front_ ^= 1;
  this->canvas_swap_.store(this->canvas_front_);
}

// Where a rectangle of LVGL's (turned) screen lands on the panel, for a screen
// turned clockwise by `degrees` -- the same arithmetic as place_, which is the
// one plain mode is proven with, and checked in tools/checkcanvas.py against
// the rotation loops of ESPHome's own lvgl. sw x sh is the screen as LVGL
// sees it.
static void turn_rect_(uint16_t degrees, int32_t sw, int32_t sh, int32_t x, int32_t y, int32_t w, int32_t h,
                       int32_t &px, int32_t &py, int32_t &pw, int32_t &ph) {
  switch (degrees) {
    case 90:
      px = sh - y - h;
      py = x;
      pw = h;
      ph = w;
      break;
    case 180:
      px = sw - x - w;
      py = sh - y - h;
      pw = w;
      ph = h;
      break;
    case 270:
      px = y;
      py = sw - x - w;
      pw = h;
      ph = w;
      break;
    default:
      px = x;
      py = y;
      pw = w;
      ph = h;
      break;
  }
}

void Portall::video_note_(bool whole) {
  // Only whole pictures start or keep a video: a dashboard's ticking clock is
  // a stream of small rectangles, and that is LVGL's to draw.
  if (!whole)
    return;
  const uint32_t now = millis();
  if (now - this->video_whole_ms_ > VIDEO_GAP_MS)
    this->video_run_ = 0;
  this->video_whole_ms_ = now;
  if (this->video_run_ < 255)
    this->video_run_++;
  if (this->video_run_ >= VIDEO_ENTER_PICTURES && this->video_.load() == VIDEO_OFF && this->lvgl_pause_ &&
      (this->canvas_rotation_ == 0 || this->ppa_client_ != nullptr) && this->canvas_zero_copy_())
    this->video_.store(VIDEO_ENTERING);
}

void Portall::video_check_leave_() {
  if (this->video_.load() != VIDEO_ON || millis() - this->video_whole_ms_ < VIDEO_LEAVE_MS)
    return;
  // The back buffer holds the newest picture: hand it to LVGL like any other,
  // and stop drawing BEFORE asking for LVGL back, so the two never overlap.
  if (this->video_back_ready_)
    this->canvas_publish_();
  this->video_back_ready_ = false;
  this->video_run_ = 0;
  this->video_.store(VIDEO_LEAVING);
}

void Portall::video_tick_() {
  const uint8_t state = this->video_.load();
  if (state == VIDEO_ENTERING) {
    // Read on the loop, LVGL's thread, before the decoder may use it.
    lv_area_t at;
    lv_obj_get_coords(this->canvas_, &at);
    lv_display_t *disp = lv_obj_get_display(this->canvas_);
    this->video_canvas_x_ = at.x1;
    this->video_canvas_y_ = at.y1;
    this->video_screen_w_ = lv_display_get_horizontal_resolution(disp);
    this->video_screen_h_ = lv_display_get_vertical_resolution(disp);
    this->lvgl_pause_(true);
    this->video_.store(VIDEO_ON);
    ESP_LOGD(TAG, "Whole pictures are streaming: LVGL paused, drawing them on the display directly");
  } else if (state == VIDEO_LEAVING && this->canvas_swap_.load() < 0) {
    // The newest picture has been swapped in by canvas_tick_ above; resuming
    // redraws the whole screen from it.
    this->lvgl_pause_(false);
    this->video_.store(VIDEO_OFF);
    ESP_LOGD(TAG, "The stream has settled: LVGL drawing the canvas again");
  }
}

bool Portall::video_draw_(const uint8_t *src, uint16_t src_w, uint16_t src_h, uint16_t x, uint16_t y, uint16_t w,
                          uint16_t h) {
  int32_t px, py, pw, ph;
  turn_rect_(this->canvas_rotation_, this->video_screen_w_, this->video_screen_h_, this->video_canvas_x_ + x,
             this->video_canvas_y_ + y, w, h, px, py, pw, ph);
  if (px < 0 || py < 0)
    return false;
  if (this->canvas_rotation_ == 0) {
    this->display_->draw_pixels_at(px, py, pw, ph, src,
#if ESPHOME_VERSION_CODE < VERSION_CODE(2026, 11, 0)
                                   display::COLOR_ORDER_RGB,
#endif
                                   display::COLOR_BITNESS_565, false, 0, 0, src_w - w);
    return true;
  }
  ppa_srm_oper_config_t srm = {};
  srm.in.buffer = src;
  srm.in.pic_w = src_w;
  srm.in.pic_h = src_h;
  srm.in.block_w = w;
  srm.in.block_h = h;
  srm.in.block_offset_x = 0;
  srm.in.block_offset_y = 0;
  srm.in.srm_cm = PPA_SRM_COLOR_MODE_RGB565;
  srm.out.buffer = this->rot_buffer_;
  srm.out.buffer_size = this->rot_buffer_len_;
  srm.out.pic_w = pw;
  srm.out.pic_h = ph;
  srm.out.block_offset_x = 0;
  srm.out.block_offset_y = 0;
  srm.out.srm_cm = PPA_SRM_COLOR_MODE_RGB565;
  // The accelerator turns counter-clockwise; LVGL's rotation: is clockwise.
  srm.rotation_angle = this->canvas_rotation_ == 90    ? PPA_SRM_ROTATION_ANGLE_270
                       : this->canvas_rotation_ == 180 ? PPA_SRM_ROTATION_ANGLE_180
                                                       : PPA_SRM_ROTATION_ANGLE_90;
  srm.scale_x = 1.0f;
  srm.scale_y = 1.0f;
  srm.mode = PPA_TRANS_MODE_BLOCKING;
  const uint32_t ppa_started = micros();
  const esp_err_t err = ppa_do_scale_rotate_mirror(this->ppa_client_, &srm);
  this->ppa_us_ += micros() - ppa_started;
  if (err != ESP_OK) {
    if (!this->logged_rotate_error_) {
      this->logged_rotate_error_ = true;
      ESP_LOGE(TAG, "PPA rotation for the canvas's video mode failed: %s", esp_err_to_name(err));
    }
    return false;
  }
  this->display_->draw_pixels_at(px, py, pw, ph, this->rot_buffer_,
#if ESPHOME_VERSION_CODE < VERSION_CODE(2026, 11, 0)
                                 display::COLOR_ORDER_RGB,
#endif
                                 display::COLOR_BITNESS_565, false, 0, 0, 0);
  return true;
}

void Portall::copy_into_back_(const uint8_t *pixels, uint16_t x, uint16_t y, uint16_t w, uint16_t h,
                              uint16_t src_stride_px) {
  uint8_t *back = this->canvas_back_();
  const size_t stride = (size_t) this->padded_width_ * 2;
  if ((uint32_t) x + w > this->out_width_ || (uint32_t) y + h > this->out_height_)
    return;
  // Entering, the back buffer holds the picture BEFORE the one LVGL was last
  // given. Bring it up to date once, or this rectangle lands on a stale page
  // that LVGL would show if the video stopped now.
  const bool whole = !this->video_back_ready_;
  if (whole) {
    std::memcpy(back, this->canvas_pair_[this->canvas_front_], this->canvas_pair_len_);
    this->video_back_ready_ = true;
  }
  for (uint16_t row = 0; row < h; row++)
    std::memcpy(back + (size_t) (y + row) * stride + (size_t) x * 2, pixels + (size_t) row * src_stride_px * 2,
                (size_t) w * 2);
  // Out of the cache before the JPEG engine writes the next whole picture here
  // by DMA; see copy_to_canvas_.
  if (esp_ptr_external_ram(back)) {
    uint8_t *first = whole ? back : back + (size_t) y * stride + (size_t) x * 2;
    uint8_t *last = whole ? back + this->canvas_pair_len_ : back + (size_t) (y + h - 1) * stride + (size_t) (x + w) * 2;
    esp_cache_msync(first, last - first,
                    ESP_CACHE_MSYNC_FLAG_DIR_C2M | ESP_CACHE_MSYNC_FLAG_TYPE_DATA | ESP_CACHE_MSYNC_FLAG_UNALIGNED);
  }
}

void Portall::copy_to_canvas_(const uint8_t *pixels, uint16_t x, uint16_t y, uint16_t w, uint16_t h,
                              uint16_t src_stride_px) {
  lv_draw_buf_t *buf = this->canvas_buf_.load();
  if (buf == nullptr)
    return;
  // Checked once against the canvas's size in canvas_tick_(), and again here
  // per rectangle, because a rectangle past the edge would write into
  // whatever PSRAM follows the buffer.
  if ((uint32_t) x + w > buf->header.w || (uint32_t) y + h > buf->header.h)
    return;
  const uint32_t stride = buf->header.stride;
  const size_t row_bytes = (size_t) w * 2;
  // A plain copy, which is the extra pass this test exists to measure: it is
  // counted in the stats line's us/draw like the display write it replaces.
  // A new picture starts only once LVGL has drawn the last (canvas_wait_), so
  // LVGL is not reading these rows while the first of them are written. The
  // later rectangles of one picture can still meet a render the earlier ones
  // started; at worst that shows a torn rectangle, and the next invalidate
  // draws it whole.
  for (uint16_t row = 0; row < h; row++) {
    std::memcpy(buf->data + (size_t) (y + row) * stride + (size_t) x * 2,
                pixels + (size_t) row * src_stride_px * 2, row_bytes);
  }
  // Out of the CPU's cache and into PSRAM. LVGL's PPA draw unit reads the
  // canvas by DMA, which does not see the cache -- lvgl_camera_display
  // writes back for the same reason -- and in the zero-copy mode this
  // buffer is the next one the JPEG engine writes into: a dirty line left
  // behind and evicted after that write would put these old pixels back
  // over the new picture.
  if (esp_ptr_external_ram(buf->data)) {
    uint8_t *first = buf->data + (size_t) y * stride + (size_t) x * 2;
    uint8_t *last = buf->data + (size_t) (y + h - 1) * stride + (size_t) (x + w) * 2;
    esp_cache_msync(first, last - first,
                    ESP_CACHE_MSYNC_FLAG_DIR_C2M | ESP_CACHE_MSYNC_FLAG_TYPE_DATA | ESP_CACHE_MSYNC_FLAG_UNALIGNED);
  }
  portENTER_CRITICAL(&this->canvas_lock_);
  const lv_area_t added = {(int32_t) x, (int32_t) y, (int32_t) (x + w - 1), (int32_t) (y + h - 1)};
  if (this->canvas_dirty_) {
    // By hand: lv_area_join() is in LVGL 9's private headers, not its API.
    lv_area_t &into = this->canvas_dirty_area_;
    into.x1 = LV_MIN(into.x1, added.x1);
    into.y1 = LV_MIN(into.y1, added.y1);
    into.x2 = LV_MAX(into.x2, added.x2);
    into.y2 = LV_MAX(into.y2, added.y2);
  } else {
    this->canvas_dirty_area_ = added;
    this->canvas_dirty_ = true;
  }
  portEXIT_CRITICAL(&this->canvas_lock_);
}
#endif  // USE_LVGL

void Portall::dump_config() {
  // Named for what it is, and ordered by which way the picture actually
  // arrives. It used to open with "USB Extended Display" and mention the
  // network as an afterthought -- "Also listening on ..." -- on panels where
  // the network is the whole point and the USB socket carries nothing but
  // power. What a dump is for is recognising your own board in it.
  ESP_LOGCONFIG(TAG, "Portall:");
  ESP_LOGCONFIG(TAG, "  Resolution: %ux%u", (unsigned) this->width_, (unsigned) this->height_);
  ESP_LOGCONFIG(TAG, "  Colour: %s", this->bytes_per_pixel_ == 3
                                          ? "24 bits (RGB888), as the display's color_depth says"
                                          : "16 bits (RGB565); color_depth: 24 on the display draws 16 million");
  if (this->scaling_) {
    ESP_LOGCONFIG(TAG, "  Sender draws %ux%u, scaled up by the pixel-processing accelerator",
                  (unsigned) this->render_width_, (unsigned) this->render_height_);
  }
#ifdef USE_LVGL
  if (this->canvas_ != nullptr)
    ESP_LOGCONFIG(TAG, "  Drawn into an LVGL canvas rather than onto the display (a test)");
#endif
  if (this->port_ != 0) {
    ESP_LOGCONFIG(TAG, "  Over the network: listening on TCP port %u", (unsigned) this->port_);
#ifdef USE_TOUCHSCREEN
    if (this->touchscreen_ != nullptr)
      ESP_LOGCONFIG(TAG, "    Touches sent back to the connected sender");
#endif
  } else {
    ESP_LOGCONFIG(TAG, "  Over the network: off (set port: to accept pictures over Wi-Fi)");
  }
  // Which identifiers the board actually enumerates as, and how many
  // interfaces. Both decide which driver a host binds, and neither could be
  // read back off a log before.
#if CONFIG_USB_DISPLAY_DEVICE
  ESP_LOGCONFIG(TAG, "  Over USB: %04X:%04X \"%s\" \"%s\", %s, %s", (unsigned) CONFIG_USB_DISPLAY_VID,
                (unsigned) CONFIG_USB_DISPLAY_PID, CONFIG_USB_DISPLAY_MANUFACTURER, CONFIG_USB_DISPLAY_PRODUCT,
                CONFIG_USB_DISPLAY_HIGH_SPEED ? "High Speed" : "Full Speed",
                CFG_TUD_MSC ? "display + sender drive" : "display only");
  ESP_LOGCONFIG(TAG, "    Advertised to a USB host: %s", CONFIG_USB_DISPLAY_VENDOR_STRING);
#else
  /* Worth a line rather than a silence, because the socket is still there and
   * still carrying power: somebody looking for the board on a PC has to be
   * told it is not a USB device at all, not left to conclude the cable is
   * faulty. And it names what the peripheral was released FOR. */
  ESP_LOGCONFIG(TAG, "  Over USB: nothing (usb: false -- the OTG peripheral is free for a USB host)");
#endif
  ESP_LOGCONFIG(TAG, "  Frame buffers: %u x %u bytes", (unsigned) this->frame_buffer_count_,
                (unsigned) this->max_frame_bytes_);
  ESP_LOGCONFIG(TAG, "  Decoded buffers: %u x %u bytes (%ux%u, rounded up to whole 16x16 units)",
                this->pipelined_ ? 2u : 1u, (unsigned) this->rgb_buffer_len_, (unsigned) this->padded_width_,
                (unsigned) this->padded_height_);
  // Which of the two ways a picture goes through, and when it is the slower
  // one, why -- the stats line's "decoder waited" only appears with the first.
  const char *how = "the next picture is decoded while the display copies this one";
  if (!this->pipelined_) {
    how = this->decode_buffers_ < 2
              ? "decoded, then drawn, one after the other (decode_buffers: 1)"
              : "decoded, then drawn, one after the other: no external RAM for a second buffer";
#ifdef USE_LVGL
    if (this->canvas_ != nullptr)
      how = "decoded, then drawn, one after the other (canvas mode keeps its own pair)";
#endif
  }
  ESP_LOGCONFIG(TAG, "    %s", how);
  if (this->rotation_ != 0) {
    ESP_LOGCONFIG(TAG, "  Rotation: %u degrees, drawn as %ux%u (pixel-processing accelerator)",
                  (unsigned) this->rotation_, (unsigned) this->out_width_, (unsigned) this->out_height_);
  }
  // Said out loud because the obvious reading of a log is the wrong one: free
  // PSRAM does not move while a video plays, and that looks like external RAM
  // going unused. It is the opposite -- every buffer a frame passes through was
  // taken once at boot and is written over for each picture, so the figure that
  // means something is how much was taken, not how much is moving.
  ESP_LOGCONFIG(TAG, "  External RAM: %u KiB taken at boot and reused for every frame, %u KiB still free",
                (unsigned) (this->psram_taken_ / 1024),
                (unsigned) (heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024));
  // The sender has to be told the same geometry the board rejects everything
  // else for, so print the command rather than leaving it to be matched by
  // hand against the configuration above. Rotation is deliberately absent: the
  // board does that now, and asking the sender for it as well would undo it.
  if (this->port_ != 0) {
    // The network panel's sender is the add-on, and the geometry it needs is
    // the geometry this board refuses everything else for -- so print it
    // rather than leave it to be matched by hand against the lines above.
    ESP_LOGCONFIG(TAG, "  Sender: the Portall add-on, with width: %u and height: %u%s",
                  (unsigned) this->render_width_, (unsigned) this->render_height_,
                  this->rotation_ != 0 ? " and the rotation below" : "");
    // The address deliberately absent. Printing it meant asking ESPHome's
    // network component for it, and that helper is not stable across
    // versions: get_use_address() in 2026.6.5, get_use_address_to(span) in
    // what came after. It broke a user's build, and the line it bought was a
    // convenience -- this board's address is on the ESPHome device page and
    // in the add-on already. NOTHING IN THIS COMPONENT SHOULD CALL AN ESPHOME
    // HELPER THAT IS NOT PART OF A COMPONENT IT DEPENDS ON: there is no
    // toolchain where this is written, so a rename is found by whoever
    // compiles it, which is the user.
    ESP_LOGCONFIG(TAG, "    or by hand: ./ha_send.py --host <this board> --port %u --width %u --height %u",
                  (unsigned) this->port_, (unsigned) this->render_width_, (unsigned) this->render_height_);
  } else {
#if CFG_TUD_MSC
    ESP_LOGCONFIG(TAG, "  Sender: UDISP.PY, on the drive this board presents");
    ESP_LOGCONFIG(TAG, "    python UDISP.PY --width %u --height %u", (unsigned) this->width_,
                  (unsigned) this->height_);
#else
    ESP_LOGCONFIG(TAG, "  Sender: python udisp_send.py --width %u --height %u", (unsigned) this->render_width_,
                  (unsigned) this->render_height_);
#endif
  }
  if (this->is_failed())
    ESP_LOGCONFIG(TAG, "  State: FAILED");
}

}  // namespace portall
}  // namespace esphome
