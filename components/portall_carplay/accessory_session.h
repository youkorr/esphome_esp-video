// SPDX-License-Identifier: MIT
#pragma once
#include "link_probe.h"

namespace esphome::portall_carplay {
// Optional adapter for a locally provisioned, authorized MFi implementation.
// A provider owns all private key operations. Calls must not block loop().
// Only the public certificate and protocol response cross this boundary.
// No provider, keys, or simulated session are included in panel builds.
class AccessoryProvider {
 public:
  enum Result { PENDING, READY, FAILED };
  virtual ~AccessoryProvider() = default;
  virtual bool request_certificate() = 0;
  // Copy the 32 bytes before returning. The link reuses its receive buffer.
  virtual bool request_response(const uint8_t *challenge) = 0;
  // READY writes one result, at most capacity bytes. No writes on PENDING.
  virtual Result poll(uint8_t *out, size_t capacity, size_t &written) = 0;
  // Cancel pending work and discard any results belonging to this peer.
  virtual void end_session() = 0;
};

// One outstanding frame. Only the peer's iAP2 acknowledgement advances the
// cursor. A successful RFCOMM write is not evidence that the peer accepted it.
class AccessorySession {
 public:
  explicit AccessorySession(AccessoryProvider &provider) : provider_(provider) {}
  enum Step { OFF, READING, CERTIFICATE, CHALLENGE, SIGNING, RESPONSE, VERDICT,
              ACCEPTED, REJECTED, UNAVAILABLE, INVALID, TIMED_OUT };
  Step step() const { return step_; }
  bool active() const { return step_ != OFF && step_ < ACCEPTED; }
  bool done() const { return step_ >= ACCEPTED; }
  const char *status() const {
    switch (step_) {
      case READING: return "portall-iap2:auth_reading";
      case CERTIFICATE: return "portall-iap2:auth_certificate";
      case CHALLENGE: return "portall-iap2:auth_challenge";
      case SIGNING: return "portall-iap2:auth_signing";
      case RESPONSE: return "portall-iap2:auth_response";
      case VERDICT: return "portall-iap2:auth_verdict";
      case ACCEPTED: return "portall-iap2:auth_accepted";
      case REJECTED: return "portall-iap2:auth_rejected";
      case UNAVAILABLE: return "portall-iap2:auth_unavailable";
      case TIMED_OUT: return "portall-iap2:auth_timeout";
      default: return "portall-iap2:auth_invalid";
    }
  }

  void reset(WirelessProbe &link) {
    if (step_ != OFF) provider_.end_session();
    link.expect_response(false);
    step_ = OFF;
    offset_ = length_ = outstanding_ = attempts_ = 0;
    memset(bytes_, 0, sizeof(bytes_));
    last_ = {};
  }

  // Called after the link verified the checksums, sequence and ACK. No
  // unsolicited result and no provider callback can declare acceptance.
  void receive(WirelessProbe &link, const LinkReader &packet, WirelessProbe::Result result,
               bool new_data) {
    if (result == WirelessProbe::INVALID || !link.accepted() || link.version() != 2 || done()) {
      step_ = INVALID;
      return;
    }
    if (outstanding_ && packet.ack() == link.local_seq()) {
      offset_ += outstanding_;
      outstanding_ = attempts_ = 0;
      if (offset_ == length_) {
        step_ = step_ == CERTIFICATE ? CHALLENGE : VERDICT;
        offset_ = length_ = 0;
      }
    }
    if (!new_data) return;
    if (result == WirelessProbe::MESSAGE && link.message() == 0xaa04 && active()) {
      step_ = REJECTED;
      return;
    }
    if (step_ != OFF && step_ != CHALLENGE && step_ != VERDICT) {
      step_ = INVALID;
      return;
    }
    if (result != WirelessProbe::MESSAGE) return;
    if (step_ == OFF && link.message() == 0xaa00 && !link.body_size()) {
      step_ = provider_.request_certificate() ? READING : UNAVAILABLE;
      link.expect_response(true);
    } else if (step_ == CHALLENGE && link.challenge()) {
      step_ = provider_.request_response(link.challenge()) ? SIGNING : UNAVAILABLE;
      link.expect_response(false);
    } else if (step_ == VERDICT && link.message() == 0xaa05 && !link.body_size()) {
      step_ = ACCEPTED;
    } else {
      step_ = INVALID;
    }
  }

  // Only call with a free, uncongested SPP writer. Submit immediately or
  // tear down the session on failure. Retries reuse the exact same bytes.
  const SmallFrame *next(WirelessProbe &link, uint32_t now) {
    if (step_ == READING || step_ == SIGNING) {
      const bool certificate = step_ == READING;
      const size_t capacity = certificate ? sizeof(bytes_) - 10 : 64;
      size_t n = 0;
      const auto result = provider_.poll(bytes_ + 10, capacity, n);
      if (result == AccessoryProvider::PENDING) return nullptr;
      if (result != AccessoryProvider::READY || n == 0 || n > capacity || (!certificate && n != 64)) {
        step_ = UNAVAILABLE;
        return nullptr;
      }
      length_ = n + 10;
      put(0, 0x4040);
      put(2, length_);
      put(4, certificate ? 0xaa01 : 0xaa03);
      put(6, n + 4);
      put(8, 0);
      step_ = certificate ? CERTIFICATE : RESPONSE;
    }
    if (step_ != CERTIFICATE && step_ != RESPONSE) return nullptr;
    if (outstanding_) {
      if (static_cast<int32_t>(now - retry_at_) < 0) return nullptr;
      if (attempts_ >= 4) {
        step_ = TIMED_OUT;
        return nullptr;
      }
    } else {
      const size_t limit = link.peer_limit() < TX_LIMIT ? link.peer_limit() : TX_LIMIT;
      if (limit < 16 || offset_ >= length_) {
        step_ = INVALID;
        return nullptr;
      }
      const size_t room = limit - LINK_HEADER - 1;
      outstanding_ = length_ - offset_ < room ? length_ - offset_ : room;
      last_ = link_frame(LINK_ACK, ++link.local_, link.peer_seq(), CONTROL_SESSION,
                         bytes_ + offset_, outstanding_);
    }
    ++attempts_;
    retry_at_ = now + 1000;
    return &last_;
  }

 private:
  void put(size_t index, size_t value) {
    bytes_[index] = static_cast<uint8_t>(value >> 8);
    bytes_[index + 1] = static_cast<uint8_t>(value);
  }
  AccessoryProvider &provider_;
  Step step_{OFF};
  uint8_t bytes_[WirelessProbe::MAX_CONTROL]{};
  size_t offset_{0}, length_{0}, outstanding_{0}, attempts_{0};
  uint32_t retry_at_{0};
  SmallFrame last_{};
};
}  // namespace esphome::portall_carplay
