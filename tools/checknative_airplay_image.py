"""Native embedded receiver smoke test inside the published Portall image."""
import os
import pathlib
import subprocess
import sys
import time
import urllib.request
import json
import re
import socket
# Use the same native pre-pairing checks in the actual distributed image.
sys.path.insert(0,"/airplay-ci")
from verify_pairing_prompt import negotiate

def state():
    with urllib.request.urlopen("http://127.0.0.1:7262/state",timeout=1) as r:
        return json.load(r)

sink="portall_ci_native"
subprocess.run(["pulseaudio","--start","--exit-idle-time=-1","--disallow-exit"],check=True,timeout=20)
subprocess.run(["pactl","load-module","module-null-sink","sink_name="+sink],check=True,timeout=10)
env=dict(os.environ,PORTALL_AIRPLAY_EMBEDDED="1",REFERENCE_NAME="Portall-ci",REFERENCE_SINK=sink)
worker=subprocess.Popen([sys.executable,"-u","/app/native_airplay_worker.py"],env=env)
try:
    end=time.monotonic()+35
    while time.monotonic()<end:
        assert worker.poll() is None,"embedded worker exited during startup"
        try:
            if state()["registered"]:break
        except (OSError,ValueError):pass
        time.sleep(.25)
    else:raise AssertionError("embedded worker did not register")
    with socket.create_connection(("127.0.0.1",35001),timeout=5) as conn:
        conn.settimeout(5)
        negotiate(conn)
        end=time.monotonic()+5
        while time.monotonic()<end:
            pin=state().get("pin","")
            if re.fullmatch(r"[0-9]{4}",pin):break
            time.sleep(.1)
        else:raise AssertionError("embedded PIN not available")
    # Keep the actual integrated worker running beyond the initial request.
    for _ in range(25):
        time.sleep(1)
        assert worker.poll() is None,"embedded worker stopped after pairing request"
        assert state().get("pin")==pin,"embedded PIN lost after disconnect"
    print("Published Portall image: shared PulseAudio, native request, PIN and runtime survival OK (PIN redacted)")
finally:
    worker.terminate()
    try:worker.wait(timeout=15)
    except subprocess.TimeoutExpired:
        worker.kill()
        worker.wait()
