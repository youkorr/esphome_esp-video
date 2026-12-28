// SPDX-License-Identifier: MIT
#pragma once
#include <cstdint>
#include <cstring>
#include <string>
#include <cstdio>

namespace esphome::portall_bt {
// Used under the parent's mutex. Numeric Comparison and Passkey Entry
// have different GAP replies. A new search explicitly selects one mode.
class AccessoryPairing {
 public:
  enum State { INACTIVE, READY, AUTHENTICATED, COMPARE, CONFIRMED, PAIRED, FAILED,
               ENTER_PASSKEY, PASSKEY_SENT, METHOD_MISMATCH, ENTRY_EXPIRED, NO_ENTRY };
  static constexpr uint32_t LIMIT_MS = 25000;
  void begin(bool keyboard = false) { end(); keyboard_ = keyboard; state = READY; }
  void end() { state = INACTIVE; keyboard_ = false; code = 0; deadline = 0; memset(peer, 0, sizeof(peer)); }
  bool keyboard() const { return keyboard_; }
  bool can_request(const uint8_t *addr) const {
    return state == READY || (state == AUTHENTICATED && same_peer(addr));
  }
  bool request(const uint8_t *addr, uint32_t value, uint32_t now) {
    if (keyboard_ || value > 999999 || !can_request(addr)) return false;
    memcpy(peer, addr, 6);
    code = value;
    deadline = now + LIMIT_MS;
    state = COMPARE;
    return true;
  }
  bool request_entry(const uint8_t *addr, uint32_t now) {
    if (!keyboard_ || !can_request(addr)) return false;
    memcpy(peer, addr, 6);
    deadline = now + LIMIT_MS;
    state = ENTER_PASSKEY;
    return true;
  }
  bool expired(uint32_t now) const {
    return (state == COMPARE || state == ENTER_PASSKEY) && static_cast<int32_t>(now - deadline) >= 0;
  }
  bool parse_entry(const std::string &value, uint32_t now, uint32_t &out) const {
    if (state != ENTER_PASSKEY || expired(now) || value.size() != 6) return false;
    uint32_t parsed = 0;
    for (char c : value) {
      if (c < '0' || c > '9') return false;
      parsed = parsed * 10 + static_cast<uint32_t>(c - '0');
    }
    out = parsed;  // never store this input in the pairing state
    return true;
  }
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
    return (state == AUTHENTICATED || state == COMPARE || state == CONFIRMED || state == PAIRED ||
            state == ENTER_PASSKEY || state == PASSKEY_SENT || state == FAILED) &&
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
    else if (state == CONFIRMED || state == PASSKEY_SENT) state = PAIRED;
    // Success while comparing does not authorize or cancel the comparison.
    // Repeated successful callbacks also leave PAIRED stable.
    return true;
  }
  bool allows_rfcomm(const uint8_t *addr) const {
    // The optional keyboard test specifically requires fresh manual entry
    // followed by a successful Bluetooth authentication on the same link.
    if (keyboard_) return state == PAIRED && same_peer(addr);
    // The listener itself requires encrypted/authenticated RFCOMM.
    // A prior bond can open it with no fresh GAP callback. Never accept
    // while a comparison is pending or for a different selected peer.
    return state == READY || ((state == AUTHENTICATED || state == PAIRED) && same_peer(addr));
  }
  State state{INACTIVE};
  uint8_t peer[6]{};
  uint32_t code{0}, deadline{0};
 private:
  bool keyboard_{false};
};
}  // namespace esphome::portall_bt
