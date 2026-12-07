"""HAP Pair Verify and encrypted control records for preauthorized lab peers.

No pairing enrollment, MFi emulation, or Apple private keys. Keys are generated
locally by the test harness. This module is not a production receiver.
"""
import struct
import time

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

IDENTIFIER, PUBLIC_KEY, ENCRYPTED, STATE, ERROR, SIGNATURE = 1, 3, 5, 6, 7, 10
MAX_TLV = 4096
MAX_RECORD = 1024


class PairError(ValueError):
    pass


def tlv_encode(fields):
    result = bytearray()
    for tag, value in fields.items():
        if not isinstance(tag, int) or not 0 <= tag <= 254 or not isinstance(value, bytes) or len(value)>MAX_TLV:
            raise PairError("TLV field")
        for i in range(0, max(1,len(value)), 255):
            part = value[i:i+255]
            result.extend(bytes((tag,len(part)))+part)
        if len(result)>MAX_TLV:
            raise PairError("TLV size")
    return bytes(result)


def tlv_decode(data):
    if not isinstance(data,bytes) or len(data)>MAX_TLV:
        raise PairError("TLV size")
    pos=0
    fields={}
    previous=None
    previous_len=0
    while pos<len(data):
        if len(data)-pos<2:
            raise PairError("truncated TLV")
        tag,n=data[pos:pos+2]
        pos+=2
        if tag==255 or pos+n>len(data):
            raise PairError("invalid TLV")
        value=data[pos:pos+n]
        pos+=n
        if tag in fields:
            if previous!=tag or previous_len!=255 or n==0:
                raise PairError("ambiguous TLV")
            fields[tag]+=value
        else:
            fields[tag]=value
        previous,previous_len=tag,n
    return fields


def raw_public(key):
    return key.public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)


def derive(secret,salt,info):
    return HKDF(algorithm=hashes.SHA512(),length=32,salt=salt,info=info).derive(secret)


def verify_key(secret):
    return derive(secret,b"Pair-Verify-Encrypt-Salt",b"Pair-Verify-Encrypt-Info")


def control_keys(secret):
    # Return receiver inbound then outbound. Controller uses opposite direction.
    return (derive(secret,b"Control-Salt",b"Control-Write-Encryption-Key"),
            derive(secret,b"Control-Salt",b"Control-Read-Encryption-Key"))


def nonce(label):
    if len(label)!=8:
        raise PairError("nonce label")
    return bytes(4)+label


def exact_fields(fields, expected):
    if set(fields)!=set(expected):
        raise PairError("unexpected TLV fields")
    for tag,size in expected.items():
        if size is not None and len(fields[tag])!=size:
            raise PairError("invalid TLV field size")


class PairVerify:
    """One M1/M3 exchange per connection; externally preapproved controller key."""
    def __init__(self, identity, signing_key, allowed):
        if not isinstance(identity,bytes) or not 1<=len(identity)<=64:
            raise PairError("receiver identity")
        self.identity=identity
        self.signing_key=signing_key
        self.allowed=dict(allowed)
        if not self.allowed or len(self.allowed)>16:
            raise PairError("preauthorized peers required")
        for identifier, key in self.allowed.items():
            if not isinstance(identifier,bytes) or not 1<=len(identifier)<=64 or not isinstance(key,ed25519.Ed25519PublicKey):
                raise PairError("invalid peer")
        self.phase=1
        self.pending=None
        self.keys=None

    def _abort(self):
        self.phase=0
        self.pending=None
        self.keys=None

    def exchange(self,body):
        response_state=2 if self.phase==1 else 4
        try:
            fields=tlv_decode(body)
            if self.phase==1:
                exact_fields(fields,{STATE:1,PUBLIC_KEY:32})
                if fields[STATE]!=b"\x01":
                    raise PairError("expected M1")
                client=fields[PUBLIC_KEY]
                private=x25519.X25519PrivateKey.generate()
                server=raw_public(private.public_key())
                secret=private.exchange(x25519.X25519PublicKey.from_public_bytes(client))
                key=verify_key(secret)
                signature=self.signing_key.sign(server+self.identity+client)
                box=ChaCha20Poly1305(key).encrypt(nonce(b"PV-Msg02"),
                    tlv_encode({IDENTIFIER:self.identity,SIGNATURE:signature}),None)
                self.pending=(client,server,secret,key,time.monotonic()+15)
                self.phase=3
                return tlv_encode({STATE:b"\x02",PUBLIC_KEY:server,ENCRYPTED:box})
            if self.phase!=3 or self.pending is None:
                raise PairError("unexpected verification")
            exact_fields(fields,{STATE:1,ENCRYPTED:None})
            if fields[STATE]!=b"\x03":
                raise PairError("expected M3")
            client,server,secret,key,expiry=self.pending
            if time.monotonic()>expiry:
                raise PairError("expired verification")
            sub=tlv_decode(ChaCha20Poly1305(key).decrypt(nonce(b"PV-Msg03"),fields[ENCRYPTED],None))
            exact_fields(sub,{IDENTIFIER:None,SIGNATURE:64})
            peer=self.allowed.get(sub[IDENTIFIER])
            if peer is None:
                raise PairError("unapproved controller")
            peer.verify(sub[SIGNATURE],client+sub[IDENTIFIER]+server)
            self.keys=control_keys(secret)
            self.pending=None
            self.phase=4
            return tlv_encode({STATE:b"\x04"})
        except (ValueError,InvalidSignature,InvalidTag):
            self._abort()
            return tlv_encode({STATE:bytes([response_state]),ERROR:b"\x02"})


