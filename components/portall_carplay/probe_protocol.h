// SPDX-License-Identifier: MIT
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>

namespace esphome::portall_carplay {
// The publicly observed iAP2 detect packet; no authentication messages.
// Bluetooth UUID 00000000-deca-fade-deca-deafdecacafe (phone-side service),
// in the little-endian 128-bit representation of the Bluedroid API.
constexpr uint8_t PHONE_UUID[] = {0xfe,0xca,0xca,0xde,0xaf,0xde,0xca,0xde,
                                  0xde,0xfa,0xca,0xde,0,0,0,0};
// Accessory-side Wireless iAP and CarPlay service identifiers, represented
// little-endian for esp_bt_uuid_t (observed public interoperability values).
constexpr uint8_t ACCESSORY_UUID[] = {0xff,0xca,0xca,0xde,0xaf,0xde,0xca,0xde,
                                       0xde,0xfa,0xca,0xde,0,0,0,0};
constexpr uint8_t CARPLAY_UUID[] = {0xd3,0x1f,0xbf,0x50,0x5d,0x57,0x27,0x97,
                                    0xa2,0x40,0x41,0xcd,0x48,0x43,0x88,0xec};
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
