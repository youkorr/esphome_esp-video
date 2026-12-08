// SPDX-License-Identifier: MIT
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include "../portall_bt/carplay_uuid_wire.h"

namespace esphome::portall_carplay {
// The publicly observed iAP2 detect packet; no authentication messages.
// SDP uses canonical byte order; EIR is normalized at the USB HCI boundary.
using portall_bt::carplay_wire::PHONE_UUID;
using portall_bt::carplay_wire::ACCESSORY_UUID;
using portall_bt::carplay_wire::CARPLAY_UUID;
constexpr uint8_t DETECT[] = {0xff,0x55,0x02,0x00,0xee,0x10};

// ESP-IDF esp_sdp_record_integrity_check requires the NUL-inclusive length.
template<size_t N> constexpr size_t sdp_name_length(const char (&)[N]) { return N; }

inline int hex_digit(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}
inline bool parse_peer(const std::string &text, uint8_t (&out)[6]) {
  if (text.size() != 17) return false;
  bool any = false, all_ff = true;
  for (size_t i = 0; i < 6; ++i) {
    const auto at = i * 3;
    int a = hex_digit(text[at]), b = hex_digit(text[at+1]);
    if (a < 0 || b < 0 || (i != 5 && text[at+2] != ':')) return false;
    out[i] = static_cast<uint8_t>((a << 4) | b);
    any |= out[i] != 0;
    all_ff &= out[i] == 255;
  }
  return any && !all_ff;
}

class DetectReply {
 public:
  enum Result { WAIT, MATCH, BAD };
  Result feed(const uint8_t *data, size_t size) {
    if (result_ != WAIT) return result_;
    for (size_t i = 0; i < size; ++i) {
      if (data[i] != DETECT[used_]) return result_ = BAD;
      if (++used_ == sizeof(DETECT)) return result_ = MATCH;
    }
    return WAIT;
  }
 private:
  size_t used_{0};
  Result result_{WAIT};
};
}  // namespace esphome::portall_carplay
