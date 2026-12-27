// SPDX-License-Identifier: MIT
#include "../../components/portall_carplay/probe_protocol.h"
#include "../../components/portall_carplay/link_probe.h"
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
  pairing.begin();
  assert(pairing.auth(phone,true) && pairing.state==P::AUTHENTICATED);
  assert(pairing.digits().empty() && !pairing.accepts("000042",101));
  assert(pairing.allows_rfcomm(phone) && !pairing.allows_rfcomm(other));
  assert(!pairing.request(other,42,100) && pairing.request(phone,42,100));
  assert(!pairing.allows_rfcomm(phone));
  assert(pairing.auth(phone,true) && pairing.state==P::COMPARE);
  assert(!pairing.auth(other,true) && pairing.state==P::COMPARE);
  pairing.state=P::CONFIRMED;
  assert(pairing.auth(phone,true) && pairing.state==P::PAIRED);
  assert(pairing.auth(phone,true) && pairing.state==P::PAIRED);
  assert(pairing.allows_rfcomm(phone));
  assert(!pairing.request(phone,42,100));
  pairing.end();
  pairing.begin();
  assert(pairing.allows_rfcomm(phone)); // previously bonded, encrypted/authenticated listener
  assert(pairing.request(phone,123456,100));
  assert(pairing.auth(phone,false) && pairing.state==P::FAILED);
  assert(!pairing.allows_rfcomm(phone));
  static_assert(sdp_name_length("Wireless iAP") == 13);
  static_assert(sdp_name_length("CarPlay") == 8);
  assert(sizeof(ACCESSORY_UUID)==16 && ACCESSORY_UUID[15]==0xff && PHONE_UUID[15]==0xfe);
  assert(sizeof(CARPLAY_UUID)==16 && CARPLAY_UUID[0]==0xec && CARPLAY_UUID[15]==0xd3);
  using namespace esphome::portall_bt::carplay_wire;
  uint8_t eir[244]={0x52,0x0c,241,0,49,7};
  memcpy(eir+6,ACCESSORY_UUID,16);memcpy(eir+22,CARPLAY_UUID,16);
  memset(eir+38,0x56,16);
  assert(normalize_eir(eir,sizeof(eir))==2);
  assert(reverse_match(eir+6,ACCESSORY_UUID)&&reverse_match(eir+22,CARPLAY_UUID));
  assert(eir[38]==0x56 && normalize_eir(eir,sizeof(eir))==0);
  uint8_t malformed[244]={0x52,0x0c,241,0,17,7};
  memcpy(malformed+6,ACCESSORY_UUID,16);malformed[22]=255;
  assert(normalize_eir(malformed,sizeof(malformed))==0 && !memcmp(malformed+6,ACCESSORY_UUID,16));
  SdpTrace trace;
  uint8_t req[]={1,0x20,12,0,8,0,1,0,2,7,4,0,1,0,0x40,0};
  uint8_t rsp[]={1,0x20,16,0,12,0,1,0,3,7,8,0,0x41,0,0x40,0,0,0,0,0};
  assert(trace.observe(true,req,sizeof(req)).kind==1);
  assert(trace.observe(false,rsp,sizeof(rsp)).kind==2);
  uint8_t query[30]={1,0x20,26,0,22,0,0x41,0,6,0,1,0,17,0x1c};
  memcpy(query+14,CARPLAY_UUID,16);
  auto q=trace.observe(true,query,sizeof(query));
  assert(q.kind==3 && q.pdu==6 && q.uuid_mask==2);
  trace.disconnect(1);
  assert(trace.observe(true,query,sizeof(query)).kind==0);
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
  auto syn = link_syn(99);
  assert(syn.size == 23 && syn.data[4] == LINK_SYN && checksum(syn.data,9)==0);
  assert(checksum(syn.data+9,syn.size-9)==0);
  auto synack = link_frame(LINK_SYN|LINK_ACK,255,99,0,syn.data+9,syn.size-10);
  LinkReader r;
  for (auto v: DETECT) assert(r.feed(v)==LinkReader::WAIT);
  for (size_t i=0;i<synack.size;++i)
    assert(r.feed(synack.data[i]) == (i+1==synack.size ? LinkReader::PACKET : LinkReader::WAIT));
  auto parse = [](const SmallFrame &frame) {
    LinkReader in;
    assert(frame.size > 0);
    for (size_t i = 0; i < frame.size; ++i)
      assert(in.feed(frame.data[i]) == (i+1 == frame.size ? LinkReader::PACKET : LinkReader::WAIT));
    return in;
  };
  using W = WirelessProbe;
  assert(syn.data[9] == 1 && syn.data[21] == 2);
  assert(link_syn(99,1).data[21] == 1 && !link_syn(99,0).size);
  uint8_t control[]={0x40,0x40,0,6,0xaa,0};
  auto request=link_frame(LINK_ACK,0,99,CONTROL_SESSION,control,sizeof(control));
  W combined(99,2);
  assert(combined.consume(r) == W::ACK_PEER && combined.ready() && combined.version()==2);
  assert(combined.consume(r) == W::ACK_PEER);
  assert(combined.consume(parse(request)) == W::MESSAGE && combined.message()==0xaa00);
  assert(!strcmp(control_status(combined.message()),"portall-iap2:auth_required"));
  assert(!strcmp(control_status(0x1d00),"portall-iap2:identification_requested"));
  assert(!strcmp(control_status(0x5702),"portall-iap2:wifi_requested"));
  assert(!strcmp(control_status(0xaa05),"portall-iap2:control_seen")); // no false success
  assert(combined.consume(parse(request)) == W::INVALID);
  const auto peer_syn = parse(link_frame(LINK_SYN,255,0,0,syn.data+9,13));
  const auto ack = parse(link_frame(LINK_ACK,255,99,0));
  W separate(99,2);
  assert(separate.consume(peer_syn) == W::ACK_PEER && !separate.ready());
  assert(separate.consume(ack) == W::IGNORE && separate.ready());
  assert(separate.consume(parse(request)) == W::MESSAGE);
  W piggyback(99,2);
  assert(piggyback.consume(peer_syn) == W::ACK_PEER && !piggyback.ready());
  assert(piggyback.consume(parse(request)) == W::MESSAGE && piggyback.ready());
  W bare(99,2);
  assert(bare.consume(parse(link_frame(LINK_SYN|LINK_ACK,255,99,0,syn.data+9,10))) == W::ACK_PEER);
  assert(bare.version()==0 && bare.consume(parse(request))==W::MESSAGE);
  W old(99,1);
  assert(old.consume(r)==W::INVALID);
  auto legacy = link_syn(12,1);
  assert(old.consume(parse(link_frame(LINK_SYN|LINK_ACK,255,99,0,legacy.data+9,13))) == W::ACK_PEER);
  assert(old.version()==1 && old.consume(parse(request))==W::MESSAGE);

  // The message header itself can straddle frames, even at the 255 -> 0 wrap.
  uint8_t other_control[] = {0x40,0x40,0,10,0x1d,0,0,4,0,0};
  for (size_t split=1; split<sizeof(other_control); ++split) {
    W fragments(99,2);
    assert(fragments.consume(r)==W::ACK_PEER);
    auto first = parse(link_frame(LINK_ACK,0,99,CONTROL_SESSION,other_control,split));
    assert(fragments.consume(first)==W::ACK_PEER && !fragments.message());
    assert(fragments.consume(first)==W::ACK_PEER && !fragments.message());
    auto last = parse(link_frame(LINK_ACK,1,99,CONTROL_SESSION,other_control+split,sizeof(other_control)-split));
    assert(fragments.consume(last)==W::MESSAGE && fragments.message()==0x1d00);
  }
  W wrong_ack(98,2), early(99,2);
  assert(wrong_ack.consume(r)==W::INVALID && early.consume(ack)==W::INVALID);
  assert(early.consume(peer_syn)==W::ACK_PEER);
  assert(early.consume(parse(link_frame(LINK_ACK,255,98,0)))==W::INVALID && !early.ready());
  for (const auto &invalid : {link_frame(LINK_ACK,1,99,CONTROL_SESSION,control,6),
                              link_frame(LINK_ACK,0,99,11,control,6),
                              link_frame(LINK_ACK,0,98,CONTROL_SESSION,control,6),
                              link_frame(LINK_RST,0,99,0)}) {
    W probe(99,2);
    assert(probe.consume(r)==W::ACK_PEER && probe.consume(parse(invalid))==W::INVALID);
  }
  for (uint16_t size : {0, 5, 4097, 65535}) {
    W probe(99,2);
    uint8_t bytes[]={0x40,0x40,uint8_t(size>>8),uint8_t(size),0xaa,0};
    assert(probe.consume(r)==W::ACK_PEER);
    assert(probe.consume(parse(link_frame(LINK_ACK,0,99,CONTROL_SESSION,bytes,6)))==W::INVALID);
    assert(!probe.message());
  }
  LinkReader oversized;
  for (uint8_t v : {0xff,0x5a,0x02}) assert(oversized.feed(v)==LinkReader::WAIT);
  assert(oversized.feed(0x01)==LinkReader::BAD);
  LinkReader corrupt;
  request.data[request.size-1]^=1;
  for (size_t i=0;i+1<request.size;++i) assert(corrupt.feed(request.data[i])==LinkReader::WAIT);
  assert(corrupt.feed(request.data[request.size-1])==LinkReader::BAD);
}
