"""Exercise the actual compiled UxPlay PIN endpoint, not a mock log event.
Run only inside the isolated CI receiver. Never print the generated code.
"""
import json
import re
import socket
import time
import urllib.request

def status():
    with urllib.request.urlopen("http://127.0.0.1:7262/state",timeout=2) as r:
        return json.load(r)

# UxPlay's RAOP/AirPlay control listener is the verified advertised 35001.
with socket.create_connection(("127.0.0.1",35001),timeout=5) as conn:
    conn.settimeout(5)
    conn.sendall(b"POST /pair-pin-start RTSP/1.0\r\nCSeq: 1\r\n"
                 b"User-Agent: Portall-CI\r\nContent-Length: 0\r\n\r\n")
    data=b""
    while b"\r\n\r\n" not in data and len(data)<16384:
        chunk=conn.recv(4096)
        if not chunk:break
        data+=chunk
    if not data.startswith(b"RTSP/1.0 200"):
        raise RuntimeError("native pair-pin-start failed: "+repr(data.split(b"\r\n",1)[0]))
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
print("Native RTSP request -> UxPlay-generated four-digit PIN -> local state: OK (PIN redacted)")
