// SPDX-License-Identifier: MIT
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace esphome::portall_bt::carplay_wire {
// Canonical UUIDs in SDP/network byte order. ESP-IDF 6.1.1 add_raw_sdp and
// sdpu_build_uuid_seq copy these bytes without swapping. EIR AD types 06/07
// instead encode the 128-bit UUID least-significant octet first.
inline constexpr uint8_t PHONE_UUID[] = {0,0,0,0,0xde,0xca,0xfa,0xde,0xde,0xca,0xde,0xaf,0xde,0xca,0xca,0xfe};
inline constexpr uint8_t ACCESSORY_UUID[] = {0,0,0,0,0xde,0xca,0xfa,0xde,0xde,0xca,0xde,0xaf,0xde,0xca,0xca,0xff};
inline constexpr uint8_t CARPLAY_UUID[] = {0xec,0x88,0x43,0x48,0xcd,0x41,0x40,0xa2,0x97,0x27,0x57,0x5d,0x50,0xbf,0x1f,0xd3};
inline bool is_eir_command(const uint8_t *p, size_t n) {
  return n == 244 && p[0] == 0x52 && p[1] == 0x0c && p[2] == 241;
}
inline bool reverse_match(const uint8_t *p, const uint8_t *uuid) {
  for (size_t j=0;j<16;++j) if (p[j]!=uuid[15-j]) return false;
  return true;
}
inline unsigned normalize_eir(uint8_t *p, size_t n) {
  if (!is_eir_command(p,n)) return 0;
  // Validate complete AD framing before changing any bytes.
  for (size_t i=4; i<n && p[i]; i+=size_t(p[i])+1) {
    const size_t len=p[i];
    if (len>n-i-1) return 0;
    if ((p[i+1]==0x06 || p[i+1]==0x07) && (len-1)%16) return 0;
  }
  unsigned count=0;
  for (size_t i=4; i<n && p[i]; i+=size_t(p[i])+1) {
    const size_t len=p[i];
    if (p[i+1]!=0x06 && p[i+1]!=0x07) continue;
    for (size_t j=i+2;j<i+1+len;j+=16) {
      // Only our two accessory records. Already-correct wire values and
      // every other UUID/AD field are left untouched. Safe on replay.
      if (memcmp(p+j,ACCESSORY_UUID,16) && memcmp(p+j,CARPLAY_UUID,16)) continue;
      for (size_t k=0;k<8;++k) {
        const auto v=p[j+k];p[j+k]=p[j+15-k];p[j+15-k]=v;
      }
      ++count;
    }
  }
  return count;
}
inline uint16_t le16(const uint8_t *p) { return uint16_t(p[0]) | (uint16_t(p[1])<<8); }
inline uint16_t be16(const uint8_t *p) { return (uint16_t(p[0])<<8) | uint16_t(p[1]); }
// Metadata-only observer of complete, unfragmented ACL/L2CAP packets.
// Track SDP's dynamic CIDs by direction and ACL handle. No credential,
// address, or raw payload logging. Fragmented PDUs intentionally skipped.
class SdpTrace {
 public:
  struct Result { uint8_t kind=0, pdu=0, uuid_mask=0; uint16_t cid=0, value=0; };
  void clear() { for (auto &s:slots_) s=Slot{}; }
  void disconnect(uint16_t handle) { for(auto &s:slots_) if(s.used && s.handle==handle) s=Slot{}; }
  Result observe(bool tx,const uint8_t *p,size_t n) {
    if(n<8 || le16(p+2)!=n-4 || ((le16(p)>>12)&3)==1 || le16(p+4)!=n-8) return {};
    const uint16_t handle=le16(p)&0xfff,cid=le16(p+6);
    const uint8_t *d=p+8;const size_t len=n-8;
    if(cid==1) {
      for(size_t i=0;i+4<=len;) {
        const size_t l=le16(d+i+2);if(l>len-i-4) break;
        const uint8_t type=d[i],id=d[i+1];const uint8_t *q=d+i+4;
        if(type==2 && l==4 && le16(q)==1) {
          Slot *s=nullptr;for(auto &v:slots_) if(!v.used){s=&v;break;}
          if(s){*s=Slot{};s->used=true;s->handle=handle;s->request_tx=tx;s->id=id;
            if(tx)s->local=le16(q+2);else s->remote=le16(q+2);}
          return {1,0,0,le16(q+2),0};
        }
        if(type==3 && l==8) {
          for(auto &s:slots_) if(s.used && s.handle==handle && s.request_tx!=tx && s.id==id &&
             (tx?s.remote:s.local)==le16(q+2)) {
            const uint16_t result=le16(q+4);
            if(result==0){if(tx)s.local=le16(q);else s.remote=le16(q+0);}
            else if(result!=1)s=Slot{};
            return {2,0,0,le16(q),result};
          }
        }
        if((type==6 || type==7) && l==4)
          for(auto &s:slots_) if(s.used && s.handle==handle && s.local && s.remote &&
             ((tx && le16(q)==s.remote && le16(q+2)==s.local) ||
             (!tx && le16(q)==s.local && le16(q+2)==s.remote))) s=Slot{};
        i+=4+l;
      }
      return {};
    }
    bool sdp=false;for(auto &s:slots_) if(s.used && s.handle==handle && cid>=0x40 &&
       cid==(tx?s.remote:s.local)){sdp=true;break;}
    if(!sdp || len<5 || be16(d+3)!=len-5 || d[0]<1 || d[0]>7) return {};
    Result out{3,d[0],0,cid,0};
    for(size_t i=5;i+17<=len;++i) {
      if(d[i]!=0x1c)continue; // SDP 128-bit UUID data element
      const uint8_t *u=d+i+1;
      if(!memcmp(u,ACCESSORY_UUID,16))out.uuid_mask|=1;
      if(!memcmp(u,CARPLAY_UUID,16))out.uuid_mask|=2;
      if(!memcmp(u,PHONE_UUID,16))out.uuid_mask|=4;
      if(reverse_match(u,ACCESSORY_UUID)||reverse_match(u,CARPLAY_UUID)||reverse_match(u,PHONE_UUID))out.uuid_mask|=8;
    }
    if(len>=7 && (d[0]==1 || d[0]==3 || d[0]==5 || d[0]==7))out.value=be16(d+5);
    return out;
  }
 private:
  struct Slot { bool used=false,request_tx=false;uint8_t id=0;uint16_t handle=0,local=0,remote=0; };
  Slot slots_[4]{};
};
}  // namespace esphome::portall_bt::carplay_wire
