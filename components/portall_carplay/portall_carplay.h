// SPDX-License-Identifier: MIT
#pragma once
#include "esphome/core/component.h"
#include "esphome/core/hal.h"
#include "../portall_bt/portall_bt.h"
#ifdef USE_PORTALL_VIDEO_TEST
#include "../portall/portall.h"
#endif
#include "probe_protocol.h"
#include "accessory_session.h"
#include <atomic>
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "esp_sdp_api.h"
#include "esp_spp_api.h"

namespace esphome::portall_carplay {
// Inbound/outbound laboratory tests. No provider or Wi-Fi session by default.
class PortallCarPlay : public Component {
 public:
  void set_parent(portall_bt::PortallBT *parent) { parent_ = parent; }
  // For a local authorized SDK adapter with firmware lifetime. Never set by
  // a network service, an iPhone or a Home Assistant text entity.
  bool set_accessory_session(AccessorySession &session) {
    if (phase_ != IDLE || auth_ || session.step() != AccessorySession::OFF) return false;
    auth_ = &session;
    return true;
  }
  void setup() override;
  void loop() override;
  float get_setup_priority() const override { return setup_priority::LATE; }
  void probe(const std::string &peer);
  void discover(uint8_t version = 2) { start_discovery(version, false); }
  void discover_passkey() { start_discovery(2, true); }
  std::string pairing_code() { return parent_ ? parent_->accessory_code() : ""; }
  void confirm_pairing(const std::string &code) {
    if (parent_ && incoming_ && phase_ == LISTEN && !cancelled_) parent_->confirm_accessory_code(code);
  }
  void stop();
#ifdef USE_PORTALL_VIDEO_TEST
  void set_panel(portall::Portall *panel) { panel_ = panel; }
  void start_video_test() {
    if (panel_ && phase_ == IDLE) panel_->start_video_test();
  }
  const char *video_status() const {
    if (phase_ != IDLE) return "bluetooth_occupe";
    return panel_ ? panel_->video_test_status() : "attente_portall";
  }
#endif
  void forget_peer();
  const char *state() const { return status_; }
 private:
  enum Phase { IDLE, SDP_INIT, SPP_INIT, SEARCH, CONNECT, DETECT_REPLY, LINK_SYNC, LINK_CONTROL, AUTH_CONTROL, CONTROL_DONE, LINK_STOP, CLOSING, BLOCKED,
               SERVER_START, ADD_IAP, ADD_CARPLAY, LISTEN, REMOVE_CARPLAY, REMOVE_IAP, SERVER_STOP };
  enum Kind { SDP_READY, SPP_READY, SEARCH_RESULT, OPEN_RESULT, CLOSE_RESULT, DATA, WRITE_DONE, CONGESTION, CONNECT_ERROR,
              SERVER_READY, RECORD_ADDED, RECORD_REMOVED, INCOMING, SERVER_STOPPED };
  struct Event {
    Kind kind{};
    bool ok{};
    bool congested{};
    uint8_t channel{};
    int detail{};
    int records{};
    uint32_t handle{};
    uint8_t peer[6]{};
    uint8_t length{};
    uint8_t data[128]{};
  };
  static PortallCarPlay *instance_;
  static void on_sdp(esp_sdp_cb_event_t event, esp_sdp_cb_param_t *param);
  static void on_spp(esp_spp_cb_event_t event, esp_spp_cb_param_t *param);
  void enqueue(const Event &event);
  void handle(const Event &event);
  void begin_spp();
  void begin_search();
  void begin_profiles();
  void begin_server();
  void start_discovery(uint8_t version, bool keyboard);
  void add_record(bool carplay);
  void start_window();
  void open_link(uint32_t handle);
  void receive_data(const Event &event);
  bool send_bytes(const uint8_t *data, size_t size);
  bool send_frame(const SmallFrame &frame) { return send_bytes(frame.data, frame.size); }
  bool link_active() const;
  void begin_link_sync();
  void update_accessory(AccessorySession::Step previous);
  void cleanup();
  void emergency_cleanup();
  bool discovery_pending() const;
  bool discovery_cleaning() const;
  void close_window();
  void handle_discovery(const Event &event);
  void arm(Phase phase, uint32_t ms);
  void report(const char *state);
  void finish(const char *state, bool pending = false);
  bool available() const;
  portall_bt::PortallBT *parent_{nullptr};
#ifdef USE_PORTALL_VIDEO_TEST
  portall::Portall *panel_{nullptr};
#endif
  bool busy() const {
#ifdef USE_PORTALL_VIDEO_TEST
    if (panel_ && panel_->video_test_running()) return true;
#endif
    return phase_ != IDLE;
  }
  QueueHandle_t queue_{nullptr};
  std::atomic<bool> overflow_{false};
  std::atomic<uint32_t> orphan_{0};
  Phase phase_{IDLE};
  uint32_t deadline_{0};
  uint32_t link_{0};
  bool sdp_ready_{false}, spp_ready_{false};
  bool incoming_{false}, cancelled_{false}, visible_{false}, keyboard_{false};
  portall_bt::AccessoryPairing::State last_pairing_{portall_bt::AccessoryPairing::INACTIVE};
  int iap_record_{-1}, carplay_record_{-1};
  uint8_t server_channel_{0};
  esp_bluetooth_sdp_record_t record_{};
  uint8_t peer_[6]{};
  DetectReply reply_{};
  LinkReader reader_{};
  SmallFrame queued_tx_{};
  uint8_t tx_[TX_LIMIT]{};
  bool tx_busy_{false}, tx_congested_{false};
  uint8_t offered_{2}, syn_attempts_{0};
  WirelessProbe wireless_{0, 2};
  AccessorySession *auth_{nullptr};
  uint32_t next_syn_{0};
  const char *control_result_{"portall-iap2:control_seen"};
  const char *status_{"portall-iap2:idle"};
};
}  // namespace esphome::portall_carplay
