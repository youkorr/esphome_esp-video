// SPDX-License-Identifier: MIT
#pragma once
#include "esphome/core/component.h"
#include "esphome/core/hal.h"
#include "../portall_bt/portall_bt.h"
#include "probe_protocol.h"
#include <atomic>
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "esp_sdp_api.h"
#include "esp_spp_api.h"

namespace esphome::portall_carplay {
// An explicit outbound test, one selected peer at a time. Never announces
// CarPlay, changes GAP modes, handles Apple credentials, or starts Wi-Fi.
class PortallCarPlay : public Component {
 public:
  void set_parent(portall_bt::PortallBT *parent) { parent_ = parent; }
  void setup() override;
  void loop() override;
  float get_setup_priority() const override { return setup_priority::LATE; }
  void probe(const std::string &peer);
  void stop();
  const char *state() const { return status_; }
 private:
  enum Phase { IDLE, SDP_INIT, SPP_INIT, SEARCH, CONNECT, DETECT_REPLY, CLOSING, BLOCKED };
  enum Kind { SDP_READY, SPP_READY, SEARCH_RESULT, OPEN_RESULT, CLOSE_RESULT, DATA, WRITE_ERROR, CONNECT_ERROR };
  struct Event {
    Kind kind{};
    bool ok{};
    uint8_t channel{};
    uint32_t handle{};
    uint8_t peer[6]{};
    uint8_t length{};
    uint8_t data[6]{};
  };
  static PortallCarPlay *instance_;
  static void on_sdp(esp_sdp_cb_event_t event, esp_sdp_cb_param_t *param);
  static void on_spp(esp_spp_cb_event_t event, esp_spp_cb_param_t *param);
  void enqueue(const Event &event);
  void handle(const Event &event);
  void begin_spp();
  void begin_search();
  void arm(Phase phase, uint32_t ms);
  void report(const char *state);
  void finish(const char *state, bool pending = false);
  bool available() const;
  portall_bt::PortallBT *parent_{nullptr};
  QueueHandle_t queue_{nullptr};
  std::atomic<bool> overflow_{false};
  std::atomic<uint32_t> orphan_{0};
  Phase phase_{IDLE};
  uint32_t deadline_{0};
  uint32_t link_{0};
  bool sdp_ready_{false}, spp_ready_{false};
  uint8_t peer_[6]{};
  uint8_t detect_[sizeof(DETECT)]{};
  DetectReply reply_{};
  const char *status_{"portall-iap2:idle"};
};
}  // namespace esphome::portall_carplay
