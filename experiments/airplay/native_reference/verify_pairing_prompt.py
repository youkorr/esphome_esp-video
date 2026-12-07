"""Exercise native random-password authentication in the real UxPlay binary.
Synthetic SETUP has deliberately invalid media-key lengths: after a correct
password it must reach the media validator and return 400, not start a stream.
Never print the password, digest, nonce, or client identifiers.
"""
import hashlib
import json
import plistlib
import re
import socket
import time
import urllib.request

def status():
    with urllib.request.urlopen("http://127.0.0.1:7262/state",timeout=2) as r:
        return json.load(r)

def exchange(conn,method,path,cseq,body=b"",content_type=None,auth=None,expected=200,session=None,http=False):
    protocol="HTTP/1.1" if http else "RTSP/1.0"
    request=f"{method} {path} {protocol}\r\nUser-Agent: Portall-CI\r\nContent-Length: {len(body)}\r\n"
    if http:
        request+="Host: 127.0.0.1:35001\r\n"
        if session:
            request+=f"X-Apple-Session-ID: {session}\r\n"
    else:
        request+=f"CSeq: {cseq}\r\n"
    if content_type:
        request+=f"Content-Type: {content_type}\r\n"
    if auth:
        request+=f"Authorization: {auth}\r\n"
    conn.sendall(request.encode()+b"\r\n"+body)
    stream=conn.makefile("rb")
    try:
        first=stream.readline(4096)
        if not first.startswith(f"{protocol} {expected} ".encode()):
            raise RuntimeError(f"native RTSP {method} {path}: expected {expected}")
        headers={}
        while True:
            line=stream.readline(8192)
            if line==b"\r\n":break
            if not line:raise RuntimeError("truncated RTSP response")
            key,_,value=line.partition(b":")
            headers[key.lower()]=value.strip()
        n=int(headers.get(b"content-length",b"0"))
        if not 0<=n<=65536:raise RuntimeError("invalid RTSP response length")
        data=stream.read(n)
        if len(data)!=n:raise RuntimeError("truncated RTSP body")
        return data,headers
    finally:
        stream.close()

CONTENT="application/x-apple-binary-plist"
# No real session or actual decryption keys are created by this probe.
BODY=plistlib.dumps({"deviceID":"02:00:00:00:00:01","name":"Portall CI","model":"CI",
                     "eiv":b"invalid","ekey":b"invalid"},fmt=plistlib.FMT_BINARY)

def challenge(conn,cseq,auth=None):
    _,headers=exchange(conn,"SETUP","/stream",cseq,BODY,CONTENT,auth,expected=401)
    value=headers.get(b"www-authenticate",b"").decode()
    match=re.search(r'nonce="([0-9a-fA-F]{32})"',value)
    if not match or 'realm="raop"' not in value:
        raise RuntimeError("missing native Digest challenge")
    return match.group(1)

def digest(pin,nonce,method="SETUP",path="/stream"):
    def md5(s):
        return hashlib.md5(s.encode(),usedforsecurity=False).hexdigest()
    result=md5(md5("ci:raop:"+pin)+":"+nonce+":"+md5(method+":"+path))
    return f'Digest username="ci", realm="raop", nonce="{nonce}", uri="{path}", response="{result}"'

def wait_pin():
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        pin=status().get("pin","")
        if re.fullmatch(r"[0-9]{4}",pin):
            return pin
        time.sleep(.1)
    raise RuntimeError("native challenge did not produce a PIN")

def negotiate(conn):
    qualifier=plistlib.dumps({"qualifier":["txtAirPlay"]},fmt=plistlib.FMT_BINARY)
    body,_=exchange(conn,"GET","/info",1,qualifier,CONTENT)
    result=plistlib.loads(body)
    assert isinstance(result.get("txtAirPlay"),bytes) and result["txtAirPlay"],"missing actual AirPlay TXT"
    body,_=exchange(conn,"GET","/info",2)
    result=plistlib.loads(body)
    assert result.get("features") and result.get("pk"),"missing native capabilities"
    challenge(conn,3)

def verify_authentication():
    # A client may close the first connection before entering the PIN.
    with socket.create_connection(("127.0.0.1",35001),timeout=5) as conn:
        conn.settimeout(5)
        negotiate(conn)
        pin=wait_pin()
    time.sleep(1.5)
    assert status().get("pin")==pin,"PIN disappeared after initial RTSP socket closed"
    with socket.create_connection(("127.0.0.1",35001),timeout=5) as conn:
        conn.settimeout(5)
        nonce=challenge(conn,1)
        pin=wait_pin()
        wrong="9999" if pin!="9999" else "9998"
        nonce=challenge(conn,2,digest(wrong,nonce))
        # Correct password passes authorization; invalid media fields are
        # rejected at the following stage (400 instead of a Digest 401).
        exchange(conn,"SETUP","/stream",3,BODY,CONTENT,digest(pin,nonce),expected=400)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline and status().get("pin"):
            time.sleep(.1)
        assert not status().get("pin"),"PIN not cleared after authentication"
    print("Native SETUP: random PIN, wrong password rejected, correct password authenticated, invalid media safely rejected (secrets redacted)")

def verify_hls():
    import uuid
    session=str(uuid.uuid4())
    path="/server-info"
    with socket.create_connection(("127.0.0.1",35001),timeout=5) as conn:
        conn.settimeout(5)
        exchange(conn,"POST","/play",None,session=session,http=True,expected=401)
        _,headers=exchange(conn,"GET",path,None,session=session,http=True,expected=401)
        nonce=re.search(r'nonce="([0-9a-fA-F]{32})"',headers[b"www-authenticate"].decode()).group(1)
        pin=wait_pin()
        body,_=exchange(conn,"GET",path,None,session=session,http=True,auth=digest(pin,nonce,"GET",path))
        assert plistlib.loads(body).get("features"),"HLS server info missing"
    with socket.create_connection(("127.0.0.1",35001),timeout=5) as conn:
        conn.settimeout(5)
        body,_=exchange(conn,"GET",path,None,session=session,http=True)
        assert plistlib.loads(body).get("features")
        exchange(conn,"POST","/play",None,session=str(uuid.uuid4()),http=True,expected=403)
    with socket.create_connection(("127.0.0.1",35001),timeout=5) as conn:
        conn.settimeout(5)
        exchange(conn,"POST","/play",None,http=True,expected=403)
    print("Native HLS control: unauthenticated play rejected, correct PIN accepted, same-session reconnect authorized, other session rejected")

if __name__=="__main__":
    verify_authentication()
    verify_hls()
