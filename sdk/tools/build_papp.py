#!/usr/bin/env python3
"""Build standalone SDK examples with an external official PAPP SDK."""
import argparse,struct,sys,zlib,shutil,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def icon(path):
    def chunk(t,b):
        return struct.pack(">I",len(b))+t+b+struct.pack(">I",zlib.crc32(t+b)&0xffffffff)
    data=bytearray()
    for y in range(64):
        data.append(0)
        for x in range(64):
            c=(16,25,42)
            if 12<x<51 and 12<y<51:c=(90,155,172) if (x+y)%12<6 else (35,68,86)
            data.extend(c)
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",64,64,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(data))+chunk(b"IEND",b""))
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--launcher",required=True,type=Path)
    parser.add_argument("--only",action="append",help="build only these apps (repeatable)");args=parser.parse_args()
    launcher=args.launcher.resolve()
    expected=(ROOT/"reference/LAUNCHER_SDK_REVISION.txt").read_text().strip()
    actual=subprocess.check_output(["git","-C",str(launcher),"rev-parse","HEAD"],text=True).strip()
    if actual!=expected:raise SystemExit(f"Use pinned Launcher SDK {expected}; found {actual}")
    sys.path.insert(0,str(launcher/"papp-sdk/tools"))
    import papp_build
    src=ROOT/"e3d/src"
    engine=[str(src/f) for f in ("e3d.c","e3d_render.c","e3d_simd_pie.c","e3d_simd_espv.c")]
    simd={str(src/"e3d_simd_pie.c"):["-march=rv32imafc_zicsr_zifencei_xesppie"],
          str(src/"e3d_simd_espv.c"):["-march=rv32imafc_zicsr_zifencei_xespv"]}
    assets=ROOT/"build/papp_assets";assets.mkdir(parents=True,exist_ok=True)
    icon(assets/"icon.png");(assets/"version.txt").write_text("0.1.0\n")
    variants=[("p4g_material_demo","material_demo",[]),
              ("neon_r13_400","neon_r13",["-DR13_W=400","-DR13_FAST_MAP=1"]),
              ("neon_r13_480","neon_r13",["-DR13_W=480","-DR13_FAST_MAP=1"]),
              ("neon_r13_ref480","neon_r13",["-DR13_W=480","-DR13_FAST_MAP=0"]),
              ("neon_r13_spr","neon_r13",["-DR13_W=400","-DR13_FAST_MAP=1","-DR13_SPRITES=1"]),
              ("neon_duel","neon_r13",["-DR13_W=400","-DR13_FAST_MAP=1","-DR13_DUEL=1"]),
              ("neon_duel_smooth","neon_r13",["-DR13_W=400","-DR13_FAST_MAP=1","-DR13_DUEL=1","-DDUEL_SMOOTH=1"]),
              ("p4g_sprite_demo","sprite_demo",[])]
    if args.only:
        unknown=set(args.only)-{v[0] for v in variants}
        if unknown:raise SystemExit("No such app: "+", ".join(sorted(unknown)))
        variants=[v for v in variants if v[0] in args.only]
    for name,example,flags in variants:
        out=ROOT/"build/papp"/name
        papp_build.build(name,[str(ROOT/"examples"/example/"main.c"),*engine],
            includes=[str(ROOT/"e3d/include"),str(src),str(ROOT/"include")],
            libc=True,out_dir=str(out),app_cflags=["-O2","-Wextra","-Wno-unused-parameter",*flags],
            per_file_cflags=simd,icon_dir=str(assets),version_dir=str(assets))
        dest=ROOT/"build/SDcard/apps"/name;dest.mkdir(parents=True,exist_ok=True)
        for f in (name+".papp","icon.png"):shutil.copy2(out/f,dest/f)
if __name__=="__main__":main()
