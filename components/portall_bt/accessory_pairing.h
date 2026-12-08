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
  enum State { INACTIVE, READY, COMPARE, CONFIRMED, PAIRED, FAILED };
  static constexpr uint32_t LIMIT_MS = 25000;
  void begin() { state = READY; code = 0; deadline = 0; memset(peer, 0, sizeof(peer)); }
  void end() { state = INACTIVE; code = 0; deadline = 0; memset(peer, 0, sizeof(peer)); }
  bool request(const uint8_t *addr, uint32_t value, uint32_t now) {
    if (state != READY || value > 999999) return false;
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
    return (state == COMPARE || state == CONFIRMED || state == PAIRED || state == FAILED) &&
           memcmp(peer, addr, 6) == 0;
  }
  State state{INACTIVE};
  uint8_t peer[6]{};
  uint32_t code{0}, deadline{0};
};
}  // namespace esphome::portall_bt
