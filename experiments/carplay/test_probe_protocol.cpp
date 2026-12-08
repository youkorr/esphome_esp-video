// SPDX-License-Identifier: MIT
#include "../../components/portall_carplay/probe_protocol.h"
#include <cassert>
#include "../../components/portall_bt/accessory_pairing.h"
using namespace esphome::portall_carplay;
int main() {
  using P = esphome::portall_bt::AccessoryPairing;
  P pairing;
  uint8_t phone[6]={1,2,3,4,5,6}, other[6]={6,5,4,3,2,1};
  assert(!pairing.request(phone, 42, 0));
  pairing.begin();
  assert(pairing.request(phone, 42, 100));
  assert(pairing.digits()=="000042" && pairing.same_peer(phone));
  assert(!pairing.request(other, 123, 101));
  assert(!pairing.accepts("42", 101) && !pairing.accepts("000043", 101));
  assert(pairing.accepts("000042", 101));
  assert(!pairing.accepts("000042", 25100));
  pairing.state=P::CONFIRMED;
  assert(!pairing.accepts("000042", 101));
  pairing.end();
  assert(pairing.digits().empty() && !pairing.same_peer(phone));
  static_assert(sdp_name_length("Wireless iAP") == 13);
  static_assert(sdp_name_length("CarPlay") == 8);
  assert(sizeof(ACCESSORY_UUID)==16 && ACCESSORY_UUID[0]==0xff && PHONE_UUID[0]==0xfe);
  assert(sizeof(CARPLAY_UUID)==16 && CARPLAY_UUID[0]==0xd3 && CARPLAY_UUID[15]==0xec);
  uint8_t peer[6]{};
  assert(parse_peer("01:23:45:67:89:aB",peer) && peer[5]==0xab);
  for (auto bad : {"", "00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF", "01:23:45:67:89:ZB", "01-23-45-67-89-AB"})
    assert(!parse_peer(bad,peer));
  for (size_t split=0; split<sizeof(DETECT); ++split) {
    DetectReply r;
    assert(r.feed(DETECT,split)==DetectReply::WAIT);
    assert(r.feed(DETECT+split,sizeof(DETECT)-split)==DetectReply::MATCH);
  }
  DetectReply wrong;
  uint8_t bad[]={0xff,0x55,0x03};
  assert(wrong.feed(bad,sizeof(bad))==DetectReply::BAD);
  assert(wrong.feed(DETECT,sizeof(DETECT))==DetectReply::BAD);
}
