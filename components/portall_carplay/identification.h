// SPDX-License-Identifier: MIT
#pragma once
#include "link_probe.h"

namespace esphome::portall_carplay {
// The only outbound control message in this experiment is 0x1D01.
// Build it locally. No Home Assistant values, network settings or phone
// identifiers enter the description.
class BluetoothDescription {
 public:
  SmallFrame build(const WirelessProbe &probe, const uint8_t *local_address) {
    if (!probe.wants_description() || !local_address) return {};
    // The local dongle address is already known to the paired peer.
    // Reuse it for the lab serial instead of exposing a second device ID.
    constexpr char HEX[] = "0123456789ABCDEF";
    char serial[13]{};
    bool any = false, all_ff = true;
    for (size_t i = 0; i < 6; ++i) {
      const auto b = local_address[i];
      any |= b != 0;
      all_ff &= b == 0xff;
      serial[2 * i] = HEX[b >> 4];
      serial[2 * i + 1] = HEX[b & 15];
    }
    if (!any || all_ff) return {};

    used_ = 6;
    // Version 0.2 describes the lab firmware, independent of the HA add-on.
    if (!text(0, "Portall Lab") || !text(1, "JC8012P4A1") || !text(2, "Guition") ||
        !text(3, serial) || !text(4, "0.2") || !text(5, "ESP32-P4")) return {};
    // Identification itself is implicit. No optional profiles, power
    // transfer, Wi-Fi transport or authentication service advertised.
    const uint8_t zero[2]{};
    if (!field(6, nullptr, 0) || !field(7, nullptr, 0) || !field(8, zero, 1) ||
        !field(9, zero, 2) || !text(12, "fr") || !text(13, "fr")) return {};

    const size_t group = used_;
    if (!field(17, nullptr, 0) || !field(0, zero, 2) || !text(1, "Bluetooth") ||
        !field(2, nullptr, 0) || !field(3, local_address, 6)) return {};
    put_length(group, used_ - group);
    put_length(2, used_);
    // The peer limit includes the header and payload checksum.
    if (used_ + LINK_HEADER + 1 > probe.peer_limit()) return {};
    return link_frame(LINK_ACK, static_cast<uint8_t>(probe.local_seq() + 1),
                      probe.peer_seq(), CONTROL_SESSION, bytes_, used_);
  }
 private:
  void put_length(size_t offset, size_t length) {
    bytes_[offset] = static_cast<uint8_t>(length >> 8);
    bytes_[offset + 1] = static_cast<uint8_t>(length);
  }
  bool field(uint8_t id, const void *value, size_t size) {
    if ((size && !value) || sizeof(bytes_) - used_ < 4 || size > sizeof(bytes_) - used_ - 4) return false;
    put_length(used_, size + 4);
    bytes_[used_ + 2] = 0;
    bytes_[used_ + 3] = id;
    if (size) memcpy(bytes_ + used_ + 4, value, size);
    used_ += size + 4;
    return true;
  }
  template<size_t N> bool text(uint8_t id, const char (&s)[N]) {
    return field(id, s, N);  // include the terminating NUL
  }
  uint8_t bytes_[TX_LIMIT - LINK_HEADER - 1]{0x40, 0x40, 0, 0, 0x1d, 0x01};
  size_t used_{6};
};
}  // namespace esphome::portall_carplay
