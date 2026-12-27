// SPDX-License-Identifier: MIT
#pragma once
#include "probe_protocol.h"

namespace esphome::portall_carplay {
// Experimental v1 link synchronization only. No accessory identity or
// authentication response is generated. All receive memory is bounded.
constexpr uint8_t LINK_SYN = 0x80, LINK_ACK = 0x40, LINK_RST = 0x10;
constexpr size_t LINK_HEADER = 9, LINK_LIMIT = 512;
constexpr uint8_t CONTROL_SESSION = 10;
inline uint8_t checksum(const uint8_t *p, size_t n) {
  uint8_t sum = 0;
  for (size_t i = 0; i < n; ++i) sum = static_cast<uint8_t>(sum + p[i]);
  return static_cast<uint8_t>(0U - sum);
}
inline uint16_t be16(const uint8_t *p) {
  return static_cast<uint16_t>((uint16_t(p[0]) << 8) | p[1]);
}
struct SmallFrame {
  uint8_t data[32]{};
  size_t size{0};
};
inline SmallFrame link_frame(uint8_t flags, uint8_t seq, uint8_t ack,
                             uint8_t session, const uint8_t *payload = nullptr, size_t n = 0) {
  SmallFrame frame;
  if (n > sizeof(frame.data) - 10 || (n && !payload)) return frame;
  frame.size = LINK_HEADER + (n ? n + 1 : 0);
  auto *p = frame.data;
  p[0] = 0xff; p[1] = 0x5a; p[2] = 0; p[3] = static_cast<uint8_t>(frame.size);
  p[4] = flags; p[5] = seq; p[6] = ack; p[7] = session;
  p[8] = checksum(p, 8);
  if (n) {
    memcpy(p + LINK_HEADER, payload, n);
    p[LINK_HEADER+n] = checksum(payload, n);
  }
  return frame;
}
inline SmallFrame link_syn(uint8_t seq) {
  // v1, single outstanding frame, 512-byte RX, 1s retry, 100ms ACK,
  // three retransmissions, one cumulative ACK, control session v1.
  constexpr uint8_t lsp[] = {1,1,2,0,3,232,0,100,3,1,CONTROL_SESSION,0,1};
  return link_frame(LINK_SYN,seq,0,0,lsp,sizeof(lsp));
}
class LinkReader {
 public:
  enum Result { WAIT, PACKET, BAD };
  Result feed(uint8_t byte) {
    if (used_ >= sizeof(data_)) return BAD;
    data_[used_++] = byte;
    if (used_ == 1 && byte != 0xff) return BAD;
    if (used_ == 2 && byte != 0x5a && byte != 0x55) return BAD;
    if (used_ >= 2 && data_[1] == 0x55) {
      // The peer may repeat the detection marker at a frame boundary.
      if (byte != DETECT[used_-1]) return BAD;
      if (used_ == sizeof(DETECT)) used_ = 0;
      return WAIT;
    }
    if (used_ == 4) {
      expected_ = be16(data_+2);
      if (expected_ < LINK_HEADER || expected_ == 10 || expected_ > LINK_LIMIT) return BAD;
    }
    if (used_ == LINK_HEADER && checksum(data_, LINK_HEADER) != 0) return BAD;
    if (used_ < LINK_HEADER || used_ != expected_) return WAIT;
    if (used_ > LINK_HEADER && checksum(data_+LINK_HEADER,used_-LINK_HEADER) != 0) return BAD;
    size_ = used_;
    used_ = 0;
    return PACKET;
  }
  uint8_t flags() const { return data_[4]; }
  uint8_t seq() const { return data_[5]; }
  uint8_t ack() const { return data_[6]; }
  uint8_t session() const { return data_[7]; }
  const uint8_t *payload() const { return data_+LINK_HEADER; }
  size_t payload_size() const { return size_ > LINK_HEADER ? size_-LINK_HEADER-1 : 0; }
  bool sync_reply(uint8_t local_seq, uint8_t &control) const {
    const auto n = payload_size();
    const auto *p = payload();
    if (flags() != (LINK_SYN|LINK_ACK) || ack() != local_seq || session() != 0 ||
        n < 13 || (n-10)%3 || p[0] != 1 || p[1] == 0 || be16(p+2) < 16) return false;
    bool found = false;
    for (size_t i = 10; i < n; i+=3) {
      if (p[i+1] != 0) continue;
      if (found || !p[i] || p[i+2] != 1) return false;
      found = true; control = p[i];
    }
    return found;
  }
  bool first_control(uint8_t local_seq, uint8_t peer_seq, uint8_t control, uint16_t &message) const {
    const auto n = payload_size();
    const auto *p = payload();
    if (flags() != LINK_ACK || ack() != local_seq || seq() != static_cast<uint8_t>(peer_seq+1) ||
        session() != control || n < 6 || be16(p) != 0x4040 || be16(p+2) < 6 || be16(p+2) > n)
      return false;
    message = be16(p+4);
    return true;
  }
 private:
  uint8_t data_[LINK_LIMIT]{};
  size_t used_{0}, expected_{0}, size_{0};
};
}  // namespace esphome::portall_carplay
