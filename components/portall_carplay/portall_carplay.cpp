// SPDX-License-Identifier: MIT
#include "portall_carplay.h"
#include "identification.h"
#include "esphome/core/log.h"
#include "esp_bt_device.h"
#include "esp_gap_bt_api.h"

namespace esphome::portall_carplay {
static const char *const TAG = "portall_carplay";
PortallCarPlay *PortallCarPlay::instance_ = nullptr;

void PortallCarPlay::setup() {
  queue_ = xQueueCreate(16, sizeof(Event));
  if (!queue_) {
    report("portall-iap2:failed");
    mark_failed();
    return;
  }
  instance_ = this;
}
bool PortallCarPlay::available() const {
  return parent_ && parent_->accessory_probe_allowed() &&
         strcmp(parent_->describe_controller(), "portall-hci:ready") == 0;
}
void PortallCarPlay::report(const char *state) {
  status_ = state;
  ESP_LOGI(TAG, "%s", state);  // No address, payload or credentials.
}
void PortallCarPlay::arm(Phase phase, uint32_t ms) {
  phase_ = phase;
  deadline_ = millis() + ms;
}
void PortallCarPlay::probe(const std::string &peer) {
  if (!queue_ || busy()) {
    ESP_LOGW(TAG, "Probe busy or blocked; no second operation started");
    return;
  }
  if (!parse_peer(peer, peer_)) {
    report("portall-iap2:bad_peer");
    return;
  }
  if (!available()) {
    report("portall-iap2:waiting_hci");
    return;
  }
  incoming_ = false;
  reply_ = DetectReply{};
  begin_profiles();
}
void PortallCarPlay::begin_profiles() {
  if (sdp_ready_) {
    begin_spp();
    return;
  }
  report("portall-iap2:initializing");
  arm(SDP_INIT, 10000);
  if (esp_sdp_register_callback(on_sdp) != ESP_OK || esp_sdp_init() != ESP_OK)
    finish("portall-iap2:failed");
}
void PortallCarPlay::begin_spp() {
  if (spp_ready_) {
    if (incoming_) begin_server(); else begin_search();
    return;
  }
  report("portall-iap2:initializing");
  arm(SPP_INIT, 10000);
  esp_spp_cfg_t cfg{};
  cfg.mode = ESP_SPP_MODE_CB;
  cfg.enable_l2cap_ertm = false;
  if (esp_spp_register_callback(on_spp) != ESP_OK || esp_spp_enhanced_init(&cfg) != ESP_OK)
    finish("portall-iap2:failed");
}
void PortallCarPlay::begin_search() {
  esp_bt_uuid_t uuid{};
  uuid.len = ESP_UUID_LEN_128;
  memcpy(uuid.uuid.uuid128, PHONE_UUID, sizeof(PHONE_UUID));
  report("portall-iap2:searching");
  arm(SEARCH, 25000);
  if (esp_sdp_search_record(peer_, uuid) != ESP_OK)
    finish("portall-iap2:failed");
}
void PortallCarPlay::finish(const char *state, bool pending) {
  if (auth_ && auth_->step() != AccessorySession::OFF) auth_->reset(wireless_);
  report(state);
  if (incoming_) {
    if (pending && discovery_pending()) { cancelled_ = true; return; }
    // Cancel a live prompt immediately, before asynchronous SDP teardown.
    if (phase_ == LISTEN && !parent_->end_accessory_pairing()) { emergency_cleanup(); return; }
    cleanup();
    return;
  }
  if (link_) {
    arm(CLOSING, 5000);
    if (esp_spp_disconnect(link_) != ESP_OK) phase_ = BLOCKED;
  } else {
    // No cancel API for an in-flight SDP search or RFCOMM connection. Never
    // reuse its callbacks for another peer after a timeout; restart required.
    phase_ = pending ? BLOCKED : IDLE;
  }
}
void PortallCarPlay::forget_peer() {
  if (phase_ != IDLE || !parent_) {
    ESP_LOGW(TAG, "Stop CarPlay and wait for cleanup before forgetting its peer");
    return;
  }
  parent_->forget_accessory_peer();
}
void PortallCarPlay::stop() {
#ifdef USE_PORTALL_VIDEO_TEST
  if (panel_) panel_->stop_video_test();
#endif
  if (phase_ == IDLE || phase_ == BLOCKED || phase_ == CLOSING || discovery_cleaning()) return;
  finish("portall-iap2:cancelled", phase_ != DETECT_REPLY);
}
void PortallCarPlay::enqueue(const Event &event) {
  if (xQueueSend(queue_, &event, 0) != pdTRUE) {
    if ((event.kind == OPEN_RESULT || event.kind == INCOMING) && event.ok) orphan_.store(event.handle);
    overflow_.store(true);
  }
}
void PortallCarPlay::on_sdp(esp_sdp_cb_event_t event, esp_sdp_cb_param_t *p) {
  auto *self = instance_;
  if (!self || !p) return;
  Event e{};
  if (event == ESP_SDP_INIT_EVT) {
    e.kind = SDP_READY;
    e.ok = p->init.status == ESP_SDP_SUCCESS;
  } else if (event == ESP_SDP_CREATE_RECORD_COMP_EVT) {
    e.kind = RECORD_ADDED;
    e.ok = p->create_record.status == ESP_SDP_SUCCESS;
    e.detail = p->create_record.record_handle;
    e.records = static_cast<int>(p->create_record.status);
  } else if (event == ESP_SDP_REMOVE_RECORD_COMP_EVT) {
    e.kind = RECORD_REMOVED;
    e.ok = p->remove_record.status == ESP_SDP_SUCCESS;
    e.detail = p->remove_record.record_handle;
  } else if (event == ESP_SDP_SEARCH_COMP_EVT) {
    e.kind = SEARCH_RESULT;
    e.ok = p->search.status == ESP_SDP_SUCCESS;
    e.detail = static_cast<int>(p->search.status);
    e.records = p->search.record_count;
    memcpy(e.peer, p->search.remote_addr, 6);
    if (p->search.sdp_uuid.len != ESP_UUID_LEN_128 ||
        memcmp(p->search.sdp_uuid.uuid.uuid128, PHONE_UUID, sizeof(PHONE_UUID)) != 0)
      e.ok = false;
    if (e.ok && p->search.records) {
      for (int i = 0; i < p->search.record_count && i < 16; ++i) {
        const int c = p->search.records[i].hdr.rfcomm_channel_number;
        if (c < 1 || c > 30) continue;
        if (e.channel && e.channel != c) { e.channel = 255; break; }
        e.channel = static_cast<uint8_t>(c);
      }
      if (p->search.record_count > 16) e.channel = 255;
    }
  } else return;
  self->enqueue(e);
}
void PortallCarPlay::on_spp(esp_spp_cb_event_t event, esp_spp_cb_param_t *p) {
  auto *self = instance_;
  if (!self || !p) return;
  Event e{};
  switch (event) {
    case ESP_SPP_INIT_EVT: e.kind = SPP_READY; e.ok = p->init.status == ESP_SPP_SUCCESS; break;
    case ESP_SPP_CL_INIT_EVT:
      if (p->cl_init.status == ESP_SPP_SUCCESS) return;
      e.kind = CONNECT_ERROR; break;
    case ESP_SPP_START_EVT:
      e.kind = SERVER_READY; e.ok = p->start.status == ESP_SPP_SUCCESS;
      e.channel = p->start.scn;
      e.detail = static_cast<int>(p->start.status); break;
    case ESP_SPP_SRV_OPEN_EVT:
      e.kind = INCOMING; e.ok = p->srv_open.status == ESP_SPP_SUCCESS;
      e.handle = p->srv_open.handle;
      e.detail = static_cast<int>(p->srv_open.status);
      memcpy(e.peer, p->srv_open.rem_bda, 6); break;
    case ESP_SPP_SRV_STOP_EVT:
      e.kind = SERVER_STOPPED; e.ok = p->srv_stop.status == ESP_SPP_SUCCESS;
      e.channel = p->srv_stop.scn; break;
    case ESP_SPP_OPEN_EVT:
      e.kind = OPEN_RESULT; e.ok = p->open.status == ESP_SPP_SUCCESS;
      e.handle = p->open.handle; memcpy(e.peer, p->open.rem_bda, 6); break;
    case ESP_SPP_CLOSE_EVT:
      e.kind = CLOSE_RESULT; e.handle = p->close.handle;
      e.ok = p->close.status == ESP_SPP_SUCCESS; break;
    case ESP_SPP_DATA_IND_EVT:
      if (!p->data_ind.data || p->data_ind.len == 0) return;
      e.kind = DATA; e.handle = p->data_ind.handle;
      // Preserve fragments and coalesced packets; never silently truncate.
      if (p->data_ind.len > 16 * sizeof(e.data)) {
        self->overflow_.store(true);
        return;
      }
      for (size_t offset = 0; offset < p->data_ind.len; ) {
        const size_t remaining = p->data_ind.len - offset;
        e.length = static_cast<uint8_t>(remaining < sizeof(e.data) ? remaining : sizeof(e.data));
        memcpy(e.data, p->data_ind.data + offset, e.length);
        self->enqueue(e);
        offset += e.length;
      }
      return;
    case ESP_SPP_WRITE_EVT:
      e.kind = WRITE_DONE; e.handle = p->write.handle;
      e.congested = p->write.cong;
      e.ok = p->write.status == ESP_SPP_SUCCESS; break;
    case ESP_SPP_CONG_EVT:
      e.kind = CONGESTION; e.handle = p->cong.handle;
      e.congested = p->cong.cong;
      e.ok = p->cong.status == ESP_SPP_SUCCESS; break;
    default: return;
  }
  self->enqueue(e);
}
void PortallCarPlay::handle(const Event &e) {
  switch (e.kind) {
    case SDP_READY:
      if (phase_ != SDP_INIT) break;
      if (!e.ok) { finish("portall-iap2:failed"); break; }
      sdp_ready_ = true;
      if (incoming_ && cancelled_) cleanup(); else begin_spp();
      break;
    case SPP_READY:
      if (phase_ != SPP_INIT) break;
      if (!e.ok) { finish("portall-iap2:failed"); break; }
      spp_ready_ = true;
      if (incoming_) { if (cancelled_) cleanup(); else begin_server(); } else begin_search();
      break;
    case SEARCH_RESULT:
      if (phase_ != SEARCH || memcmp(e.peer, peer_, 6) != 0) break;
      ESP_LOGI(TAG, "SDP result: status=%d records=%d usable_channel=%u uuid_match=%s",
               e.detail, e.records, static_cast<unsigned>(e.channel), e.ok ? "yes" : "no");
      if (!e.ok) { finish("portall-iap2:sdp_failed"); break; }
      if (e.channel == 0) { finish("portall-iap2:not_found"); break; }
      if (e.channel == 255) { finish("portall-iap2:ambiguous"); break; }
      report("portall-iap2:connecting");
      arm(CONNECT, 25000);
      if (esp_spp_connect(ESP_SPP_SEC_AUTHENTICATE | ESP_SPP_SEC_ENCRYPT, ESP_SPP_ROLE_MASTER,
                          e.channel, peer_) != ESP_OK)
        finish("portall-iap2:failed");
      break;
    case CONNECT_ERROR:
      if (phase_ == CONNECT) finish("portall-iap2:failed", true);
      break;
    case OPEN_RESULT:
      if (phase_ != CONNECT || memcmp(e.peer, peer_, 6) != 0) {
        if (e.ok && e.handle) esp_spp_disconnect(e.handle);
        break;
      }
      if (!e.ok || !e.handle) { finish("portall-iap2:failed"); break; }
      open_link(e.handle);
      break;
    case DATA:
      if (link_active() && link_ == e.handle) receive_data(e);
      break;
    case WRITE_DONE:
    case CONGESTION:
      if (!link_active() || link_ != e.handle || (e.kind == WRITE_DONE && !tx_busy_)) break;
      if (!e.ok) { finish("portall-iap2:failed"); break; }
      // ESP-IDF can complete a write while RFCOMM is still congested.
      // Only a matching CONG_EVT(false) releases a congestion hold.
      if (e.kind == WRITE_DONE) {
        tx_busy_ = false;
        if (e.congested) tx_congested_ = true;
      } else {
        tx_congested_ = e.congested;
      }
      if (!tx_busy_ && !tx_congested_ && queued_tx_.size) {
        const auto next = queued_tx_;
        queued_tx_.size = 0;
        if (!send_frame(next)) finish("portall-iap2:failed");
      }
      break;
    case CLOSE_RESULT:
      if (link_ && link_ == e.handle) {
        link_ = 0;
        if (phase_ == LINK_STOP) {
          if (e.ok) cleanup(); else emergency_cleanup();
        } else if (phase_ == CLOSING && e.ok) phase_ = IDLE;
        else if (phase_ == CONTROL_DONE) finish(control_result_);
        else if (phase_ == LINK_CONTROL && wireless_.accepted()) finish("portall-iap2:identification_accepted");
        else if (link_active()) finish("portall-iap2:link_closed");
        else if (!discovery_cleaning() && phase_ != BLOCKED) phase_ = BLOCKED;
      }
      break;
    case SERVER_READY: case RECORD_ADDED: case RECORD_REMOVED: case INCOMING: case SERVER_STOPPED:
      handle_discovery(e);
      break;
  }
}
void PortallCarPlay::loop() {
  if (!queue_) return;
  if (incoming_ && parent_ && phase_ == LISTEN) {
    parent_->accessory_pairing_tick();
    const auto pairing = parent_->accessory_pairing_state();
    if (pairing != last_pairing_) {
      last_pairing_ = pairing;
      using P = portall_bt::AccessoryPairing;
      if (pairing == P::AUTHENTICATED) report("portall-iap2:bt_authenticated");
      else if (pairing == P::COMPARE) report("portall-iap2:confirm_pairing");
      else if (pairing == P::ENTER_PASSKEY) report("portall-iap2:enter_passkey");
      else if (pairing == P::PASSKEY_SENT) report("portall-iap2:passkey_sent");
      else if (pairing == P::METHOD_MISMATCH) finish("portall-iap2:pairing_method_mismatch");
      else if (pairing == P::ENTRY_EXPIRED) finish("portall-iap2:passkey_timeout");
      else if (pairing == P::NO_ENTRY) finish("portall-iap2:passkey_not_requested");
      else if (pairing == P::CONFIRMED) report("portall-iap2:pairing_confirmed");
      else if (pairing == P::PAIRED) report("portall-iap2:paired");
      else if (pairing == P::FAILED) finish("portall-iap2:pairing_failed");
    }
  }
  if (overflow_.exchange(false)) {
    auto handle = orphan_.exchange(0);
    if (handle) esp_spp_disconnect(handle);
    if (incoming_) emergency_cleanup();
    else {
      if (link_) esp_spp_disconnect(link_);
      phase_ = BLOCKED;
      report("portall-iap2:blocked");
    }
  }
  if (phase_ != IDLE && phase_ != BLOCKED && phase_ != CLOSING && !discovery_cleaning() && !cancelled_ && !available())
    finish("portall-iap2:cancelled", phase_ != DETECT_REPLY);
  Event e{};
  for (unsigned i = 0; i < 16 && xQueueReceive(queue_, &e, 0) == pdTRUE; ++i) handle(e);
  if (phase_ == LINK_SYNC && syn_attempts_ < 3 && !tx_busy_ && !tx_congested_ && !queued_tx_.size &&
      static_cast<int32_t>(millis() - next_syn_) >= 0) {
    if (!send_frame(link_syn(wireless_.local_seq(), offered_))) { finish("portall-iap2:failed"); return; }
  }
  if (phase_ == AUTH_CONTROL) {
    if (static_cast<int32_t>(millis() - deadline_) >= 0) {
      finish("portall-iap2:auth_timeout");
    } else if (!tx_busy_ && !tx_congested_ && !queued_tx_.size) {
      const auto previous = auth_->step();
      const auto *frame = auth_->next(wireless_, millis());
      if (frame && !send_frame(*frame)) { finish("portall-iap2:failed"); return; }
      update_accessory(previous);
    }
    return;
  }
  if (phase_ == IDLE || phase_ == BLOCKED || static_cast<int32_t>(millis() - deadline_) < 0) return;
  if (incoming_ && (discovery_pending() || discovery_cleaning())) emergency_cleanup();
  else if (phase_ == CLOSING) {
    phase_ = BLOCKED;
    report("portall-iap2:blocked");
  } else if (phase_ == LINK_SYNC) finish("portall-iap2:link_timeout");
  else if (phase_ == LINK_CONTROL) {
    if (wireless_.accepted()) finish("portall-iap2:identification_accepted");
    else if (wireless_.description_sent()) finish("portall-iap2:identification_timeout");
    else finish("portall-iap2:control_timeout");
  } else if (phase_ == CONTROL_DONE) finish(control_result_);
  else finish("portall-iap2:timeout", phase_ != DETECT_REPLY);
}

// Incoming experiment: only after explicit user action, with a single
// encrypted/authenticated RFCOMM listener shared by the two SDP records.
// Bluedroid adds registered 128-bit services to its EIR UUID list. The EIR
// is an experimental compatibility advertisement, not MFi certification.
void PortallCarPlay::start_discovery(uint8_t version, bool keyboard) {
  if (version != 1 && version != 2) return;
  if (!queue_ || busy()) {
    ESP_LOGW(TAG, "Discovery busy or blocked");
    return;
  }
  if (!available()) { report("portall-iap2:waiting_hci"); return; }
  offered_ = version;
  keyboard_ = keyboard;
  incoming_ = true;
  cancelled_ = false;
  reply_ = DetectReply{};
  last_pairing_ = portall_bt::AccessoryPairing::INACTIVE;
  parent_->set_accessory_discovery(true);
  begin_profiles();
}
bool PortallCarPlay::discovery_pending() const {
  return incoming_ && (phase_ == SDP_INIT || phase_ == SPP_INIT || phase_ == SERVER_START ||
                       phase_ == ADD_IAP || phase_ == ADD_CARPLAY);
}
bool PortallCarPlay::discovery_cleaning() const {
  return phase_ == LINK_STOP || phase_ == REMOVE_CARPLAY || phase_ == REMOVE_IAP || phase_ == SERVER_STOP;
}
void PortallCarPlay::begin_server() {
  esp_spp_start_srv_cfg_t cfg{};
  cfg.local_scn = 0;
  cfg.create_spp_record = false;
  cfg.sec_mask = ESP_SPP_SEC_AUTHENTICATE | ESP_SPP_SEC_ENCRYPT;
  cfg.role = ESP_SPP_ROLE_SLAVE;
  cfg.name = "Portall iAP2 lab";
  report("portall-iap2:registering");
  arm(SERVER_START, 10000);
  const esp_err_t err = esp_spp_start_srv_with_cfg(&cfg);
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "RFCOMM start request rejected: %s (%d)", esp_err_to_name(err), static_cast<int>(err));
    finish("portall-iap2:failed");
  }
}
void PortallCarPlay::add_record(bool carplay) {
  record_ = {};
  record_.hdr.type = ESP_SDP_TYPE_RAW;
  record_.hdr.uuid.len = ESP_UUID_LEN_128;
  memcpy(record_.hdr.uuid.uuid.uuid128, carplay ? CARPLAY_UUID : ACCESSORY_UUID, 16);
  static char iap_name[] = "Wireless iAP";
  static char cp_name[] = "CarPlay";
  record_.hdr.service_name = carplay ? cp_name : iap_name;
  // The IDF API validates strlen(name) + 1, not strlen(name).
  record_.hdr.service_name_length = carplay ? sdp_name_length(cp_name) : sdp_name_length(iap_name);
  ESP_LOGI(TAG, "SDP registering %s (name length including NUL: %u)", record_.hdr.service_name,
           static_cast<unsigned>(record_.hdr.service_name_length));
  record_.hdr.rfcomm_channel_number = server_channel_;
  record_.hdr.l2cap_psm = -1;
  record_.hdr.profile_version = -1;
  arm(carplay ? ADD_CARPLAY : ADD_IAP, 10000);
  const esp_err_t err = esp_sdp_create_record(&record_);
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "SDP create request rejected for %s: %s (%d)", record_.hdr.service_name,
             esp_err_to_name(err), static_cast<int>(err));
    finish("portall-iap2:failed");
  }
}
void PortallCarPlay::start_window() {
  if (!parent_->begin_accessory_pairing(keyboard_)) { finish("portall-iap2:failed"); return; }
  esp_bt_eir_data_t eir{};
  eir.fec_required = true;
  eir.include_name = true;
  eir.include_uuid = true;
  const esp_err_t eir_err = esp_bt_gap_config_eir_data(&eir);
  if (eir_err != ESP_OK) {
    ESP_LOGE(TAG, "EIR configuration rejected: %s (%d)", esp_err_to_name(eir_err), static_cast<int>(eir_err));
    finish("portall-iap2:failed"); return;
  }
  // Public APIs enqueue these operations; their acceptance does not prove
  // an over-the-air EIR or iOS discovery. The real phone test must prove it.
  const esp_err_t gap_err = esp_bt_gap_set_scan_mode(ESP_BT_CONNECTABLE, ESP_BT_GENERAL_DISCOVERABLE);
  if (gap_err != ESP_OK) {
    ESP_LOGE(TAG, "GAP discoverability rejected: %s (%d)", esp_err_to_name(gap_err), static_cast<int>(gap_err));
    finish("portall-iap2:failed");
    return;
  }
  visible_ = true;
  report(keyboard_ ? "portall-iap2:passkey_discoverable" : "portall-iap2:discoverable");
  arm(LISTEN, 180000);
}
void PortallCarPlay::close_window() {
  if (!visible_) return;
  if (esp_bt_gap_set_scan_mode(ESP_BT_CONNECTABLE, ESP_BT_NON_DISCOVERABLE) != ESP_OK)
    ESP_LOGW(TAG, "Could not queue hide request; restart panel if still discoverable");
  visible_ = false;
}
bool PortallCarPlay::link_active() const {
  return phase_ == DETECT_REPLY || phase_ == LINK_SYNC ||
         phase_ == LINK_CONTROL || phase_ == AUTH_CONTROL || phase_ == CONTROL_DONE;
}
bool PortallCarPlay::send_bytes(const uint8_t *data, size_t size) {
  if (!link_ || !size || size > sizeof(tx_)) return false;
  if (tx_busy_ || tx_congested_) {
    // ACKs are cumulative. A data frame can supersede an earlier
    // ACK-only frame, but an ACK must never overwrite queued data.
    if (queued_tx_.size && !(size >= LINK_HEADER && data[4] == LINK_ACK &&
                             queued_tx_.size == LINK_HEADER && queued_tx_.data[4] == LINK_ACK)) return false;
    memcpy(queued_tx_.data, data, size);
    queued_tx_.size = size;
    return true;
  }
  memcpy(tx_, data, size);
  tx_busy_ = true;
  if (esp_spp_write(link_, static_cast<int>(size), tx_) != ESP_OK) {
    tx_busy_ = false;
    return false;
  }
  if (size > LINK_HEADER && data[4] == LINK_SYN) {
    // Count and time the attempt only when it leaves the queue.
    ++syn_attempts_;
    next_syn_ = millis() + 1000;
  }
  if (phase_ == LINK_CONTROL && size > LINK_HEADER && data[7] == CONTROL_SESSION) {
    if (!wireless_.submit_description()) return false;
    ESP_LOGI(TAG, "iAP2 Bluetooth description 0x1d01 submitted (%u bytes)", static_cast<unsigned>(size));
    report("portall-iap2:identification_sent");
    arm(LINK_CONTROL, 10000);
  }
  return true;
}
void PortallCarPlay::begin_link_sync() {
  report("portall-iap2:detect_ok");
  // The earlier outbound probe remains detect-only.
  if (!incoming_) { finish("portall-iap2:detect_ok"); return; }
  reader_ = LinkReader{};
  wireless_ = WirelessProbe(static_cast<uint8_t>(millis()), offered_);
  ESP_LOGI(TAG, "iAP2 link v1, offering control session v%u", static_cast<unsigned>(offered_));
  syn_attempts_ = 0;
  report("portall-iap2:link_sync");
  arm(LINK_SYNC, 6000);
  if (!send_frame(link_syn(wireless_.local_seq(), offered_))) finish("portall-iap2:failed");
}
void PortallCarPlay::update_accessory(AccessorySession::Step previous) {
  if (auth_->step() == previous) return;  // duplicate ACKs cannot extend the deadline
  if (auth_->done()) {
    control_result_ = auth_->status();
    arm(CONTROL_DONE, 1500);
  } else {
    report(auth_->status());
    arm(AUTH_CONTROL, 15000);
  }
}
void PortallCarPlay::receive_data(const Event &e) {
  for (size_t i = 0; i < e.length && link_active(); ++i) {
    if (phase_ == DETECT_REPLY) {
      auto result = reply_.feed(e.data+i, 1);
      if (result == DetectReply::MATCH) begin_link_sync();
      else if (result == DetectReply::BAD) finish("portall-iap2:bad_reply");
      continue;
    }
    if (phase_ == CONTROL_DONE) return;
    const auto result = reader_.feed(e.data[i]);
    if (result == LinkReader::BAD) { finish("portall-iap2:link_bad_frame"); return; }
    if (result != LinkReader::PACKET) continue;
    if (reader_.flags() & LINK_RST) { finish("portall-iap2:link_reset"); return; }
    const bool accepted = wireless_.accepted();
    const auto old_peer = wireless_.peer_seq();
    const auto action = wireless_.consume(reader_);
    if (action == WirelessProbe::INVALID) { finish("portall-iap2:link_unsupported"); return; }
    if (phase_ == LINK_SYNC && wireless_.ready()) {
      // Version zero means that the peer only sent link parameters.
      ESP_LOGI(TAG, "iAP2 peer control version=%u (0=unspecified)", static_cast<unsigned>(wireless_.version()));
      report("portall-iap2:link_ready");
      arm(LINK_CONTROL, 10000);
    }
    if (!accepted && wireless_.accepted()) {
      ESP_LOGI(TAG, "iAP2 identification accepted (0x1d02)");
      report("portall-iap2:identification_accepted");
      arm(LINK_CONTROL, 5000);  // listen for a follow-up, including in the same packet
    }
    if (phase_ == AUTH_CONTROL || (auth_ && wireless_.accepted() && wireless_.message() == 0xaa00)) {
      // The Guition trace requests a certificate *after* identification.
      // Keep the entire exchange bound to that single encrypted RFCOMM link.
      const auto previous = auth_->step();
      auth_->receive(wireless_, reader_, action, old_peer != wireless_.peer_seq());
      if (action != WirelessProbe::IGNORE &&
          !send_frame(link_frame(LINK_ACK, wireless_.local_seq(), wireless_.peer_seq(), 0))) {
        finish("portall-iap2:failed");
        return;
      }
      update_accessory(previous);
      continue;
    }
    if (action == WirelessProbe::IGNORE) continue;
    if (action == WirelessProbe::MESSAGE) {
      ESP_LOGI(TAG, "iAP2 %s control id=0x%04x", wireless_.description_sent() ? "next" : "first",
               static_cast<unsigned>(wireless_.message()));
      if (wireless_.wants_description()) {
        report("portall-iap2:identification_requested");
        const auto frame = BluetoothDescription{}.build(wireless_, esp_bt_dev_get_address());
        if (!frame.size) {
          ESP_LOGW(TAG, "Check local USB Bluetooth address and peer frame limit (%u)",
                   static_cast<unsigned>(wireless_.peer_limit()));
          finish("portall-iap2:identification_unavailable");
          return;
        }
        // The data frame also acknowledges the StartIdentification request.
        if (!wireless_.queue_description() || !send_frame(frame)) {
          finish("portall-iap2:failed");
          return;
        }
        continue;
      }
    }
    if (!send_frame(link_frame(LINK_ACK, wireless_.local_seq(), wireless_.peer_seq(), 0))) {
      finish("portall-iap2:failed");
      return;
    }
    if (action == WirelessProbe::MESSAGE) {
      if (wireless_.message() == 0x1d03) {
        const auto &fields = wireless_.rejection();
        for (size_t n = 0; n < fields.count; ++n)
          ESP_LOGI(TAG, "iAP2 rejected parameter=%u", static_cast<unsigned>(fields.ids[n]));
        if (fields.truncated) ESP_LOGI(TAG, "iAP2 additional rejected parameters omitted");
      }
      control_result_ = wireless_.description_sent() && wireless_.message() == 0x1d00
                            ? "portall-iap2:identification_repeated"
                            : control_status(wireless_.message());
      // End after link acknowledgement. Never supply a fabricated
      // certificate or send Wi-Fi credentials to an unauthenticated peer.
      arm(CONTROL_DONE, 1500);
    }
  }
}
void PortallCarPlay::open_link(uint32_t handle) {
  link_ = handle;
  reply_ = DetectReply{};
  tx_busy_ = false;
  tx_congested_ = false;
  queued_tx_ = SmallFrame{};
  if (incoming_) close_window();
  report("portall-iap2:rfcomm_open");
  arm(DETECT_REPLY, 5000);
  if (!send_bytes(DETECT, sizeof(DETECT))) finish("portall-iap2:failed");
}
void PortallCarPlay::cleanup() {
  close_window();
  if (link_) {
    // Wait for the close callback before removing the server and SDP slots.
    // Previously the teardown raced the open RFCOMM slot.
    arm(LINK_STOP, 5000);
    if (esp_spp_disconnect(link_) != ESP_OK) emergency_cleanup();
    return;
  }
  if (carplay_record_ >= 0) {
    arm(REMOVE_CARPLAY, 5000);
    if (esp_sdp_remove_record(carplay_record_) != ESP_OK) emergency_cleanup();
  } else if (iap_record_ >= 0) {
    arm(REMOVE_IAP, 5000);
    if (esp_sdp_remove_record(iap_record_) != ESP_OK) emergency_cleanup();
  } else if (server_channel_) {
    arm(SERVER_STOP, 5000);
    if (esp_spp_stop_srv_scn(server_channel_) != ESP_OK) emergency_cleanup();
  } else {
    if (!parent_->end_accessory_pairing()) { emergency_cleanup(); return; }
    parent_->set_accessory_discovery(false);
    incoming_ = false;
    cancelled_ = false;
    phase_ = IDLE;
  }
}
void PortallCarPlay::emergency_cleanup() {
  if (auth_ && auth_->step() != AccessorySession::OFF) auth_->reset(wireless_);
  close_window();
  // Retain the guard until restart if teardown is uncertain; no auto-confirm.
  parent_->end_accessory_pairing();
  // Only the optional lab owns these APIs. Deinit also removes records whose
  // creation callback was lost. No retry until reboot if cleanup is uncertain.
  if (link_) esp_spp_disconnect(link_);
  if (spp_ready_ || phase_ == SPP_INIT) esp_spp_deinit();
  if (sdp_ready_ || phase_ == SDP_INIT) esp_sdp_deinit();
  link_ = 0;
  phase_ = BLOCKED;
  report("portall-iap2:blocked");
}
void PortallCarPlay::handle_discovery(const Event &e) {
  switch (e.kind) {
    case SERVER_READY:
      if (phase_ != SERVER_START) {
        if (e.ok && e.channel) esp_spp_stop_srv_scn(e.channel);
        return;
      }
      ESP_LOGI(TAG, "RFCOMM start callback: status=%d channel=%u", e.detail, static_cast<unsigned>(e.channel));
      if (!e.ok || e.channel == 0) { finish("portall-iap2:failed"); return; }
      server_channel_ = e.channel;
      if (cancelled_) cleanup(); else add_record(false);
      return;
    case RECORD_ADDED:
      if (phase_ != ADD_IAP && phase_ != ADD_CARPLAY) {
        if (e.ok && e.detail >= 0) esp_sdp_remove_record(e.detail);
        return;
      }
      ESP_LOGI(TAG, "SDP %s callback: status=%d handle=%d",
               phase_ == ADD_IAP ? "Wireless iAP" : "CarPlay", e.records, e.detail);
      if (!e.ok || e.detail < 0) { finish("portall-iap2:failed"); return; }
      if (phase_ == ADD_IAP) {
        iap_record_ = e.detail;
        if (cancelled_) cleanup(); else add_record(true);
      } else {
        carplay_record_ = e.detail;
        if (cancelled_) cleanup(); else start_window();
      }
      return;
    case INCOMING:
      ESP_LOGI(TAG, "RFCOMM incoming callback: status=%d", e.detail);
      if (!e.ok || !e.handle) return;
      if (phase_ != LISTEN || !incoming_ || cancelled_ || !available() ||
          !parent_->accessory_accept_rfcomm(e.peer)) {
        esp_spp_disconnect(e.handle);
        return;
      }
      open_link(e.handle);
      return;
    case RECORD_REMOVED:
      if (phase_ != REMOVE_CARPLAY && phase_ != REMOVE_IAP) return;
      if (!e.ok || e.detail != (phase_ == REMOVE_CARPLAY ? carplay_record_ : iap_record_)) {
        emergency_cleanup(); return;
      }
      if (phase_ == REMOVE_CARPLAY) carplay_record_ = -1;
      else iap_record_ = -1;
      cleanup();
      return;
    case SERVER_STOPPED:
      if (phase_ != SERVER_STOP) return;
      if (!e.ok || e.channel != server_channel_) { emergency_cleanup(); return; }
      server_channel_ = 0;
      cleanup();
      return;
    default: return;
  }
}
}  // namespace esphome::portall_carplay
