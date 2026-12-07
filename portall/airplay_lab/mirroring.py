"""Parse documented 128-byte AirPlay mirroring framing for plaintext fixtures.

No network media listener or decryption. Preserve timestamps; no clock recovery.
"""
import struct
from dataclasses import dataclass

HEADER=128
MAX_PAYLOAD=2*1024*1024
START_CODE=b"\x00\x00\x00\x01"


class MirrorError(ValueError):
    pass


@dataclass(frozen=True)
class Packet:
    kind:int
    timestamp:int
    payload:bytes


def packets(stream):
    while True:
        header=stream.read(HEADER)
        if not header:
            return
        if len(header)!=HEADER:
            raise MirrorError("short header")
        size,kind,flags,stamp=struct.unpack_from("<IHHQ",header)
        if size>MAX_PAYLOAD or kind not in (0,1,2):
            raise MirrorError("unsupported packet")
        if (kind==2 and size!=0) or (kind!=2 and size==0):
            raise MirrorError("invalid packet size")
        if flags!=(30 if kind==2 else 6):
            raise MirrorError("unsupported flags")
        body=stream.read(size)
        if len(body)!=size:
            raise MirrorError("short payload")
        yield Packet(kind,stamp,body)


def config(payload):
    """AVCDecoderConfigurationRecord base fields. Reject unknown extensions."""
    if len(payload)<7 or payload[0]!=1 or payload[4]&252!=252 or payload[5]&224!=224:
        raise MirrorError("invalid avcC")
    length=(payload[4]&3)+1
    if length==3:
        raise MirrorError("reserved length size")
    pos=6
    units=[]
    def read_sets(count,kind):
        nonlocal pos
        if not count:
            raise MirrorError("missing parameter sets")
        for _ in range(count):
            if pos+2>len(payload):
                raise MirrorError("truncated parameter length")
            n=int.from_bytes(payload[pos:pos+2],"big")
            pos+=2
            if not n or pos+n>len(payload) or payload[pos]&31!=kind or payload[pos]&128:
                raise MirrorError("invalid parameter set")
            units.append(START_CODE+payload[pos:pos+n])
            pos+=n
    read_sets(payload[5]&31,7)
    if pos>=len(payload):
        raise MirrorError("missing PPS")
    count=payload[pos]
    pos+=1
    read_sets(count,8)
    if pos!=len(payload):
        raise MirrorError("unsupported avcC extensions")
    return length,b"".join(units)


def annex_b(payload,length):
    pos=0
    units=[]
    idr=False
    while pos<len(payload):
        if len(units)>=1024 or pos+length>len(payload):
            raise MirrorError("NAL count/length")
        n=int.from_bytes(payload[pos:pos+length],"big")
        pos+=length
        if not n or pos+n>len(payload):
            raise MirrorError("invalid NAL size")
        unit=payload[pos:pos+n]
        kind=unit[0]&31
        if unit[0]&128 or not 1<=kind<=23:
            raise MirrorError("invalid NAL type")
        idr|=kind==5
        units.append(START_CODE+unit)
        pos+=n
    if not units:
        raise MirrorError("empty access unit")
    return b"".join(units),idr


class Stream:
    def __init__(self):
        self.length=None
        self.parameter_sets=b""
        self.wait_idr=True
        self.dropped=0
        self.generation=0

    def feed(self,packet):
        if packet.kind==2:
            return None
        if packet.kind==1:
            self.length,self.parameter_sets=config(packet.payload)
            self.wait_idr=True
            self.generation+=1
            return None
        if packet.kind!=0:
            raise MirrorError("unexpected packet type")
        if self.length is None:
            self.dropped+=1
            return None
        data,idr=annex_b(packet.payload,self.length)
        if self.wait_idr and not idr:
            self.dropped+=1
            return None
        if idr:
            data=self.parameter_sets+data
            self.wait_idr=False
        return packet.timestamp,data


def unpack_fixture(source,dest,limit=120):
    """Trusted finite input only. Write Annex B after valid configuration and IDR."""
    stream=Stream()
    frames=0
    for index,packet in enumerate(packets(source)):
        if index>=4096:
            raise MirrorError("fixture packet limit")
        result=stream.feed(packet)
        if result is not None:
            _,data=result
            dest.write(data)
            frames+=1
            if frames>=limit:
                break
    return frames
