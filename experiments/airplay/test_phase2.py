import sys
import pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]/'portall'))
import io
import pathlib
import socket
import struct
import subprocess
import tempfile
import threading
import unittest

from cryptography.hazmat.primitives.asymmetric import ed25519,x25519
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

from airplay_lab.pairing import (PairVerify,PairError,Records,SecureSocket,tlv_encode,tlv_decode,
                     raw_public,verify_key,nonce,control_keys,STATE,PUBLIC_KEY,ENCRYPTED,
                     IDENTIFIER,SIGNATURE,ERROR)
from airplay_lab.control import handle
from airplay_lab.mirroring import packets,Stream,Packet,MirrorError,unpack_fixture
from airplay_lab.media import LatestJPEG,decode_fixture


class PairTests(unittest.TestCase):
    def setUp(self):
        self.server=ed25519.Ed25519PrivateKey.generate()
        self.client=ed25519.Ed25519PrivateKey.generate()
        self.sid=b"Portall-Lab"
        self.cid=b"Authorized-Test"
        self.v=PairVerify(self.sid,self.server,{self.cid:self.client.public_key()})

    def m1(self):
        self.ephemeral=x25519.X25519PrivateKey.generate()
        self.cp=raw_public(self.ephemeral.public_key())
        return tlv_encode({STATE:b"\x01",PUBLIC_KEY:self.cp})

    def m3(self,body,peer=None):
        data=tlv_decode(body)
        self.sp=data[PUBLIC_KEY]
        self.secret=self.ephemeral.exchange(x25519.X25519PublicKey.from_public_bytes(self.sp))
        key=verify_key(self.secret)
        sub=tlv_decode(ChaCha20Poly1305(key).decrypt(nonce(b"PV-Msg02"),data[ENCRYPTED],None))
        self.assertEqual(sub[IDENTIFIER],self.sid)
        self.server.public_key().verify(sub[SIGNATURE],self.sp+self.sid+self.cp)
        sig=(peer or self.client).sign(self.cp+self.cid+self.sp)
        cipher=ChaCha20Poly1305(key).encrypt(nonce(b"PV-Msg03"),tlv_encode({IDENTIFIER:self.cid,SIGNATURE:sig}),None)
        return tlv_encode({STATE:b"\x03",ENCRYPTED:cipher})

    def test_tlv(self):
        data={PUBLIC_KEY:b"x"*384,STATE:b"\x01"}
        self.assertEqual(tlv_decode(tlv_encode(data)),data)
        for malformed in (b"\x01",b"\x01\x05x",b"\x01\x01a\x01\x01b",b"\xff\x00"):
            with self.assertRaises(PairError):
                tlv_decode(malformed)

    def test_verify_and_forgery(self):
        m3=self.m3(self.v.exchange(self.m1()))
        self.assertEqual(tlv_decode(self.v.exchange(m3)),{STATE:b"\x04"})
        self.assertEqual(self.v.keys,control_keys(self.secret))
        self.assertIn(ERROR,tlv_decode(self.v.exchange(m3)))
        self.assertIsNone(self.v.keys)
        v=PairVerify(self.sid,self.server,{self.cid:self.client.public_key()})
        bad=self.m3(v.exchange(self.m1()),ed25519.Ed25519PrivateKey.generate())
        self.assertIn(ERROR,tlv_decode(v.exchange(bad)))
        self.assertIsNone(v.keys)

    def test_record_replay_and_tamper(self):
        key=bytes(range(32))
        out,inc=Records(key),Records(key)
        frame=out.seal(b"test")
        self.assertEqual(inc.open(frame[:2],frame[2:]),b"test")
        with self.assertRaises(PairError):
            inc.open(frame[:2],frame[2:])
        inc=Records(key)
        with self.assertRaises(PairError):
            inc.open(frame[:2],frame[2:-1]+bytes([frame[-1]^1]))
        with self.assertRaises(PairError):
            inc.open(frame[:2],frame[2:])

    def test_socket_encrypted_transition(self):
        a,b=socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        a.settimeout(3)
        thread=threading.Thread(target=handle,args=(b,"Portall Lab","02:50:4F:52:54:01",self.v),daemon=True)
        thread.start()
        def request(sock,body):
            sock.sendall(b"POST /pair-verify RTSP/1.0\r\nContent-Type: application/pairing+tlv8\r\nContent-Length: "+str(len(body)).encode()+b"\r\n\r\n"+body)
        def response(sock):
            header=bytearray()
            while not header.endswith(b"\r\n\r\n"):
                byte=sock.recv(1)
                if not byte:
                    raise EOFError
                header.extend(byte)
            self.assertIn(b"200 OK",header)
            length=int(next(l.split(b":",1)[1] for l in header.split(b"\r\n") if l.lower().startswith(b"content-length:")))
            body=bytearray()
            while len(body)<length:
                chunk=sock.recv(length-len(body))
                if not chunk:
                    raise EOFError
                body.extend(chunk)
            return bytes(body)
        request(a,self.m1())
        request(a,self.m3(response(a)))
        self.assertEqual(tlv_decode(response(a)),{STATE:b"\x04"})
        write,read=control_keys(self.secret)
        secure=SecureSocket(a,read,write)
        secure.sendall(b"GET /info RTSP/1.0\r\nCSeq: 3\r\n\r\n")
        import plistlib
        self.assertEqual(plistlib.loads(response(secure))["features"],0)
        a.shutdown(socket.SHUT_WR)
        thread.join(3)
        self.assertFalse(thread.is_alive())


