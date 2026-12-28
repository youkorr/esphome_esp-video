// SPDX-License-Identifier: MIT
#pragma once
#include "probe_protocol.h"

namespace esphome::portall_carplay {
// Bounded v1 link transport. Only control v2 can send a description.
// The optional accessory session makes no network configuration changes.
constexpr uint8_t LINK_SYN = 0x80, LINK_ACK = 0x40, LINK_RST = 0x10;
constexpr size_t LINK_HEADER = 9, LINK_LIMIT = 512;
constexpr size_t TX_LIMIT = 192;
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
  uint8_t data[TX_LIMIT]{};
  size_t size{0};
};
inline SmallFrame link_frame(uint8_t flags, uint8_t seq, uint8_t ack,
                             uint8_t session, const uint8_t *payload = nullptr, size_t n = 0) {
  SmallFrame frame;
  if (n > sizeof(frame.data) - 10 || (n && !payload)) return frame;
  frame.size = LINK_HEADER + (n ? n + 1 : 0);
  auto *p = frame.data;
  p[0] = 0xff; p[1] = 0x5a;
  p[2] = static_cast<uint8_t>(frame.size >> 8); p[3] = static_cast<uint8_t>(frame.size);
  p[4] = flags; p[5] = seq; p[6] = ack; p[7] = session;
  p[8] = checksum(p, 8);
  if (n) {
    memcpy(p + LINK_HEADER, payload, n);
    p[LINK_HEADER+n] = checksum(payload, n);
  }
  return frame;
}
inline SmallFrame link_syn(uint8_t seq, uint8_t version = 2) {
  // v1, single outstanding frame, 512-byte RX, 1s retry, 100ms ACK,
  // Link version stays 1. Only the *control session* version differs.
  if (version != 1 && version != 2) return {};
  const uint8_t lsp[] = {1,1,2,0,3,232,0,100,3,1,CONTROL_SESSION,0,version};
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
 private:
  uint8_t data_[LINK_LIMIT]{};
  size_t used_{0}, expected_{0}, size_{0};
};

// Record only rejection parameter IDs, never their values. Headers
// and values can each span multiple link packets.
struct RejectionFields {
  uint16_t ids[8]{};
  size_t count{0};
  bool truncated{false};
  bool feed(uint8_t byte, size_t remaining) {
    if (skip_) {
      --skip_;
    } else {
      header_[used_++] = byte;
      if (used_ == sizeof(header_)) {
        used_ = 0;
        const auto length = be16(header_);
        if (length < 4 || length - 4U > remaining) return false;
        skip_ = length - 4;
        if (count < sizeof(ids) / sizeof(ids[0])) ids[count++] = be16(header_ + 2);
        else truncated = true;
      }
    }
    return remaining || (!used_ && !skip_);
  }
 private:
  uint8_t header_[4]{};
  size_t used_{0}, skip_{0};
};

// Preserve sequence numbers between messages. The only parameter bytes
// retained are a single bounded challenge for a registered accessory SDK.
class WirelessProbe {
 public:
  enum Result { INVALID, IGNORE, ACK_PEER, MESSAGE };
  static constexpr size_t MAX_CONTROL = 4096;
  WirelessProbe(uint8_t local, uint8_t version) : local_(local), offered_(version) {}
  bool ready() const { return ready_; }
  uint8_t local_seq() const { return local_; }
  uint8_t peer_seq() const { return peer_; }
  uint16_t peer_limit() const { return peer_limit_; }
  uint8_t version() const { return version_; }
  uint16_t message() const { return complete_ ? be16(header_ + 4) : 0; }
  bool wants_description() const {
    return stage_ == FIRST && version_ == 2 && message() == 0x1d00;
  }
  bool description_sent() const { return stage_ == SENT || stage_ == ACCEPTED; }
  bool accepted() const { return stage_ == ACCEPTED; }
  size_t body_size() const { return complete_ ? expected_ - sizeof(header_) : 0; }
  const uint8_t *challenge() const {
    return message() == 0xaa02 && capture_ && body_size() == sizeof(challenge_) &&
           be16(challenge_) == sizeof(challenge_) && be16(challenge_ + 2) == 0
               ? challenge_ + 4 : nullptr;
  }
  const RejectionFields &rejection() const { return rejected_; }
  bool queue_description() {
    if (!wants_description()) return false;
    stage_ = QUEUED;
    return true;
  }
  // Called only when the SPP write has actually been submitted.
  bool submit_description() {
    if (stage_ != QUEUED) return false;
    ++local_;
    stage_ = SENT;
    reset_message();
    return true;
  }

