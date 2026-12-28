// SPDX-License-Identifier: MIT
#include "esphome/core/defines.h"
#ifdef USE_PORTALL_VIDEO_TEST

#include "../portall/portall.h"
#include "video_fixture.h"
#include "esp_cache.h"
#include "esp_h264_dec_sw.h"
#include "esp_heap_caps.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"
#include "freertos/task.h"

namespace esphome::portall_carplay::video {

// Owned by Portall's decoder task for one trial. esp_h264 may modify its
// input, and owns its output until the next call. Keep both out of flash.
class Decoder {
 public:
  ~Decoder() {
    if (opened_) esp_h264_dec_close(handle_);
    if (handle_) esp_h264_dec_del(handle_);
    heap_caps_free(packet_);
  }

  bool open() {
    packet_ = static_cast<uint8_t *>(heap_caps_aligned_calloc(16, 1, fixture::MAX_PACKET + 64,
                                                            MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    esp_h264_dec_cfg_sw_t cfg{};
    cfg.pic_type = ESP_H264_RAW_FMT_I420;
    if (!packet_ || esp_h264_dec_sw_new(&cfg, &handle_) != ESP_H264_ERR_OK ||
        esp_h264_dec_open(handle_) != ESP_H264_ERR_OK)
      return false;
    opened_ = true;
    return esp_h264_dec_sw_get_param_hd(handle_, &params_) == ESP_H264_ERR_OK;
  }

  const uint8_t *decode(uint32_t frame) {
    const uint32_t offset = fixture::OFFSETS[frame];
    const uint32_t size = fixture::OFFSETS[frame + 1] - offset;
    if (!size || size > fixture::MAX_PACKET || offset > sizeof(fixture::DATA) - size) return nullptr;
    std::memcpy(packet_, fixture::DATA + offset, size);
    std::memset(packet_ + size, 0, 64);
    esp_h264_dec_in_frame_t in{};
    in.raw_data.buffer = packet_;
    in.raw_data.len = size;
    // One access unit, including SPS/PPS at the start of each GOP. Never spin
    // on a decoder that reports headers without consuming input.
    for (unsigned step = 0; step < 8 && in.raw_data.len; ++step) {
      esp_h264_dec_out_frame_t out{};
      in.consume = 0;
      if (esp_h264_dec_process(handle_, &in, &out) != ESP_H264_ERR_OK || in.consume > in.raw_data.len)
        return nullptr;
      in.raw_data.buffer += in.consume;
      in.raw_data.len -= in.consume;
      if (out.outbuf) {
        esp_h264_resolution_t res{};
        if (in.raw_data.len || out.out_size != I420_SIZE ||
            esp_h264_dec_get_resolution(params_, &res) != ESP_H264_ERR_OK ||
            res.width != WIDTH || res.height != HEIGHT)
          return nullptr;
        return out.outbuf;
      }
    }
    return nullptr;
  }

 private:
  esp_h264_dec_handle_t handle_{nullptr};
  esp_h264_dec_param_sw_handle_t params_{nullptr};
  uint8_t *packet_{nullptr};
  bool opened_{false};
};
}  // namespace esphome::portall_carplay::video

namespace esphome::portall {
namespace media = portall_carplay::video;
namespace clip = portall_carplay::fixture;

void Portall::start_video_test() {
  if (!trial_.begin(is_awake(), !is_failed() && filled_queue_ && panel_buffers_active_))
    return;
  Frame *command = nullptr;
  status_pending_ = true;
  if (xQueueSend(filled_queue_, &command, 0) != pdTRUE) {
    trial_.finish("file_occupee");
    status_pending_ = true;
  }
}

const char *Portall::run_video_test_() {
#if PORTALL_HAS_DIRECT_PANEL
  // Only the decode task owns the three MIPI buffers. Drain earlier blits
  // before requesting a scanout buffer. No display calls from a BT callback.
  const uint32_t requested = millis();
  while (!trial_.paused() || draws_finished_.load() != draws_queued_.load()) {
    if (trial_.cancelled()) return "interrompu";
    if (millis() - requested > 1000) return "pause_indisponible";
    vTaskDelay(1);
  }
  media::Decoder decoder;
  if (!decoder.open()) return "decodeur_indisponible";
  const uint32_t start = millis();
  uint32_t frames = 0;
  bool marker = false;
  while (millis() - start < media::DURATION_MS) {
    if (trial_.cancelled()) return "interrompu";
    const uint32_t tick = millis();
    const uint8_t *image = decoder.decode(frames % clip::FRAME_COUNT);
    if (!image) return "erreur_h264";
    uint8_t *buffer = direct_panel_->acquire(direct_panel_->instance, 100);
    if (!buffer) return "ecran_indisponible";
    const uint32_t touch = trial_.touch();
    if (!media::render(image, media::I420_SIZE, media::WIDTH, media::HEIGHT,
                       reinterpret_cast<uint16_t *>(buffer), direct_panel_->buffer_size, touch, tick - start) ||
        esp_cache_msync(buffer, media::PANEL_BYTES, ESP_CACHE_MSYNC_FLAG_DIR_C2M |
                                                  ESP_CACHE_MSYNC_FLAG_INVALIDATE) != ESP_OK ||
        !direct_panel_->present(direct_panel_->instance, buffer)) {
      cancel_panel_frame_(buffer);
      return "erreur_affichage";
    }
    marker |= touch != media::NO_TOUCH;
    trial_.shown();
    ++frames;
    const uint32_t work = millis() - tick;
    vTaskDelay(work < media::FRAME_MS ? pdMS_TO_TICKS(media::FRAME_MS - work) + 1 : 1);
  }
  ESP_LOGI("portall.video", "H.264 320x192: %u frames in %u ms, touch=%s", (unsigned) frames,
           (unsigned) (millis() - start), marker ? "yes" : "no");
  if (trial_.cancelled()) return "interrompu";
  if (frames < clip::FRAME_COUNT) return "lecture_incomplete";
  return marker ? "video_et_tactile" : "video_sans_appui";
#else
  return "ecran_indisponible";
#endif
}
}  // namespace esphome::portall
#endif
