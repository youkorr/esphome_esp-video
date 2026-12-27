// SPDX-License-Identifier: MIT
#pragma once
#include <cstdint>
#include <cstring>
#include <string>
#include <cstdio>

namespace esphome::portall_bt {
// Used under the parent's mutex. Only a live, single-peer comparison can be
// accepted, once, and only with the six digits seen on the phone.
class AccessoryPairing {
 public:
  enum State { INACTIVE, READY, AUTHENTICATED, COMPARE, CONFIRMED, PAIRED, FAILED };
  static constexpr uint32_t LIMIT_MS = 25000;
  void begin() { state = READY; code = 0; deadline = 0; memset(peer, 0, sizeof(peer)); }
  void end() { state = INACTIVE; code = 0; deadline = 0; memset(peer, 0, sizeof(peer)); }
  bool request(const uint8_t *addr, uint32_t value, uint32_t now) {
    if (value > 999999 || (state != READY && (state != AUTHENTICATED || !same_peer(addr)))) return false;
    memcpy(peer, addr, 6);
    code = value;
    deadline = now + LIMIT_MS;
    state = COMPARE;
    return true;
  }
  bool expired(uint32_t now) const { return state == COMPARE && static_cast<int32_t>(now - deadline) >= 0; }
  std::string digits() const {
    if (state != COMPARE) return "";
    char buf[7];
    snprintf(buf, sizeof(buf), "%06u", static_cast<unsigned>(code));
    return buf;
  }
  bool accepts(const std::string &value, uint32_t now) const {
    return state == COMPARE && !expired(now) && value == digits();
  }
  bool same_peer(const uint8_t *addr) const {
    return (state == AUTHENTICATED || state == COMPARE || state == CONFIRMED || state == PAIRED || state == FAILED) &&
           memcmp(peer, addr, 6) == 0;
  }
  // GAP auth success may precede the real numeric comparison, or may be
  // a reconnect using a previously stored key. Neither is user approval.
  bool auth(const uint8_t *addr, bool ok) {
    if (state == READY) {
      if (!ok) return false;
      memcpy(peer, addr, 6);
      state = AUTHENTICATED;
      return true;
    }
    if (!same_peer(addr) || state == FAILED) return false;
    if (!ok) state = FAILED;
    else if (state == CONFIRMED) state = PAIRED;
    // Success while comparing does not authorize or cancel the comparison.
    // Repeated successful callbacks also leave PAIRED stable.
    return true;
  }
  bool allows_rfcomm(const uint8_t *addr) const {
    // The listener itself requires encrypted/authenticated RFCOMM.
    // A prior bond can open it with no fresh GAP callback. Never accept
    // while a comparison is pending or for a different selected peer.
    return state == READY || ((state == AUTHENTICATED || state == PAIRED) && same_peer(addr));
  }
  State state{INACTIVE};
  uint8_t peer[6]{};
  uint32_t code{0}, deadline{0};
};
}  // namespace esphome::portall_bt