class Records:
    """Authenticated, direction-specific record codec; fatal on any error."""
    def __init__(self,key):
        self.cipher=ChaCha20Poly1305(key)
        self.count=0
        self.failed=False

    def _nonce(self):
        if self.failed or self.count>=2**64:
            raise PairError("record channel closed")
        return bytes(4)+self.count.to_bytes(8,"little")

    def seal(self,plain):
        if not 1<=len(plain)<=MAX_RECORD:
            raise PairError("record length")
        aad=struct.pack("<H",len(plain))
        sealed=self.cipher.encrypt(self._nonce(),plain,aad)
        self.count+=1
        return aad+sealed

    def open(self,head,body):
        if len(head)!=2:
            self.failed=True
            raise PairError("record header")
        n=int.from_bytes(head,"little")
        if not 1<=n<=MAX_RECORD or len(body)!=n+16:
            self.failed=True
            raise PairError("record length")
        try:
            plain=self.cipher.decrypt(self._nonce(),body,head)
        except (InvalidTag,ValueError) as exc:
            self.failed=True
            raise PairError("record authentication") from exc
        self.count+=1
        return plain


class SecureSocket:
    """Socket facade for the existing RTSP Reader, with bounded read deadlines."""
    def __init__(self,sock,inbound,outbound):
        self.sock=sock
        self.rx=Records(inbound)
        self.tx=Records(outbound)
        self.buffer=b""
        self.timeout=3.0

    def settimeout(self,value):
        self.timeout=value
        self.sock.settimeout(value)

    def _read(self,n,deadline):
        data=bytearray()
        while len(data)<n:
            left=deadline-time.monotonic()
            if left<=0:
                raise TimeoutError("encrypted record deadline")
            self.sock.settimeout(left)
            chunk=self.sock.recv(n-len(data))
            if not chunk:
                raise EOFError
            data.extend(chunk)
        return bytes(data)

    def recv(self,n):
        if not self.buffer:
            deadline=time.monotonic()+self.timeout
            head=self._read(2,deadline)
            size=int.from_bytes(head,"little")
            if not 1<=size<=MAX_RECORD:
                self.rx.failed=True
                raise PairError("record length")
            self.buffer=self.rx.open(head,self._read(size+16,deadline))
        result,self.buffer=self.buffer[:n],self.buffer[n:]
        return result

    def sendall(self,data):
        deadline=time.monotonic()+self.timeout
        for pos in range(0,len(data),MAX_RECORD):
            left=deadline-time.monotonic()
            if left<=0:
                raise TimeoutError("encrypted send deadline")
            self.sock.settimeout(left)
            self.sock.sendall(self.tx.seal(data[pos:pos+MAX_RECORD]))
