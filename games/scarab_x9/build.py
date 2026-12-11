#!/usr/bin/env python3
"""Build original SCARAB X-9 and deterministic PAPP benchmark."""
import argparse, shutil, struct, subprocess, sys, zlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
SDK=ROOT/"sdk"
def icon(path):
    def chunk(t,b):
        return struct.pack(">I",len(b))+t+b+struct.pack(">I",zlib.crc32(t+b)&0xffffffff)
    data=bytearray()
    for y in range(64):
        data.append(0)
        for x in range(64):
            z=abs(x-31.5)
            c=(23,27,33)
            if 9<y<52 and z<max(2,23-abs(y-37)*.68):c=(174,89,43)
            if 19<y<40 and z<6:c=(245,177,73)
            if 34<y<54 and 12<z<20:c=(82,86,88)
            if (z-16)**2+(y-49)**2<25:c=(255,139,36)
            data.extend(c)
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",64,64,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(data))+chunk(b"IEND",b""))
def main():
    p=argparse.ArgumentParser();p.add_argument("--launcher",required=True,type=Path);a=p.parse_args()
    launcher=a.launcher.resolve()
    expected=(SDK/"reference/LAUNCHER_SDK_REVISION.txt").read_text().strip()
    actual=subprocess.check_output(["git","-C",str(launcher),"rev-parse","HEAD"],text=True).strip()
    if actual!=expected:raise SystemExit(f"Use pinned Launcher {expected}, found {actual}")
    sys.path.insert(0,str(launcher/"papp-sdk/tools"))
    import papp_build
    src=SDK/"e3d/src"
    engine=[str(src/f) for f in ("e3d.c","e3d_render.c","e3d_simd_pie.c","e3d_simd_espv.c")]
    simd={str(src/"e3d_simd_pie.c"):["-march=rv32imafc_zicsr_zifencei_xesppie"],
          str(src/"e3d_simd_espv.c"):["-march=rv32imafc_zicsr_zifencei_xespv"]}
    assets=ROOT/"build/scarab_assets";assets.mkdir(parents=True,exist_ok=True)
    icon(assets/"icon.png");(assets/"version.txt").write_text("0.2.0\n")
    for name,bench in (("scarab_x9",0),("scarab_x9_bench",1)):
        out=ROOT/"build/scarab_papp"/name
        papp_build.build(name,[str(ROOT/"games/scarab_x9/main.c"),*engine],
            includes=[str(SDK/"e3d/include"),str(src),str(SDK/"include"),str(SDK/"examples/neon_r13")],
            libc=True,out_dir=str(out),app_cflags=["-O2","-Wextra","-Wno-unused-parameter",f"-DSCARAB_BENCH={bench}"],
            per_file_cflags=simd,icon_dir=str(assets),version_dir=str(assets))
        dest=ROOT/"build/SDcard/apps"/name;dest.mkdir(parents=True,exist_ok=True)
        for f in (name+".papp","icon.png"):shutil.copy2(out/f,dest/f)
if __name__=="__main__":main()
