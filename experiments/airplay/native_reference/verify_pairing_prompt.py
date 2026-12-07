"""Exercise the actual compiled UxPlay PIN endpoint, not a mock log event.
Run only inside the isolated CI receiver. Never print the generated code.
"""
import json
import plistlib
import re
import socket
import time
import urllib.request

def status():
    with urllib.request.urlopen("http://127.0.0.1:7262/state",timeout=2) as r:
        return json.load(r)

def exchange(conn,method,path,cseq,body=b"",content_type=None):
    request=f"{method} {path} RTSP/1.0\r\nCSeq: {cseq}\r\nUser-Agent: Portall-CI\r\nContent-Length: {len(body)}\r\n"
    if content_type:
        request+=f"Content-Type: {content_type}\r\n"
    conn.sendall(request.encode()+b"\r\n"+body)
    stream=conn.makefile("rb")
    try:
        first=stream.readline(4096)
        if not first.startswith(b"RTSP/1.0 200"):
            raise RuntimeError("native RTSP "+method+" "+path+" failed")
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
        return data
    finally:
        stream.close()

def negotiate(conn):
    # Exercise the native information path that precedes the PIN prompt.
    # This still is not an iPhone or a completed cryptographic pairing.
    qualifier=plistlib.dumps({"qualifier":["txtAirPlay"]},fmt=plistlib.FMT_BINARY)
    result=plistlib.loads(exchange(conn,"GET","/info",1,qualifier,"application/x-apple-binary-plist"))
    assert isinstance(result.get("txtAirPlay"),bytes) and result["txtAirPlay"],"missing actual AirPlay TXT"
    result=plistlib.loads(exchange(conn,"GET","/info",2))
    assert result.get("features") and result.get("pk"),"missing native capabilities"
    exchange(conn,"POST","/pair-pin-start",3)

if __name__=="__main__":
    # UxPlay's RAOP/AirPlay control listener is the verified advertised 35001.
    with socket.create_connection(("127.0.0.1",35001),timeout=5) as conn:
        conn.settimeout(5)
        negotiate(conn)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            pin=status().get("pin","")
            if re.fullmatch(r"[0-9]{4}",pin):
                break
            time.sleep(.1)
        else:
            raise RuntimeError("native request succeeded but no PIN was delivered to the worker")
    # A real phone may close the first connection before entering the PIN.
    time.sleep(1.5)
    if status().get("pin")!=pin:
        raise RuntimeError("PIN disappeared after initial RTSP socket closed")
    print("Native RTSP /info and pairing request -> UxPlay-generated four-digit PIN -> local state: OK (PIN redacted)")
