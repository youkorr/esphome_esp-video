"""Generate a local-only Guition integration build with throwaway credentials."""
import base64
from pathlib import Path
import secrets

board = Path(__file__).resolve().parents[2] / "yaml/portall-guit-10-p4.yaml"
target = Path(__file__).with_name("guition-ci.yaml")
source = board.read_text()
remote = """      type: git
      url: https://github.com/youkorr/esphome_esp-video
      ref: main
    components: [portall, portall_bt]
    refresh: 0s"""
local = """      type: local
      path: ../../components
    components: [portall, portall_bt, portall_carplay]"""
if source.count(remote) != 1:
    raise ValueError("Check Portall external components in the Guition example")
source = source.replace(remote, local)
source = source.replace('key: ""', 'key: "' + base64.b64encode(secrets.token_bytes(32)).decode() + '"')
source = source.replace('password: ""', 'password: "' + secrets.token_hex(16) + '"')
source = source.replace('password: "youkorr"', 'password: "' + secrets.token_hex(16) + '"')
source = source.replace("!secret wifi_ssid", '"portall-compile-only"')
source = source.replace("!secret wifi_password", '"' + secrets.token_hex(16) + '"')
with target.open("x") as out:
    out.write(source + "\npackages:\n  carplay: !include guition-test.yaml\n")