def wrap(kind,body,stamp=0):
    return struct.pack("<IHHQ",len(body),kind,30 if kind==2 else 6,stamp)+bytes(112)+body


def avcc(sps,pps):
    return bytes([1,sps[1],sps[2],sps[3],255,225])+len(sps).to_bytes(2,"big")+sps+b"\x01"+len(pps).to_bytes(2,"big")+pps


def unit(data):
    return len(data).to_bytes(4,"big")+data


class MirroringTests(unittest.TestCase):
    def test_bounds_and_config_change(self):
        cfg=avcc(b"\x67\x42\x00\x1e",b"\x68\x01")
        stream=Stream()
        self.assertIsNone(stream.feed(Packet(0,1,unit(b"\x65x"))))
        stream.feed(Packet(1,2,cfg))
        self.assertIsNone(stream.feed(Packet(0,3,unit(b"\x41x"))))
        stamp,out=stream.feed(Packet(0,4,unit(b"\x65x")))
        self.assertEqual(stamp,4)
        self.assertTrue(out.endswith(b"\0\0\0\1\x65x"))
        stream.feed(Packet(1,5,cfg))
        self.assertIsNone(stream.feed(Packet(0,6,unit(b"\x41x"))))
        for bad in (b"x",wrap(0,b"ab")[:-1],wrap(7,b"abc"),wrap(2,b"x")):
            with self.assertRaises(MirrorError):
                list(packets(io.BytesIO(bad)))
        with self.assertRaises(MirrorError):
            stream.feed(Packet(0,7,b"\0\0\0\x05x"))

    def test_real_h264_through_packet_framing(self):
        import re
        with tempfile.TemporaryDirectory() as folder:
            original=pathlib.Path(folder)/"original.h264"
            restored=pathlib.Path(folder)/"restored.h264"
            subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                            "testsrc2=size=320x180:rate=15","-frames:v","12",
                            "-c:v","libx264","-threads","1","-pix_fmt","yuv420p",
                            "-x264-params","aud=1:slices=1:keyint=30",
                            "-f","h264",str(original)],check=True,timeout=20)
            nal=[n for n in re.split(b"\x00\x00(?:\x00)?\x01",original.read_bytes()) if n]
            sps=next(n for n in nal if n[0]&31==7)
            pps=next(n for n in nal if n[0]&31==8)
            data=bytearray(wrap(1,avcc(sps,pps)))
            au=[]
            count=0
            def emit():
                nonlocal count
                if any(n[0]&31 in (1,5) for n in au):
                    count+=1
                    data.extend(wrap(0,b"".join(unit(n) for n in au),count))
            for n in nal:
                if n[0]&31==9:
                    emit()
                    au=[]
                if n[0]&31 not in (7,8):
                    au.append(n)
            emit()
            data.extend(wrap(2,b""))
            with restored.open("wb") as out:
                self.assertEqual(unpack_fixture(io.BytesIO(data),out),12)
            self.assertEqual(decode_fixture(restored,LatestJPEG(),640,360,limit=12),12)


if __name__=="__main__":
    unittest.main(verbosity=2)
