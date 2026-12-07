// SPDX-License-Identifier: MIT
#include "portall_carplay.h"
#include "esphome/core/log.h"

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
  if (!queue_ || phase_ != IDLE) {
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
  reply_ = DetectReply{};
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
    begin_search();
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
  report(state);
  if (link_) {
    arm(CLOSING, 5000);
    if (esp_spp_disconnect(link_) != ESP_OK) phase_ = BLOCKED;
  } else {
    // No cancel API for an in-flight SDP search or RFCOMM connection. Never
    // reuse its callbacks for another peer after a timeout; restart required.
    phase_ = pending ? BLOCKED : IDLE;
  }
}
void PortallCarPlay::stop() {
  if (phase_ == IDLE || phase_ == BLOCKED || phase_ == CLOSING) return;
  finish("portall-iap2:cancelled", phase_ != DETECT_REPLY);
}
void PortallCarPlay::enqueue(const Event &event) {
  if (xQueueSend(queue_, &event, 0) != pdTRUE) {
    if (event.kind == OPEN_RESULT && event.ok) orphan_.store(event.handle);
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
  } else if (event == ESP_SDP_SEARCH_COMP_EVT) {
    e.kind = SEARCH_RESULT;
    e.ok = p->search.status == ESP_SDP_SUCCESS;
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
    case ESP_SPP_OPEN_EVT:
      e.kind = OPEN_RESULT; e.ok = p->open.status == ESP_SPP_SUCCESS;
      e.handle = p->open.handle; memcpy(e.peer, p->open.rem_bda, 6); break;
    case ESP_SPP_CLOSE_EVT:
      e.kind = CLOSE_RESULT; e.handle = p->close.handle;
      e.ok = p->close.status == ESP_SPP_SUCCESS; break;
    case ESP_SPP_DATA_IND_EVT:
      if (!p->data_ind.data || p->data_ind.len == 0) return;
      e.kind = DATA; e.handle = p->data_ind.handle;
      e.length = p->data_ind.len < sizeof(e.data) ? p->data_ind.len : sizeof(e.data);
      memcpy(e.data, p->data_ind.data, e.length); break;
    case ESP_SPP_WRITE_EVT:
      if (p->write.status == ESP_SPP_SUCCESS) return;
      e.kind = WRITE_ERROR; e.handle = p->write.handle; break;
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
      begin_spp();
      break;
    case SPP_READY:
      if (phase_ != SPP_INIT) break;
      if (!e.ok) { finish("portall-iap2:failed"); break; }
      spp_ready_ = true;
      begin_search();
      break;
    case SEARCH_RESULT:
      if (phase_ != SEARCH || memcmp(e.peer, peer_, 6) != 0) break;
      if (!e.ok || e.channel == 0) { finish("portall-iap2:not_found"); break; }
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
      link_ = e.handle;
      report("portall-iap2:rfcomm_open");
      arm(DETECT_REPLY, 5000);
      memcpy(detect_, DETECT, sizeof(DETECT));
      if (esp_spp_write(link_, sizeof(detect_), detect_) != ESP_OK)
        finish("portall-iap2:failed");
      break;
    case DATA:
      if (phase_ == DETECT_REPLY && link_ == e.handle) {
        auto result = reply_.feed(e.data, e.length);
        if (result == DetectReply::MATCH) finish("portall-iap2:detect_ok");
        else if (result == DetectReply::BAD) finish("portall-iap2:bad_reply");
      }
      break;
    case WRITE_ERROR:
      if (phase_ == DETECT_REPLY && link_ == e.handle) finish("portall-iap2:failed");
      break;
    case CLOSE_RESULT:
      if (link_ && link_ == e.handle) {
        link_ = 0;
        if (phase_ == CLOSING && e.ok) phase_ = IDLE;
        else if (phase_ == DETECT_REPLY) finish("portall-iap2:failed");
        else phase_ = BLOCKED;
      }
      break;
  }
}
void PortallCarPlay::loop() {
  if (!queue_) return;
  if (overflow_.exchange(false)) {
    auto handle = orphan_.exchange(0);
    if (handle) esp_spp_disconnect(handle);
    if (link_) esp_spp_disconnect(link_);
    phase_ = BLOCKED;
    report("portall-iap2:blocked");
  }
  if (phase_ != IDLE && phase_ != BLOCKED && phase_ != CLOSING && !available())
    finish("portall-iap2:cancelled", phase_ != DETECT_REPLY);
  Event e{};
  for (unsigned i = 0; i < 16 && xQueueReceive(queue_, &e, 0) == pdTRUE; ++i) handle(e);
  if (phase_ == IDLE || phase_ == BLOCKED || static_cast<int32_t>(millis() - deadline_) < 0) return;
  if (phase_ == CLOSING) {
    phase_ = BLOCKED;
    report("portall-iap2:blocked");
  } else finish("portall-iap2:timeout", phase_ != DETECT_REPLY);
}
}  // namespace esphome::portall_carplay
