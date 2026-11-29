#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""A panel_buffers stream, refresh by refresh, on a workstation.

  python3 tools/checkstream.py --driver /path/to/lvgl_9.5 --esphome DIR [--tree CHECKOUT] [--case ...]

Builds the shipped portall.cpp, pipeline.cpp and direct_panel.cpp with the
display driver's real ScanoutBuffers (mipi_dsi_direct.h, from the lvgl_9.5
fork), against a scan-out at the Guition's 51.97 Hz, and says for each case
how many pictures the board counts against how many the glass scans.

The JPEG engine, the driver's cache syncs and the link are timed stand-ins.

It needs Portall 4.66.0 or later (panel_buffers, components/portall/
direct_panel.cpp). --tree takes components/portall and tools/pipetest from
another checkout of this repository, for a branch that does not carry them.

A case is one string, 'NAME | ARGUMENTS', for example
  --case "behind, decode 16 ms | --decode 16 --jitter 0.1 --sync 1"
Arguments: --decode MS, --jitter FRACTION, --per-kb US, --sync MS (each of the
driver's two cache syncs), --offer FPS (0: the board is always behind),
--link MBIT, --size KB, --stall-every S, --stall MS, --hz HZ, --seconds S,
--fix 1 (the driver as corrected on youkorr/lvgl_9.5 claude/laughing-planck-l2xbwz:
waiters wake at a completion, and a present waits for the panel to take the
picture it replaces; it needs that branch's mipi_dsi_direct.h as --driver).
"""
import argparse
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import checkpipeline as base  # noqa: E402

CASES = [
    # The board behind, as the add-on's log shows it (snd_wnd nearly shut).
    ("behind, decode 8 ms", ["--decode", "8"]),
    ("behind, decode 8 ms, fix", ["--decode", "8", "--fix", "1"]),
    ("behind, decode 14 ms +-10%, syncs 1 ms", ["--decode", "14", "--jitter", "0.1", "--sync", "1"]),
    ("behind, decode 15 ms +-10%, syncs 1 ms", ["--decode", "15", "--jitter", "0.1", "--sync", "1"]),
    ("behind, decode 16 ms +-10%, syncs 1 ms", ["--decode", "16", "--jitter", "0.1", "--sync", "1"]),
    ("behind, decode 17 ms +-10%, syncs 1 ms", ["--decode", "17", "--jitter", "0.1", "--sync", "1"]),
    ("behind, decode 17 ms +-10%, syncs 1 ms, fix", ["--decode", "17", "--jitter", "0.1", "--sync", "1", "--fix", "1"]),
    ("60.6 Hz, behind, decode 14 ms", ["--hz", "60.63", "--decode", "14"]),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--driver", type=pathlib.Path, required=True)
    parser.add_argument("--esphome")
    parser.add_argument("--tree", type=pathlib.Path, help="a checkout holding Portall 4.66.0 or later")
    parser.add_argument("--case", action="append", help="'NAME | --decode 8 --stall 90 ...'")
    args = parser.parse_args()
    esphome = base.find_esphome(args.esphome)
    tree = (args.tree or base.ROOT).resolve()
    portall, pipetest = tree / "components/portall", tree / "tools/pipetest"
    if not (portall / "direct_panel.cpp").exists():
        print(f"{portall} has no panel_buffers path (Portall 4.66.0+); give --tree a checkout of main")
        return 2
    # ESPHome's headers are staged the way that tree's own checkpipeline.py
    # stages them, since the two move together.
    spec = importlib.util.spec_from_file_location("tree_checkpipeline", tree / "tools/checkpipeline.py")
    staging = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(staging)
    header = args.driver / "components/mipi_dsi/mipi_dsi_direct.h"
    if not header.exists():
        header = args.driver / "mipi_dsi_direct.h"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        es = staging.stage(esphome, tmp / "es")
        inc = es / "esphome/components/mipi_dsi"
        inc.mkdir()
        shutil.copy(header, inc)
        sources = [base.ROOT / "tools/streamtest/stream.cpp", pipetest / "rtos.cpp", pipetest / "core.cpp",
                   *(portall / n for n in ("portall.cpp", "pipeline.cpp", "direct_panel.cpp")),
                   es / "esphome/core/color.cpp", es / "esphome/components/display/display.cpp",
                   es / "esphome/components/display/rect.cpp"]
        binary = tmp / "streamtest"
        cmd = ["g++", "-std=gnu++20", "-O2", "-pthread", "-Wall", "-Wno-unused", f"-I{pipetest / 'stub'}",
               f"-I{es}", f"-I{portall}", f"-I{tree / 'components/usb_display_tusb'}",
               *map(str, sources), "-o", str(binary)]
        done = subprocess.run(cmd, capture_output=True, text=True)
        if done.returncode:
            print(done.stderr[-4000:])
            return 1
        cases = [(c.split('|')[0].strip(), c.split('|')[1].split()) for c in args.case] if args.case else CASES
        for name, extra in cases:
            out = subprocess.run([str(binary), *extra], capture_output=True, text=True, timeout=120)
            r = json.loads(out.stdout.strip().splitlines()[-1])
            print(f"{name:42s} board counts {r['counted']:5.1f}/s  glass {r['on_glass']:5.1f}/s  "
                  f"never shown {r['never_shown']:5.1f}/s  repeats {r['repeats']:5.1f}/s  "
                  f"steps 1/2/3+ {r['step1']:4.1f}/{r['step2']:4.1f}/{r['step3']:4.1f}  latency {r['latency_ms']:4.0f} ms")
            print(f"{'':42s} board: {r['board']}")
            if r['panelbuf']:
                print(f"{'':42s} {r['panelbuf'].strip()}")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
