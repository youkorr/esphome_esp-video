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
# Compile the exact optional AP + station overlay as well as the Bluetooth
# component. Use a disposable secret, never a developer's secrets.yaml.
base = target.with_name("guition-ci-base.yaml")
trial = target.with_name("wifi-coexistence.yaml").read_text()
trial = trial.replace("!include portall-guit-10-p4.yaml", "!include " + base.name)
trial = trial.replace("!secret guition_trial_ap_password", '"' + secrets.token_hex(24) + '"')
with base.open("x") as out:
    out.write(source + "\npackages:\n  carplay: !include guition-test.yaml\n  video: !include video-guition.yaml\n")
with target.open("x") as out:
    out.write(trial)
