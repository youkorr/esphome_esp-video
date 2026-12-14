#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Build Portall as a PAPP2 app for the ESP32-P4 Launcher.

    python build.py --sdk <launcher checkout>/papp-sdk

Needs the riscv32-esp-elf toolchain (on PATH or under ~/.espressif) and
pyelftools. Writes build/portall.papp with its icon.png. Inside the launcher's
own tree (apps/portall/) --sdk can be left out."""
import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--sdk", default=os.environ.get("PAPP_SDK", str(HERE.parents[1] / "papp-sdk")))
ap.add_argument("--out", default=str(HERE / "build"))
args = ap.parse_args()
sdk = Path(args.sdk)
if not (sdk / "tools/papp_build.py").is_file():
    sys.exit(f"PAPP SDK not found at {sdk}: pass --sdk <launcher checkout>/papp-sdk")
sys.path.insert(0, str(sdk / "tools"))
import papp_build  # noqa: E402

source = str(HERE / "main.cpp")
papp_build.build(
    "portall",
    [source],
    includes=[str(HERE)],
    libc=True,
    out_dir=args.out,
    app_cflags=["-O2"],
    per_file_cflags={source: ["-std=gnu++17", "-fno-exceptions", "-fno-rtti",
                              "-fno-threadsafe-statics", "-fno-use-cxa-atexit",
                              "-Wall", "-Wextra", "-Werror",
                              "-Wno-missing-field-initializers"]},
    extra_libs=["-lstdc++"],
    icon_dir=str(HERE),
    version_dir=str(HERE),
)
