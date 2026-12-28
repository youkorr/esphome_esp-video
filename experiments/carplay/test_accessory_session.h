// SPDX-License-Identifier: MIT
#pragma once
#include "../../components/portall_carplay/accessory_session.h"
#include <cassert>
#include <vector>

// Host only. Check transport using byte counters, no Apple material or signing.
namespace session_test {
using namespace esphome::portall_carplay;
struct TestProvider final : AccessoryProvider {
  bool request_certificate() override { ++reads; return true; }
  bool request_response(const uint8_t *p) override {
    for (size_t i = 0; i < 32; ++i) assert(p[i] == i);
    ++requests;
    return true;
  }
  Result poll(uint8_t *p, size_t capacity, size_t &n) override {
    if (busy) { busy = false; return PENDING; }
    n = requests ? response_size : certificate_size;
    if (n <= capacity) for (size_t i = 0; i < n; ++i) p[i] = static_cast<uint8_t>(i);
    return READY;
  }
  void end_session() override { ++ends; }
  bool busy{true};
  size_t reads{}, requests{}, ends{}, certificate_size{1536}, response_size{64};
};

struct Trial {
  using W = WirelessProbe;
  using A = AccessorySession;
  TestProvider device;
  A session{device};
  W link{253, 2};
  uint32_t now{0xffffff00U};
  static LinkReader parse(const SmallFrame &frame) {
    LinkReader in;
    assert(frame.size && frame.size <= TX_LIMIT);
    for (size_t i = 0; i < frame.size; ++i)
      assert(in.feed(frame.data[i]) == (i+1 == frame.size ? LinkReader::PACKET : LinkReader::WAIT));
    return in;
  }
  void receive(const SmallFrame &frame) {
    const auto packet = parse(frame);
    const auto peer = link.peer_seq();
    const auto result = link.consume(packet);
    assert(result != W::INVALID);
    session.receive(link, packet, result, link.peer_seq() != peer);
  }
  void data(const uint8_t *p, size_t n) {
    receive(link_frame(LINK_ACK, link.peer_seq()+1, link.local_seq(), CONTROL_SESSION, p, n));
  }
  void ack() { receive(link_frame(LINK_ACK, link.peer_seq(), link.local_seq(), 0)); }
  explicit Trial(uint16_t limit = 512) {
    auto params = link_syn(0);
    params.data[11] = static_cast<uint8_t>(limit >> 8);
    params.data[12] = static_cast<uint8_t>(limit);
    const uint8_t request[] = {0x40,0x40,0,6,0x1d,0};
    const uint8_t joined[] = {0x40,0x40,0,6,0x1d,2, 0x40,0x40,0,6,0xaa,0};
    assert(link.consume(parse(link_frame(LINK_SYN|LINK_ACK,253,253,0,params.data+9,13))) == W::ACK_PEER);
    assert(link.consume(parse(link_frame(LINK_ACK,254,253,CONTROL_SESSION,request,6))) == W::MESSAGE);
    assert(link.queue_description() && link.submit_description());
    data(joined,sizeof(joined));
    assert(session.step() == A::READING && device.reads == 1);
    assert(!session.next(link,now));  // non-blocking provider
  }
  void transfer(uint16_t id, size_t n, bool piggyback = false) {
    std::vector<uint8_t> bytes;
    while (bytes.size() < n + 10) {
      auto seq = link.local_seq();
      const auto *frame = session.next(link, now);
      assert(frame && frame->size <= link.peer_limit());
      const auto got = parse(*frame);
      assert(got.seq() == uint8_t(seq+1) && got.ack() == link.peer_seq());
      assert(got.session() == CONTROL_SESSION && got.payload_size() > 0);
      bytes.insert(bytes.end(), got.payload(), got.payload()+got.payload_size());
      assert(!session.next(link,now+999));
      if (bytes.size() < n+10 || !piggyback) { ack(); ack(); }
      now += 10;
    }
    assert(bytes.size() == n+10 && be16(bytes.data()) == 0x4040 && be16(bytes.data()+2) == n+10);
    assert(be16(bytes.data()+4) == id && be16(bytes.data()+6) == n+4 && !be16(bytes.data()+8));
    for (size_t i = 0; i < n; ++i) assert(bytes[i+10] == uint8_t(i));
  }
  void challenge(bool malformed = false) {
    uint8_t message[42] = {0x40,0x40,0,42,0xaa,2,0,36,0,0};
    for (size_t i=0; i<32; ++i) message[10+i] = i;
    if (malformed) message[9] = 1;
    data(message,7);
    assert(!device.requests);
    data(message+7,sizeof(message)-7);
  }
};

inline void check() {
  using A = AccessorySession;
  const uint8_t ok[] = {0x40,0x40,0,6,0xaa,5};
  const uint8_t reject[] = {0x40,0x40,0,6,0xaa,4};
  for (auto limit : {180,192,512}) {
    Trial t(limit);
    t.transfer(0xaa01,1536,true);
    t.challenge();
    assert(t.device.requests == 1 && t.session.step() == A::SIGNING);
    t.transfer(0xaa03,64,limit==180);
    assert(t.session.step() != A::ACCEPTED);
    t.data(ok,6);
    assert(t.session.step()==A::ACCEPTED);
    t.session.reset(t.link);
    assert(t.device.ends==1 && t.session.step()==A::OFF && !t.link.challenge());
  }
  {
    Trial t;
    t.data(ok,6);
    assert(t.session.step()==A::INVALID && !t.device.requests);
  }
  {
    Trial t;
    t.transfer(0xaa01,1536);
    t.challenge(true);
    assert(t.session.step()==A::INVALID && !t.device.requests);
  }
  {
    Trial t;
    t.transfer(0xaa01,1536);
    t.data(reject,6);
    assert(t.session.step()==A::REJECTED && !t.device.requests);
  }
  {
    Trial t;
    t.device.certificate_size = 4096;
    assert(!t.session.next(t.link,t.now) && t.session.step()==A::UNAVAILABLE);
  }
  {
    Trial t;
    t.transfer(0xaa01,1536);
    t.challenge();
    t.device.response_size = 63;
    assert(!t.session.next(t.link,t.now) && t.session.step()==A::UNAVAILABLE);
  }
  {
    Trial t;
    auto first = *t.session.next(t.link,t.now);
    // Stale ACK and dropped replies: retries must not advance or poll again.
    t.receive(link_frame(LINK_ACK,t.link.peer_seq(),t.link.local_seq()-1,0));
    for (int i=0;i<3;++i) {
      auto *retry=t.session.next(t.link,t.now+=1000);
      assert(retry && retry->size==first.size && !memcmp(retry->data,first.data,first.size));
    }
    assert(!t.session.next(t.link,t.now+1000) && t.session.step()==A::TIMED_OUT);
  }
  {
    Trial t;
    t.session.reset(t.link);
    assert(!t.session.next(t.link,t.now) && t.device.ends==1);
  }
}
}  // namespace session_test
