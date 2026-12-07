import sys
import pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]/'portall'))
"""Independent SRP client arithmetic for fixture tests; not production client."""
import hashlib
import json
import pathlib
import secrets
import socket
import tempfile
import threading
import unittest
import urllib.request
import urllib.error

from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from pyhap.params import get_srp_context
from airplay_lab.pairing import (tlv_encode,tlv_decode,raw_public,nonce,STATE,PUBLIC_KEY,
                     IDENTIFIER,SIGNATURE,ENCRYPTED,ERROR)
from airplay_lab.enrollment import KeyStore,Enrollment,PairSetup,METHOD,SALT,PROOF,setup_derive
from airplay_lab.control import handle
from airplay_lab.panel import start_panel

H=lambda data:hashlib.sha512(data).digest()
I=lambda data:int.from_bytes(data,"big")
B=lambda n:n.to_bytes(max(1,(n.bit_length()+7)//8),"big")


class Client:
    def __init__(self,pin):
        self.pin=pin.encode()
        self.id=b"test-controller"
        self.key=ed25519.Ed25519PrivateKey.generate()

    def m1(self):
        return tlv_encode({STATE:b"\x01",METHOD:b"\x00"})

    def m3(self,body):
        f=tlv_decode(body)
        assert f[STATE]==b"\x02"
        ctx=get_srp_context(3072,hashlib.sha512,16)
        N,g=ctx["N"],ctx["g"]
        pad=lambda n:n.to_bytes(384,"big")
        a=secrets.randbits(256) or 1
        A=pow(g,a,N)
        salt=f[SALT]
        public=I(f[PUBLIC_KEY])
        k=I(H(pad(N)+pad(g)))
        x=I(H(salt+H(b"Pair-Setup:"+self.pin)))
        u=I(H(pad(A)+pad(public)))
        shared=pow((public-k*pow(g,x,N))%N,a+u*x,N)
        self.secret=B(I(H(B(shared))))
        proof=H(bytes(a^b for a,b in zip(H(B(N)),H(B(g))))+
                H(b"Pair-Setup")+salt+B(A)+B(public)+self.secret)
        self.serverproof=H(B(A)+proof+self.secret)
        return tlv_encode({STATE:b"\x03",PUBLIC_KEY:B(A),PROOF:proof})

    def m5(self,body):
        f=tlv_decode(body)
        assert f[PROOF]==self.serverproof
        pub=raw_public(self.key.public_key())
        sig=self.key.sign(setup_derive(self.secret,b"Controller-Sign")+self.id+pub)
        self.cipher=ChaCha20Poly1305(setup_derive(self.secret,b"Encrypt"))
        return tlv_encode({STATE:b"\x05",ENCRYPTED:self.cipher.encrypt(
            nonce(b"PS-Msg05"),tlv_encode({IDENTIFIER:self.id,PUBLIC_KEY:pub,SIGNATURE:sig}),None)})

    def verify(self,body):
        f=tlv_decode(body)
        assert f[STATE]==b"\x06"
        sub=tlv_decode(self.cipher.decrypt(nonce(b"PS-Msg06"),f[ENCRYPTED],None))
        ed25519.Ed25519PublicKey.from_public_bytes(sub[PUBLIC_KEY]).verify(
            sub[SIGNATURE],setup_derive(self.secret,b"Accessory-Sign")+sub[IDENTIFIER]+sub[PUBLIC_KEY])
        return sub


class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path=pathlib.Path(self.folder.name)/"keys"
        self.store=KeyStore(self.path)
        self.now=[0]
        self.owner=Enrollment(self.store,clock=lambda:self.now[0])

    def complete(self,pin):
        client=Client(pin)
        setup=PairSetup(self.owner)
        response=setup.exchange(client.m1())
        response=setup.exchange(client.m3(response))
        return client,client.verify(setup.exchange(client.m5(response)))

    def test_persistent_pairing_and_forget(self):
        pin=self.owner.open()
        client,identity=self.complete(pin)
        self.assertIsNone(self.owner.status()["pin"])
        self.assertEqual(self.store.count(),1)
        restarted=KeyStore(self.path)
        self.assertEqual(identity[IDENTIFIER],restarted.identity)
        self.assertEqual(identity[PUBLIC_KEY],raw_public(restarted.key.public_key()))
        self.assertEqual(raw_public(restarted.peers[client.id]),raw_public(client.key.public_key()))
        self.assertEqual((self.path/"identity.json").stat().st_mode&0o777,0o600)
        self.assertIsNotNone(restarted.verifier())
        self.owner.forget()
        self.assertEqual(KeyStore(self.path).count(),0)

    def test_closed_wrong_pin_and_attempt_limit(self):
        self.assertIn(ERROR,tlv_decode(PairSetup(self.owner).exchange(Client("000-00-000").m1())))
        pin=self.owner.open()
        bad="000-00-000" if pin!="000-00-000" else "111-11-111"
        for _ in range(3):
            c=Client(bad); s=PairSetup(self.owner)
            m2=s.exchange(c.m1())
            self.assertIn(ERROR,tlv_decode(s.exchange(c.m3(m2))))
        self.assertIn(ERROR,tlv_decode(PairSetup(self.owner).exchange(Client(pin).m1())))
        self.assertEqual(self.store.count(),0)

    def test_expiry_and_tamper(self):
        pin=self.owner.open()
        c=Client(pin);s=PairSetup(self.owner)
        m3=c.m3(s.exchange(c.m1()))
        self.now[0]=121
        self.assertIn(ERROR,tlv_decode(s.exchange(m3)))
        pin=self.owner.open()
        c=Client(pin);s=PairSetup(self.owner)
        m5=c.m5(s.exchange(c.m3(s.exchange(c.m1()))))
        m5=m5[:-1]+bytes([m5[-1]^1])
        self.assertIn(ERROR,tlv_decode(s.exchange(m5)))
        self.assertEqual(self.store.count(),0)

    def test_real_rtsp_socket(self):
        a,b=socket.socketpair()
        self.addCleanup(a.close);self.addCleanup(b.close)
        a.settimeout(3)
        pin=self.owner.open()
        c=Client(pin)
        thread=threading.Thread(target=handle,args=(b,"Lab","02:50:4F:52:54:01",None,self.owner),daemon=True)
        thread.start()
        stream=a.makefile("rb")
        self.addCleanup(stream.close)
        def exchange(body):
            a.sendall(b"POST /pair-setup RTSP/1.0\r\nContent-Type: application/pairing+tlv8\r\nContent-Length: "+str(len(body)).encode()+b"\r\n\r\n"+body)
            self.assertIn(b"200 OK",stream.readline())
            headers={}
            while True:
                line=stream.readline()
                if line==b"\r\n":break
                self.assertTrue(line)
                k,v=line.split(b":",1);headers[k.lower()]=v.strip()
            return stream.read(int(headers[b"content-length"]))
        m2=exchange(c.m1())
        m4=exchange(c.m3(m2))
        c.verify(exchange(c.m5(m4)))
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.store.count(),1)

    def test_private_panel(self):
        server=start_panel(self.owner,0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin="http://127.0.0.1:"+str(server.server_address[1])
        url=origin+"/pairing"
        def request(action=None,source=origin):
            data=json.dumps({"action":action}).encode() if action else None
            headers={"Origin":source,"Content-Type":"application/json"} if data else {}
            with urllib.request.urlopen(urllib.request.Request(url,data=data,headers=headers),timeout=3) as r:
                return json.load(r)
        self.assertIsNone(request()["pin"])
        with self.assertRaises(urllib.error.HTTPError) as err:
            request("open","http://evil.test")
        self.assertEqual(err.exception.code,403)
        self.assertIsNotNone(request("open")["pin"])
        self.assertIsNone(request("close")["pin"])


if __name__=="__main__":
    unittest.main(verbosity=2)
