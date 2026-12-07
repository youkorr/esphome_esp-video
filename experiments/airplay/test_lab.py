import sys
import pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]/'portall'))
import io
import pathlib
import plistlib
import socket
import subprocess
import tempfile
import threading
import unittest

from PIL import Image

from airplay_lab.control import Reader, ProtocolError, handle, reply, device_id, service_properties
from airplay_lab.media import LatestJPEG, decode_fixture


class ControlTests(unittest.TestCase):
    def pair(self):
        a,b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        a.settimeout(2)
        b.settimeout(2)
        return a,b

    def test_fragmented_and_pipelined(self):
        a,b = self.pair()
        a.sendall(b"GET /info RTSP/1.0\r\nCSeq: 7\r\nContent-Length: 3\r\n\r\nx")
        a.sendall(b"yzOPTIONS * RTSP/1.0\r\nCSeq: 8\r\n\r\n")
        r = Reader(b)
        req = r.request()
        self.assertEqual(req.body,b"xyz")
        self.assertEqual(req.headers["cseq"],"7")
        self.assertEqual(r.request().method,"OPTIONS")

    def test_invalid_framing(self):
        for raw in [
            b"GET /info HTTP/1.1\r\nContent-Length: 1\r\nContent-Length: 2\r\n\r\n",
            b"GET /info HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n",
            b"GET /info HTTP/1.1\r\nContent-Length: 65537\r\n\r\n",
            b"GET /info RTSP/1.0\r\nCSeq: abc\r\n\r\n",
            b"GET /info HTTP/1.1\r\nX: "+b"a"*8192,
        ]:
            with self.subTest(raw=raw[:80]):
                a,b=self.pair()
                a.sendall(raw)
                with self.assertRaises(ProtocolError):
                    Reader(b).request()

    def test_real_socket_session(self):
        a,b=self.pair()
        thread=threading.Thread(target=handle,args=(b,"Portall Lab","02:50:4F:52:54:01"),daemon=True)
        thread.start()
        stream=a.makefile("rb")
        self.addCleanup(stream.close)
        def exchange(request):
            a.sendall(request)
            status=stream.readline()
            headers={}
            while True:
                line=stream.readline()
                if line==b"\r\n":
                    break
                self.assertTrue(line)
                k,v=line.split(b":",1)
                headers[k.lower()]=v.strip()
            return status, headers, stream.read(int(headers[b"content-length"]))
        status,headers,body=exchange(b"GET /info RTSP/1.0\r\nCSeq: 1\r\n\r\n")
        self.assertIn(b"200 OK",status)
        self.assertEqual(headers[b"cseq"],b"1")
        self.assertEqual(plistlib.loads(body)["features"],0)
        self.assertEqual(headers[b"content-type"],b"application/x-apple-binary-plist")
        for endpoint in [b"/pair-setup",b"/pair-verify",b"/fp-setup",b"/auth-setup",b"/play"]:
            status,_,_=exchange(b"POST "+endpoint+b" RTSP/1.0\r\nContent-Length: 0\r\n\r\n")
            self.assertIn(b"403 Forbidden",status)
        status,_,_=exchange(b"SETUP rtsp://localhost/stream RTSP/1.0\r\n\r\n")
        self.assertIn(b"403 Forbidden",status)
        a.shutdown(socket.SHUT_WR)
        thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_discovery_does_not_claim_playback(self):
        self.assertEqual(service_properties("Portall","02:50:4F:52:54:01")["features"],"0x0")
        with self.assertRaises(ValueError):
            device_id("00:11:22:33:44:55")


class MediaTests(unittest.TestCase):
    def test_latest_jpeg_and_bounds(self):
        bridge=LatestJPEG()
        self.assertEqual(bridge.latest(),(None,0))
        bridge.publish(bytes(320*180*3),320,180)
        frame,seq=bridge.latest()
        self.assertEqual(Image.open(io.BytesIO(frame)).size,(320,180))
        self.assertEqual(bridge.latest(seq),(None,seq))
        bridge.publish(bytes([255])*(320*180*3),320,180)
        new,number=bridge.latest(seq)
        self.assertEqual(number,seq+1)
        self.assertNotEqual(new,frame)
        with self.assertRaises(ValueError):
            bridge.publish(b"",4000,4000)

    def test_h264_decode_and_real_portall_bridge(self):
        import sys
        sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]/"portall"))
        from secondary_display import Bridge
        import secrets
        with tempfile.TemporaryDirectory() as folder:
            fixture=pathlib.Path(folder)/"test.h264"
            subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                            "testsrc2=size=320x180:rate=15","-frames:v","12","-c:v","libx264",
                            "-threads","1","-pix_fmt","yuv420p","-f","h264",str(fixture)],
                           check=True,timeout=20)
            lab=LatestJPEG()
            self.assertEqual(decode_fixture(fixture,lab,640,360,limit=12),12)
            frame,seq=lab.latest()
            self.assertEqual(seq,12)
            bridge=Bridge(secrets.token_urlsafe(32))
            viewer=secrets.token_hex(16)
            self.assertTrue(bridge.viewer(viewer,True))
            self.assertTrue(bridge.publish(frame,require_viewer=True))
            received,_,stale=bridge.latest()
            self.assertFalse(stale)
            self.assertEqual(received,frame)
            self.assertEqual(Image.open(io.BytesIO(received)).size,(640,360))
            bridge.viewer(viewer,False)
            self.assertTrue(bridge.publish(frame,require_viewer=True))
            self.assertIsNone(bridge.latest()[0])


if __name__=="__main__":
    unittest.main(verbosity=2)
