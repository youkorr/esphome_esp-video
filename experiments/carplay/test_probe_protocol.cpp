// SPDX-License-Identifier: MIT
#include "../../components/portall_carplay/probe_protocol.h"
#include "../../components/portall_carplay/link_probe.h"
#include "../../components/portall_carplay/identification.h"
#include <cassert>
#include "test_accessory_session.h"
#include "../../components/portall_bt/accessory_pairing.h"
using namespace esphome::portall_carplay;
int main() {
  session_test::check();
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
  // The keyboard trial is independent of Numeric Comparison and of
  // previously authenticated links. A passkey reply is not proof of success.
  uint32_t entry=123;
  pairing.begin();
  assert(!pairing.request_entry(phone,0) && !pairing.parse_entry("000000",0,entry));
  pairing.begin(true);
  assert(pairing.keyboard() && !pairing.allows_rfcomm(phone));
  assert(!pairing.request(phone,42,100) && !pairing.parse_entry("000042",100,entry));
  assert(pairing.auth(phone,true) && !pairing.allows_rfcomm(phone));
  assert(!pairing.request_entry(other,100));
  assert(pairing.request_entry(phone,100) && pairing.state==P::ENTER_PASSKEY);
  assert(!pairing.request_entry(phone,200) && !pairing.request_entry(other,200));
  assert(!pairing.accepts("000000",200) && pairing.digits().empty());
  for (auto bad : {"", "42", "12345", "1234567", "12345 ", "-12345", "00a042", "12.345"})
    assert(!pairing.parse_entry(bad,200,entry) && entry==123);
  assert(pairing.parse_entry("000000",200,entry) && entry==0);
  assert(pairing.parse_entry("999999",200,entry) && entry==999999);
  assert(pairing.parse_entry("000042",25099,entry) && entry==42);
  assert(pairing.expired(25100) && !pairing.parse_entry("000042",25100,entry));
  pairing.end();
  assert(!pairing.keyboard() && !pairing.parse_entry("000042",25101,entry));
  pairing.begin(true);
  assert(pairing.request_entry(phone,UINT32_MAX-1000));
  assert(!pairing.expired(23998) && pairing.expired(23999));
  pairing.begin(true);
  assert(pairing.request_entry(phone,100));
  assert(pairing.auth(phone,true) && pairing.state==P::ENTER_PASSKEY);
  assert(!pairing.allows_rfcomm(phone) && pairing.parse_entry("001234",200,entry));
  pairing.state=P::PASSKEY_SENT;
  assert(!pairing.parse_entry("001234",201,entry) && !pairing.allows_rfcomm(phone));
  assert(!pairing.auth(other,true) && pairing.state==P::PASSKEY_SENT);
  assert(pairing.auth(phone,true) && pairing.state==P::PAIRED);
  assert(pairing.allows_rfcomm(phone) && !pairing.allows_rfcomm(other));
  for (auto terminal : {P::METHOD_MISMATCH,P::ENTRY_EXPIRED,P::NO_ENTRY}) {
    pairing.state=terminal;
    assert(!pairing.auth(phone,true) && !pairing.allows_rfcomm(phone));
    assert(!pairing.request_entry(phone,300));
  }
  pairing.begin(true);
  assert(pairing.request_entry(phone,1) && pairing.auth(phone,false) && pairing.state==P::FAILED);
  assert(!pairing.parse_entry("000042",2,entry) && !pairing.allows_rfcomm(phone));
  pairing.begin();
  assert(!pairing.keyboard() && pairing.request(phone,42,1) && pairing.accepts("000042",2));
  static_assert(sdp_name_length("Wireless iAP") == 13);
  static_assert(sdp_name_length("CarPlay") == 8);
  assert(sizeof(ACCESSORY_UUID)==16 && ACCESSORY_UUID[15]==0xff && PHONE_UUID[15]==0xfe);
  assert(sizeof(CARPLAY_UUID)==16 && CARPLAY_UUID[0]==0xec && CARPLAY_UUID[15]==0xd3);
  using namespace esphome::portall_bt::carplay_wire;
  using esphome::portall_carplay::be16;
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
  // Guition lab v2: one Bluetooth-only description, then observe the phone.
  const uint8_t identify[] = {0x40,0x40,0,6,0x1d,0};
  const uint8_t accepted[] = {0x40,0x40,0,6,0x1d,2};
  const uint8_t rejected[] = {0x40,0x40,0,16,0x1d,3, 0,6,0,6,0x10,0x20, 0,4,0,17};
  const uint8_t addr[] = {1,2,3,4,5,6};
  auto begin = [&](uint16_t limit, uint8_t version = 2) {
    W p(255, version);
    auto params = link_syn(255, version);
    params.data[11] = static_cast<uint8_t>(limit >> 8);
    params.data[12] = static_cast<uint8_t>(limit);
    assert(p.consume(parse(link_frame(LINK_SYN|LINK_ACK,254,255,0,params.data+9,13))) == W::ACK_PEER);
    assert(p.consume(parse(link_frame(LINK_ACK,255,255,CONTROL_SESSION,identify,6))) == W::MESSAGE);
    return p;
  };
  auto id = begin(512);
  assert(id.wants_description() && !id.accepted() && !id.description_sent());
  assert(!id.submit_description());
  const uint8_t none[6]{}, broadcast[6]{255,255,255,255,255,255};
  BluetoothDescription description;
  assert(!description.build(id,nullptr).size && !description.build(id,none).size);
  assert(!description.build(id,broadcast).size && !description.build(begin(512,1),addr).size);
  assert(!description.build(combined,addr).size && !combined.queue_description());
  auto answer = description.build(id,addr);
  assert(answer.size > 32 && answer.size <= TX_LIMIT);
  assert(!description.build(begin(answer.size-1),addr).size);
  assert(description.build(begin(answer.size),addr).size == answer.size);
  const auto decoded = parse(answer);
  assert(decoded.seq()==0 && decoded.ack()==255 && decoded.session()==CONTROL_SESSION);
  assert(decoded.flags()==LINK_ACK && decoded.payload_size()==answer.size-10);
  auto body = decoded.payload();
  assert(be16(body)==0x4040 && be16(body+4)==0x1d01 && be16(body+2)==decoded.payload_size());
  size_t offset = 6;
  for (uint16_t field : {0,1,2,3,4,5,6,7,8,9,12,13,17}) {
    assert(offset+4 <= decoded.payload_size());
    size_t n = be16(body+offset);
    assert(n>=4 && offset+n <= decoded.payload_size() && be16(body+offset+2)==field);
    if (field==6 || field==7) assert(n==4);
    if (field==17) {
      size_t sub = offset+4;
      for (uint16_t part=0;part<4;++part) {
        assert(sub+4 <= offset+n && be16(body+sub+2)==part);
        size_t length = be16(body+sub);
        assert(length>=4 && sub+length<=offset+n);
        if (part==2) assert(length==4);
        if (part==3) assert(length==10 && !memcmp(body+sub+4,addr,6));
        sub += length;
      }
      assert(sub==offset+n);
    } else if (field<=5 || field==12 || field==13) {
      assert(n>4 && body[offset+n-1]==0);
    }
    offset += n;
  }
  assert(offset==decoded.payload_size());
  auto repeat = parse(link_frame(LINK_ACK,255,255,CONTROL_SESSION,identify,6));
  auto ok = parse(link_frame(LINK_ACK,0,0,CONTROL_SESSION,accepted,6));
  assert(id.queue_description() && !id.queue_description());
  assert(!description.build(id,addr).size && id.consume(repeat)==W::IGNORE);
  assert(id.consume(ok)==W::INVALID && !id.accepted()); // no reply submitted yet
  assert(id.submit_description() && id.local_seq()==0 && !id.submit_description());
  assert(id.description_sent() && !id.accepted() && id.consume(repeat)==W::IGNORE);
  W confirmed=id;
  assert(confirmed.consume(parse(link_frame(LINK_ACK,255,0,0)))==W::IGNORE);
  assert(!confirmed.accepted()); // bare ACK is not IdentificationAccepted
  assert(confirmed.consume(ok)==W::ACK_PEER && confirmed.accepted());
  assert(confirmed.consume(ok)==W::ACK_PEER && confirmed.accepted());
  assert(confirmed.consume(parse(link_frame(LINK_ACK,1,0,CONTROL_SESSION,control,6)))==W::MESSAGE);
  assert(confirmed.message()==0xaa00 && confirmed.accepted() && !confirmed.wants_description());
  W simultaneous=id;
  uint8_t joined[12]{};
  memcpy(joined,accepted,6); memcpy(joined+6,control,6);
  assert(simultaneous.consume(parse(link_frame(LINK_ACK,0,0,CONTROL_SESSION,joined,12)))==W::MESSAGE);
  assert(simultaneous.accepted() && simultaneous.message()==0xaa00);
  W again=id;
  assert(again.consume(parse(link_frame(LINK_ACK,0,0,CONTROL_SESSION,identify,6)))==W::MESSAGE);
  assert(!again.wants_description() && !again.queue_description());
  for (size_t split=1; split<sizeof(rejected); ++split) {
    W refused=id;
    auto first = parse(link_frame(LINK_ACK,0,0,CONTROL_SESSION,rejected,split));
    assert(refused.consume(first)==W::ACK_PEER && refused.consume(first)==W::ACK_PEER);
    assert(refused.consume(parse(link_frame(LINK_ACK,1,0,CONTROL_SESSION,rejected+split,sizeof(rejected)-split)))==W::MESSAGE);
    const auto &fields=refused.rejection();
    assert(!refused.accepted() && refused.message()==0x1d03);
    assert(fields.count==2 && fields.ids[0]==6 && fields.ids[1]==17 && !fields.truncated);
    assert(!strcmp(control_status(refused.message()),"portall-iap2:identification_rejected"));
  }
  for (uint8_t size : {0,3,5}) {
    W invalid=id;
    uint8_t damaged[] = {0x40,0x40,0,10,0x1d,3,0,size,0,17};
    assert(invalid.consume(parse(link_frame(LINK_ACK,0,0,CONTROL_SESSION,damaged,10)))==W::INVALID);
  }
  W unsolicited(99,2);
  assert(unsolicited.consume(r)==W::ACK_PEER);
  assert(unsolicited.consume(parse(link_frame(LINK_ACK,0,99,CONTROL_SESSION,accepted,6)))==W::INVALID);
  assert(!unsolicited.accepted());
  assert(begin(512).wants_description());  // no state carried over to a fresh session

  LinkReader oversized;
  for (uint8_t v : {0xff,0x5a,0x02}) assert(oversized.feed(v)==LinkReader::WAIT);
  assert(oversized.feed(0x01)==LinkReader::BAD);
  LinkReader corrupt;
  request.data[request.size-1]^=1;
  for (size_t i=0;i+1<request.size;++i) assert(corrupt.feed(request.data[i])==LinkReader::WAIT);
  assert(corrupt.feed(request.data[request.size-1])==LinkReader::BAD);
}
