"""Persistent, explicitly authorized HAP Pair Setup for Portall's private lab.

Uses HAP-python's SRP-3072 server primitive and cryptography for signatures,
HKDF and authenticated encryption. No Apple-specific credentials or media
authorization. Pairing is distinct from permission to play protected content.
"""
import hashlib
import hmac
import json
import os
import pathlib
import secrets
import stat
import tempfile
import threading
import time

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from pyhap.hsrp import Server as SRPServer
from pyhap.params import get_srp_context

from .pairing import (PairError, PairVerify, tlv_encode, tlv_decode, exact_fields,
                     raw_public, derive, nonce, IDENTIFIER, PUBLIC_KEY,
                     ENCRYPTED, STATE, ERROR, SIGNATURE)

METHOD, SALT, PROOF = 0, 2, 4
MAX_PEERS = 16
WINDOW = 120
MAX_ATTEMPTS = 3
MAX_FILE = 8192


class KeyStore:
    """One local owner, one private directory. No PIN stored on disk."""
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        mode = self.path.lstat()
        if not stat.S_ISDIR(mode.st_mode) or mode.st_uid != os.getuid() or mode.st_mode & 0o077:
            raise OSError("pairing directory must be private and owner-controlled")
        self.file = self.path / "identity.json"
        self.lock = threading.RLock()
        self.peers = {}
        try:
            fd = os.open(self.file, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            self.identity = secrets.token_hex(16).encode("ascii")
            self.key = ed25519.Ed25519PrivateKey.generate()
            self._write({})
        else:
            with os.fdopen(fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_mode & 0o077):
                    raise OSError("pairing identity file is not private")
                raw = handle.read(MAX_FILE+1)
            if len(raw)>MAX_FILE:
                raise PairError("pairing file size")
            data = json.loads(raw)
            if not isinstance(data,dict) or set(data)!={"identity","key","peers"}:
                raise PairError("invalid pairing file")
            self.identity = bytes.fromhex(data["identity"])
            if len(self.identity)!=32 or any(c not in b"0123456789abcdef" for c in self.identity):
                raise PairError("invalid receiver identity")
            self.key = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(data["key"]))
            if not isinstance(data["peers"],dict) or len(data["peers"])>MAX_PEERS:
                raise PairError("invalid peer list")
            for identifier,value in data["peers"].items():
                ident=bytes.fromhex(identifier)
                if not 1<=len(ident)<=64:
                    raise PairError("invalid controller identity")
                self.peers[ident]=ed25519.Ed25519PublicKey.from_public_bytes(bytes.fromhex(value))

    def _write(self, peers):
        key = self.key.private_bytes(serialization.Encoding.Raw,
                                     serialization.PrivateFormat.Raw,
                                     serialization.NoEncryption())
        data = {"identity":self.identity.hex(),"key":key.hex(),
                "peers":{ident.hex():raw_public(pub).hex() for ident,pub in peers.items()}}
        name=None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path, mode="w", encoding="utf-8",
                                             prefix=".identity-", delete=False) as handle:
                name=handle.name
                json.dump(data,handle,separators=(",",":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name,self.file)
        finally:
            if name is not None and os.path.exists(name):
                os.unlink(name)

    def enroll(self, identity, public):
        if not isinstance(identity,bytes) or not 1<=len(identity)<=64:
            raise PairError("controller identity")
        pub=ed25519.Ed25519PublicKey.from_public_bytes(public)
        with self.lock:
            if identity in self.peers:
                if raw_public(self.peers[identity]) != public:
                    raise PairError("identity key replacement forbidden")
                return
            if len(self.peers)>=MAX_PEERS:
                raise PairError("peer limit")
            candidate={**self.peers,identity:pub}
            self._write(candidate)
            self.peers=candidate

    def forget_all(self):
        with self.lock:
            self._write({})
            self.peers={}

    def verifier(self):
        with self.lock:
            if not self.peers:
                return None
            return PairVerify(self.identity,self.key,self.peers)

    def count(self):
        with self.lock:
            return len(self.peers)


class Enrollment:
    """A local operator opens a short, one-use window; at most 3 SRP starts."""
    def __init__(self,store,clock=time.monotonic,*,auto_prompt=False):
        self.store=store
        self.clock=clock
        self.lock=threading.RLock()
        self.pin=None
        self.until=0
        self.attempts=0
        self.generation=0
        self.auto_prompt=auto_prompt
        self.next_prompt=0

    def open(self):
        with self.lock:
            # HAP lab setup code (8 digits), not a claim about AirPlay's
            # actual four-digit screen PIN or transient setup variants.
            while True:
                digits=f"{secrets.randbelow(100_000_000):08d}"
                if len(set(digits))>1 and digits not in ("12345678","87654321"):
                    break
            self.pin=f"{digits[:3]}-{digits[3:5]}-{digits[5:]}"
            self.until=self.clock()+WINDOW
            self.attempts=0
            self.generation+=1
            return self.pin

    def close(self):
        with self.lock:
            self.pin=None
            self.until=0
            self.generation+=1

    def status(self):
        with self.lock:
            if self.pin is not None and self.clock()>=self.until:
                self.close()
            return {"pin":self.pin,"remaining":max(0,int(self.until-self.clock())) if self.pin else 0,
                    "peers":self.store.count(),"attempts":max(0,MAX_ATTEMPTS-self.attempts)}

    def begin(self):
        with self.lock:
            # Called only after a valid HAP M1. Opt-in receiver may display a
            # local PIN automatically, never authorize without the SRP proof.
            # Cancellation, bad guesses and expiry cannot spam new prompts.
            now=self.clock()
            if self.auto_prompt and (self.pin is None or now>=self.until) and now>=self.next_prompt:
                self.open()
                self.next_prompt=now+WINDOW
            if self.pin is None or self.clock()>=self.until or self.attempts>=MAX_ATTEMPTS:
                raise PairError("enrollment closed")
            self.attempts+=1
            return self.generation,self.pin.encode("ascii")

    def valid(self,generation):
        with self.lock:
            return self.pin is not None and generation==self.generation and self.clock()<self.until

    def commit(self,generation,identity,key):
        with self.lock:
            if not self.valid(generation):
                raise PairError("enrollment expired")
            self.store.enroll(identity,key)
            self.close()

    def forget(self):
        with self.lock:
            self.close()
            self.store.forget_all()


def setup_derive(secret,role):
    return derive(secret,b"Pair-Setup-"+role+b"-Salt",b"Pair-Setup-"+role+b"-Info")


class PairSetup:
    """M1/M3/M5 on one socket. No implicit enrollment outside the open window."""
    def __init__(self,enrollment):
        self.owner=enrollment
        self.phase=1
        self.generation=None
        self.srp=None
        self.secret=None

    def abort(self):
        self.phase=0
        self.srp=None
        self.secret=None

    def exchange(self,body):
        response_state=self.phase+1 if self.phase in (1,3,5) else 6
        try:
            fields=tlv_decode(body)
            if self.phase==1:
                exact_fields(fields,{STATE:1,METHOD:1})
                if fields[STATE]!=b"\x01" or fields[METHOD]!=b"\x00":
                    raise PairError("unsupported setup method")
                self.generation,pin=self.owner.begin()
                self.srp=SRPServer(get_srp_context(3072,hashlib.sha512,16),b"Pair-Setup",pin)
                salt,B=self.srp.get_challenge()
                self.phase=3
                return tlv_encode({STATE:b"\x02",SALT:salt,PUBLIC_KEY:B.to_bytes(384,"big")})
            if not self.owner.valid(self.generation):
                raise PairError("enrollment expired")
            if self.phase==3:
                exact_fields(fields,{STATE:1,PUBLIC_KEY:None,PROOF:64})
                A=fields[PUBLIC_KEY]
                if fields[STATE]!=b"\x03" or not 1<=len(A)<=384:
                    raise PairError("invalid M3")
                number=int.from_bytes(A,"big")
                if not 0<number<self.srp.N:
                    raise PairError("invalid SRP element")
                self.srp.set_A(A)
                if not hmac.compare_digest(self.srp.M,fields[PROOF]):
                    raise PairError("invalid SRP proof")
                proof=self.srp.HAMK
                # Preserve the library's HAP session-key serialization.
                self.secret=self.srp.Kb
                self.srp=None
                self.phase=5
                return tlv_encode({STATE:b"\x04",PROOF:proof})
            if self.phase!=5:
                raise PairError("unexpected setup state")
            exact_fields(fields,{STATE:1,ENCRYPTED:None})
            if fields[STATE]!=b"\x05":
                raise PairError("expected M5")
            cipher=ChaCha20Poly1305(setup_derive(self.secret,b"Encrypt"))
            sub=tlv_decode(cipher.decrypt(nonce(b"PS-Msg05"),fields[ENCRYPTED],None))
            exact_fields(sub,{IDENTIFIER:None,PUBLIC_KEY:32,SIGNATURE:64})
            ident,pub=sub[IDENTIFIER],sub[PUBLIC_KEY]
            if not 1<=len(ident)<=64:
                raise PairError("controller identity")
            ed25519.Ed25519PublicKey.from_public_bytes(pub).verify(
                sub[SIGNATURE],setup_derive(self.secret,b"Controller-Sign")+ident+pub)
            store=self.owner.store
            public=raw_public(store.key.public_key())
            material=setup_derive(self.secret,b"Accessory-Sign")+store.identity+public
            payload=tlv_encode({IDENTIFIER:store.identity,PUBLIC_KEY:public,
                                SIGNATURE:store.key.sign(material)})
            sealed=cipher.encrypt(nonce(b"PS-Msg06"),payload,None)
            # Commit the authenticated identity before reporting success.
            self.owner.commit(self.generation,ident,pub)
            self.phase=6
            self.secret=None
            return tlv_encode({STATE:b"\x06",ENCRYPTED:sealed})
        except (ValueError,InvalidSignature,InvalidTag,OSError):
            self.abort()
            return tlv_encode({STATE:bytes([response_state]),ERROR:b"\x02"})