  Result consume(const LinkReader &packet) {
    // Duplicate request or old link ACK while a prior SPP write drains.
    // The queued reply will already acknowledge this packet.
    if (stage_ == QUEUED)
      return packet.flags() == LINK_ACK && packet.seq() == peer_ && packet.ack() == local_ ? IGNORE : INVALID;
    if (complete_ || (offered_ != 1 && offered_ != 2)) return INVALID;
    const auto flags = packet.flags();
    const auto size = packet.payload_size();
    const auto *data = packet.payload();
    if ((flags & LINK_ACK) && packet.ack() != local_) {
      if (description_sent() && flags == LINK_ACK && packet.seq() == peer_ &&
          packet.ack() == static_cast<uint8_t>(local_ - 1)) return IGNORE;
      return INVALID;
    }
    if (flags == LINK_SYN || flags == (LINK_SYN | LINK_ACK)) {
      if (has_data_ || packet.session() || size < 10 || (size - 10) % 3 || data[0] != 1 ||
          !data[1] || be16(data + 2) < 16) return INVALID;
      // A peer can return the ten link parameters alone. The sole
      // offered control session then remains the only acceptable one.
      uint8_t version = 0;
      for (size_t i = 10; i < size; i += 3) {
        if (data[i + 1] != 0) {
          if (data[i] == CONTROL_SESSION) return INVALID;
          continue;
        }
        if (version || data[i] != CONTROL_SESSION || !data[i+2] || data[i+2] > offered_)
          return INVALID;
        version = data[i + 2];
      }
      if (!version && size > 10) return INVALID;
      if (sync_ && (peer_ != packet.seq() || version_ != version || peer_limit_ != be16(data + 2)))
        return INVALID;
      peer_limit_ = be16(data + 2);
      peer_ = packet.seq();
      sync_ = true;
      version_ = version;
      if (flags & LINK_ACK) ready_ = true;
      return ACK_PEER;
    }
    if (flags != LINK_ACK || !sync_) return INVALID;
    if (!size) {
      if (packet.session() != 0 || packet.seq() != peer_) return INVALID;
      ready_ = true;
      return IGNORE;
    }
    if (packet.session() != CONTROL_SESSION) return INVALID;
    if (packet.seq() == peer_ && has_data_) return ACK_PEER;  // retransmission
    if (packet.seq() != static_cast<uint8_t>(peer_ + 1)) return INVALID;
    ready_ = true;
    has_data_ = true;
    peer_ = packet.seq();
    for (size_t i = 0; i < size; ++i) {
      if (received_ < sizeof(header_)) header_[received_] = data[i];
      else if (capture_ && be16(header_ + 4) == 0xaa02) {
        const size_t index = received_ - sizeof(header_);
        if (index >= sizeof(challenge_)) return INVALID;
        challenge_[index] = data[i];
      }
      ++received_;
      if (received_ == 2 && be16(header_) != 0x4040) return INVALID;
      if (received_ == 4) {
        expected_ = be16(header_ + 2);
        if (expected_ < sizeof(header_) || expected_ > MAX_CONTROL) return INVALID;
      }
      if (received_ > sizeof(header_) && be16(header_ + 4) == 0x1d03 && stage_ == SENT &&
          !rejected_.feed(data[i], expected_ - received_)) return INVALID;
      if (received_ == expected_) {
        const auto id = be16(header_ + 4);
        if (id == 0x1d02 || id == 0x1d03) {
          if (stage_ != SENT) return INVALID;
          if (id == 0x1d02) {
            if (expected_ != sizeof(header_)) return INVALID;
            stage_ = ACCEPTED;
            reset_message();
            continue;  // another control message can share this packet
          }
        }
        if (i + 1 != size) return INVALID;
        complete_ = true;
        return MESSAGE;
      }
    }
    return ACK_PEER;
  }

 private:
  friend class AccessorySession;
  void expect_response(bool capture_challenge) {
    reset_message();
    capture_ = capture_challenge;
    memset(challenge_, 0, sizeof(challenge_));
  }
  void reset_message() {
    received_ = expected_ = 0;
    complete_ = false;
  }
  enum Stage { FIRST, QUEUED, SENT, ACCEPTED };
  Stage stage_{FIRST};
  RejectionFields rejected_{};
  uint16_t peer_limit_{0};
  uint8_t local_, offered_, peer_{0}, version_{0};
  bool sync_{false}, ready_{false}, complete_{false}, has_data_{false};
  bool capture_{false};
  uint8_t challenge_[36]{};  // 4-byte parameter header + 32-byte challenge
  uint8_t header_[6]{};
  size_t received_{0}, expected_{0};
};

inline const char *control_status(uint16_t id) {
  switch (id) {
    case 0xaa00: return "portall-iap2:auth_required";
    case 0x1d00: return "portall-iap2:identification_requested";
    case 0x1d03: return "portall-iap2:identification_rejected";
    case 0xaa04: return "portall-iap2:auth_rejected";
    case 0x5702: return "portall-iap2:wifi_requested";
    case 0x4300: return "portall-iap2:availability_message";
    default: return "portall-iap2:control_seen";
  }
}
}  // namespace esphome::portall_carplay
