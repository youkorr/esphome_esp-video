"""Prism: a touch-first composition editor. No sender or entity API changes."""
import hashlib
import html
import json
import os
import tempfile
import threading
import entities

PATH = "/prism.json"
ASSISTANT = "assistant"
PALETTES = {
    # bg, panel, foreground, muted, six tile colors. All static: no idle repaint.
    "midnight": ("#10131f","#20263a","#f6f7ff","#b8c5dd",
                 ("#49338c","#174e70","#8a304e","#245e53","#81471e","#354275")),
    "dusk": ("#363c4d","#4a5266","#ffffff","#e0e5f1",
             ("#62539d","#32657f","#91536b","#367362","#805734","#505d97")),
    "daylight": ("#edf1f8","#ffffff","#20273b","#536078",
                 ("#e0d6ff","#cbe9ff","#fbd6e1","#c8ecdf","#ffdec0","#dce2ff")),
    "obsidian": ("#111722","#202837","#f8fbff","#c6d1e2",
                 ("#6e75c7","#4597b8","#bb657f","#47998a","#c19a62","#7881bd")),
    "opal": ("#e5eaf5","#f8faff","#202b42","#44536b",
                 ("#a49ada","#80c6e4","#e7a6bb","#82c6b8","#e2bc82","#9ca8da")),
    "spectrum": ("#13172b","#262b45","#fbf9ff","#d2d5ee",
                 ("#a570f5","#47cbf3","#ff699d","#54cfa7","#ffb65c","#7489ef")),
    "amber": ("#231b19","#3c2b26","#fff7eb","#e1ccbd",
                 ("#b58bd5","#72a9c5","#ce7780","#83ad91","#e1aa64","#b2a1c8")),
}
CRYSTAL = frozenset(("obsidian","opal","spectrum","amber"))
LIGHT_PALETTES = frozenset(("daylight","opal"))
SIZES = ("1x1", "2x1", "1x2", "2x2")
AUTO_COLORS = {"youtube":2,"netflix":2,"jellyfin":0,"stremio":5,"home-assistant":1,
               "orange":4,"internet":1,"dossier":4,"web":3,"music":0}
MAX_TILES = 512

def entries(links):
    """Stable identifiers, no URL or credential stored in the composition."""
    counts = {}
    out = []
    for link in links:
        if not isinstance(link, dict) or not link.get("url"):
            continue
        base = hashlib.sha256(json.dumps([str(link["url"]),str(link.get("name") or "")],
                                        ensure_ascii=True).encode()).hexdigest()[:24]
        n = counts.get(base, 0)
        counts[base] = n+1
        out.append((base + "-" + str(n), link))
    return out

def defaults(links):
    items = []
    for index,(key,link) in enumerate(entries(links)):
        color = AUTO_COLORS.get(str(link.get("icon") or "").lower(),index%6)
        items.append({"id":key,"size":"2x1" if index == 0 else "1x1",
                      "color":color,"home":False,"frame":True})
    items.insert(0,{"id":ASSISTANT,"size":"2x1","color":1,"home":False,"frame":True})
    return {"palette":"auto","tiles":items}

def normalize(links, value=None, *, strict=False):
    default = defaults(links)
    if value is None and not strict:
        return default
    if not isinstance(value,dict) or set(value) != {"palette","tiles"}:
        if strict:
            raise ValueError("Invalid composition")
        return default
    palette_name = value["palette"]
    if not isinstance(palette_name,str) or palette_name not in ("auto",*PALETTES):
        if strict:
            raise ValueError("Invalid palette")
        palette_name = "auto"
    known = {item["id"]:item for item in default["tiles"]}
    if not isinstance(value["tiles"],list) or len(value["tiles"]) > max(MAX_TILES,len(known)):
        if strict:
            raise ValueError("Invalid tiles")
        return default
    seen = set()
    tiles = []
    for item in value["tiles"]:
        valid = (isinstance(item,dict) and {"id","size","color"} <= set(item)
                 and set(item) <= {"id","size","color","home","frame"}
                 and isinstance(item["id"],str) and item["id"] in known
                 and item["id"] not in seen and item["size"] in SIZES
                 and type(item["color"]) is int and 0 <= item["color"] < 6
                 and ("home" not in item or type(item["home"]) is bool)
                 and ("frame" not in item or type(item["frame"]) is bool))
        if not valid:
            if strict:
                raise ValueError("Invalid tile")
            continue
        seen.add(item["id"])
        # Migrate old Studio compositions without losing their order or format.
        tiles.append({**known[item["id"]], **item})
    # Preserve newly configured links, even after a previous edit or a restart.
    tiles.extend(dict(item) for item in default["tiles"] if item["id"] not in seen)
    return {"palette":palette_name,"tiles":tiles}

def palette(state, theme):
    name = (state or {}).get("palette","auto")
    return name if name in PALETTES else ("daylight" if theme=="light" else "midnight")

class Store:
    def __init__(self, links, path=None):
        self.links, self.path = list(links), path
        self.lock = threading.RLock()
        data = None
        if path:
            try:
                with open(path,encoding="utf-8") as handle:
                    data = json.loads(handle.read(65537))
            except (OSError,ValueError,UnicodeError):
                pass
        self.value = normalize(self.links,data)

    def snapshot(self):
        with self.lock:
            return {"palette":self.value["palette"],
                    "tiles":[dict(item) for item in self.value["tiles"]]}

    def save(self, request):
        value = normalize(self.links, request, strict=True)
        with self.lock:
            if self.path:
                directory = os.path.dirname(self.path) or "."
                os.makedirs(directory,exist_ok=True)
                name = None
                try:
                    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",
                            dir=directory,prefix=".prism-",delete=False) as handle:
                        name = handle.name
                        json.dump(value,handle,separators=(",",":"))
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(name,self.path)
                finally:
                    if name and os.path.exists(name):
                        os.unlink(name)
            self.value = value
            return self.snapshot()

def column_rules(columns):
    try:
        cols = max(3,min(6,int(columns) or 6))
    except (ValueError,TypeError):
        cols = 6
    return f" body.prism {{ --prism-cols: {cols}; }}"

CSS = """
 body.dashboard.prism {
   display:flex; flex-direction:column; min-height:100vh; --prism-cols:6;
   --assistant-width:clamp(90px,18vmin,148px); background:var(--ground); color:var(--ink);
 }
 .prism.plain .wall { background:radial-gradient(ellipse at 85% 0%, color-mix(in srgb,var(--prism-0) 38%,transparent),transparent 55%),var(--ground); }
 .prism header { position:relative; height:auto; min-height:0; display:grid;
   grid-template-columns:minmax(0,1fr) auto; gap:4px 12px; padding:16px 3vw 8px; background:transparent;border:0; }
 .prism .identity { grid-column:1;grid-row:1;font-size:clamp(19px,3vmin,28px); }
 .prism .identity > span::after { content:'  /  PRISM'; font-size:.55em; letter-spacing:.18em; font-weight:550; }
 .prism .now { grid-column:1/-1; display:flex; align-items:center; justify-content:space-between; margin:4px 0; gap:10px; }
 .prism .when { flex:1; }
 .prism .time { font-size:clamp(40px,7vmin,70px);font-weight:620;letter-spacing:-.05em; }
 .prism .date { font-size:clamp(13px,2.1vmin,20px); }
 .prism .wx { margin-left:auto;align-self:center;font-size:clamp(23px,4vmin,38px); }
 .prism:not(.plain) .identity,.prism:not(.plain) .now { background:color-mix(in srgb,var(--ground) 82%,transparent); border-radius:14px;padding:8px 12px; }
 .prism main { padding:8px 3vw 24px;min-width:0; flex:1; }
 .prism .dashboard-heading { display:none; }
 .prism #prism-grid { display:grid;grid-template-columns:repeat(var(--prism-cols),minmax(0,1fr));
   grid-auto-rows:clamp(108px,18vmin,148px);gap:clamp(9px,1.4vmin,16px);zoom:1; }
 .prism .prism-cell { position:relative;min-width:0;min-height:0;grid-column:span 1;grid-row:span 1; }
 .prism .prism-cell[data-size="2x1"],.prism .prism-cell[data-size="2x2"] { grid-column:span 2; }
 .prism .prism-cell[data-size="1x2"],.prism .prism-cell[data-size="2x2"] { grid-row:span 2; }
 .prism .prism-cell[data-color="0"] { --cell:var(--prism-0); }
 .prism .prism-cell[data-color="1"] { --cell:var(--prism-1); }
 .prism .prism-cell[data-color="2"] { --cell:var(--prism-2); }
 .prism .prism-cell[data-color="3"] { --cell:var(--prism-3); }
 .prism .prism-cell[data-color="4"] { --cell:var(--prism-4); }
 .prism .prism-cell[data-color="5"] { --cell:var(--prism-5); }
 .prism .prism-cell > .tile,.prism .prism-companion {
   display:flex;align-items:center;width:100%;height:100%;min-height:0;
   border-radius:clamp(15px,2.4vmin,24px);border:1px solid color-mix(in srgb,var(--ink) 14%,transparent);
   background:linear-gradient(145deg,color-mix(in srgb,var(--cell) 88%,var(--ink)),var(--cell) 65%);
   color:var(--ink);box-shadow:none;backdrop-filter:none;overflow:hidden;
 }
 .prism .prism-cell .tile .in { display:flex;flex-direction:column;align-items:flex-start;justify-content:space-between;
   text-align:left;padding:clamp(10px,1.8vmin,18px);gap:8px;width:100%;height:100%;min-width:0; }
 .prism .prism-cell .tile .icon { --side:clamp(33px,6.6vmin,58px);background:none; }
 .prism .prism-cell .tile .text { width:100%;min-width:0; }
 .prism .prism-cell .tile .name { font-size:clamp(12px,2vmin,20px);line-height:1.13;font-weight:680;overflow-wrap:anywhere; }
 .prism .prism-cell .tile .desc { font-size:clamp(10px,1.55vmin,14px);color:var(--ink);opacity:.85; }
 .prism .prism-cell .tile .desc:not(.state) { display:none; }
 .prism .prism-cell[data-size^="2"] .tile .desc:not(.state) { display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap; }
 .prism .prism-cell .tile:active,.prism .prism-cell .tile.press,.prism .prism-cell .tile.chosen,.prism .prism-cell .tile:focus-visible { border-color:var(--ring);box-shadow:0 0 0 3px var(--ring); }
 .prism .prism-companion { padding:10px 12px;gap:8px;justify-content:center;flex-wrap:wrap; }
 .prism .prism-companion .brand-mark { flex:none;width:min(var(--assistant-width),100%); }
 .prism .prism-companion .brand-mark #av svg > path:first-of-type { stroke:revert; }
 .prism .prism-companion .brand-mark #av svg > rect:nth-of-type(1),
 .prism .prism-companion .brand-mark #av svg > rect:nth-of-type(3),
 .prism .prism-companion .brand-mark #av svg > rect:nth-of-type(4) { fill:revert;stroke:revert; }
 .prism .prism-companion .companion-copy { min-width:0;flex:1; }
 .prism .prism-companion strong { display:block;font-size:clamp(13px,2vmin,20px); }
 .prism .prism-companion small { color:var(--ink);opacity:.85; }
 .prism .prism-cell[data-size="1x1"] .companion-copy { display:none; }
 .prism button.prism-action,.prism #prism-tools button { font:inherit;font-weight:600;color:var(--ink);background:var(--card);
   border:1px solid var(--edge);border-radius:12px;padding:9px 13px;min-height:44px; }
 .prism #prism-tools { position:sticky;top:0;z-index:60;margin-bottom:12px;background:var(--ground);
   border:1px solid var(--edge);border-radius:16px;padding:12px; }
 .prism #prism-tools[hidden],.prism .prism-pick[hidden] { display:none; }
 .prism .prism-toolbar-row { display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:6px 0; }
 .prism #prism-tools button[aria-pressed="true"] { outline:2px solid var(--ring); }
 .prism #prism-tools button:disabled { opacity:.45; }
 .prism #prism-tools .swatch { width:44px;height:44px;padding:0;background:var(--swatch); }
 .prism #prism-tools .swatch[data-color="0"] { --swatch:var(--prism-0); }
 .prism #prism-tools .swatch[data-color="1"] { --swatch:var(--prism-1); }
 .prism #prism-tools .swatch[data-color="2"] { --swatch:var(--prism-2); }
 .prism #prism-tools .swatch[data-color="3"] { --swatch:var(--prism-3); }
 .prism #prism-tools .swatch[data-color="4"] { --swatch:var(--prism-4); }
 .prism #prism-tools .swatch[data-color="5"] { --swatch:var(--prism-5); }
 .prism #prism-hint { margin:6px 0;color:var(--faint);font-size:14px; }
 .prism .prism-pick { position:absolute;inset:0;z-index:55;border:2px dashed color-mix(in srgb,var(--ink) 55%,transparent);
   border-radius:20px;background:transparent;color:var(--ink);cursor:pointer;text-align:right;vertical-align:top; }
 .prism .prism-pick span { position:absolute;right:9px;top:9px;background:var(--ground);border-radius:9px;padding:5px 9px; }
 .prism .prism-cell.selected .prism-pick { border:4px solid var(--ring); }
 .prism .prism-cell.selected .prism-pick span { background:var(--ring);color:#10131f; }
 .prism .prism-studio #prism-grid .tile,.prism .prism-studio #prism-grid #av { pointer-events:none; }
 .prism #prism-grid.editing a.tile,.prism #prism-grid.editing #av { pointer-events:none; }
 @media (max-width:950px) { .prism #prism-grid { grid-template-columns:repeat(4,minmax(0,1fr)); } }
 @media (orientation:portrait) { .prism #prism-grid { grid-template-columns:repeat(3,minmax(0,1fr));grid-auto-rows:clamp(110px,21vmin,164px); } }
 @media (max-width:480px) { .prism #prism-grid { grid-template-columns:repeat(2,minmax(0,1fr)); } }
"""
for _name,(_bg,_card,_ink,_muted,_colors) in PALETTES.items():
    CSS += (f" body.prism.prism-{_name} {{ --ground:{_bg}; --card:{_card}; --ink:{_ink}; --faint:{_muted};"
            f" --edge:color-mix(in srgb,{_ink} 20%,{_card}); color-scheme:{'light' if _name in LIGHT_PALETTES else 'dark'};"
            + "".join(f"--prism-{i}:{color};" for i,color in enumerate(_colors))+" }\n")

# Crystal draws a static optical approximation, not an animated distortion map.
# The gradient rim is a hollow masked layer: the underlying wallpaper remains
# visible through the translucent fill. A bounded blur only on each surface
# avoids a full-screen continuously updating filter.
CSS += """
 body.prism-crystal {
   --glass-fill:rgba(15,21,32,.61);
   --glass-glint:rgba(255,255,255,.16);
   --glass-shadow:rgba(0,0,0,.28);
   --glass-rim:linear-gradient(145deg,#fff9 0%,#b5cbff55 18%,#fff2 42%,#9ee9ff88 76%,#ffddb1aa 100%);
   --glass-halo-a:#526de2;
   --glass-halo-b:#ab6b87;
   --glass-halo-c:#367e8c;
   --crystal-rail-width:78px;
 }
 body.prism-crystal.prism-opal {
   --glass-fill:rgba(247,250,255,.66); --glass-glint:rgba(255,255,255,.64);
   --glass-shadow:rgba(68,88,125,.18);
   --glass-rim:linear-gradient(145deg,#ffff 0%,#aec6e8aa 24%,#fff8 47%,#c2a8f3aa 74%,#f4cb9baa);
   --glass-halo-a:#9bb8f0; --glass-halo-b:#edbedc; --glass-halo-c:#9dd6d8;
 }
 body.prism-crystal.prism-spectrum {
   --glass-fill:rgba(18,19,37,.58);
   --glass-rim:linear-gradient(140deg,#fff9 0%,#db91ffbb 16%,#67d9ff99 34%,#ffffff22 50%,#77f1c999 72%,#ffc26acc 88%,#f7baffaa);
   --glass-halo-a:#8054cc; --glass-halo-b:#d05a8c; --glass-halo-c:#247ea9;
 }
 body.prism-crystal.prism-amber {
   --glass-fill:rgba(37,25,22,.58);
   --glass-rim:linear-gradient(145deg,#fff3dacc 0%,#ffd1a080 20%,#fff2 47%,#f3a97b88 74%,#ffdea6cc);
   --glass-halo-a:#b37741; --glass-halo-b:#905777; --glass-halo-c:#426d80;
 }
 body.prism-crystal.plain {
   background:radial-gradient(ellipse at 2% 5%,color-mix(in srgb,var(--glass-halo-a) 70%,transparent),transparent 54%),
      radial-gradient(ellipse at 100% 11%,color-mix(in srgb,var(--glass-halo-b) 68%,transparent),transparent 50%),
      radial-gradient(ellipse at 65% 100%,color-mix(in srgb,var(--glass-halo-c) 60%,transparent),transparent 60%),var(--ground);
   background-attachment:fixed;
 }
 .prism-crystal.plain .wall { background:transparent; }
 .prism-crystal header,.prism-crystal main { margin-left:calc(var(--crystal-rail-width) + 24px);width:auto; }
 .prism-crystal header { padding:18px 22px 4px; }
 .prism-crystal main { padding:8px 22px 24px; }
 .prism-crystal header .now {
   position:relative; isolation:isolate; padding:10px 20px; margin:4px 0 0;
   min-height:84px; border-radius:24px;
 }
 .prism-crystal:not(.plain) .identity { background:none;padding:0; }
 .prism-crystal .identity {
   text-shadow:0 1px 5px var(--ground),0 0 12px var(--ground);
 }
 .prism-crystal.prism-opal .identity { text-shadow:0 0 8px #fff; }
 .prism-crystal #prism-grid { gap:14px;grid-auto-rows:clamp(110px,18vmin,148px); }
 .prism-crystal .prism-cell > .tile,.prism-crystal .prism-companion,
 .prism-crystal header .now,.prism-crystal #prism-tools,.prism-crystal #crystal-rail {
   border:1px solid #ffffff36;
   background:linear-gradient(150deg,var(--glass-glint),transparent 48%),var(--glass-fill);
   box-shadow:inset 0 1px 2px #ffffff38,inset 0 -2px 6px #ffffff12,0 6px 18px var(--glass-shadow);
   backdrop-filter:blur(10px) saturate(125%);-webkit-backdrop-filter:blur(10px) saturate(125%);
 }
 .prism-crystal .prism-cell > .tile,.prism-crystal .prism-companion {
   position:relative;isolation:isolate;
   background:radial-gradient(ellipse at 6% 0%,color-mix(in srgb,var(--cell) 28%,transparent),transparent 64%),
       linear-gradient(145deg,var(--glass-glint),transparent 54%),var(--glass-fill);
   border-radius:22px;
 }
 .prism-crystal .prism-cell > .tile::before,.prism-crystal .prism-companion::before,
 .prism-crystal header .now::before,.prism-crystal #crystal-rail::before {
   content:"";position:absolute;inset:0;border-radius:inherit;padding:1.6px;
   background:var(--glass-rim);pointer-events:none;z-index:2;
   -webkit-mask:linear-gradient(#fff 0 0) content-box,linear-gradient(#fff 0 0);
   -webkit-mask-composite:xor;mask-composite:exclude;
 }
 .prism-crystal .prism-cell > .tile::after,.prism-crystal .prism-companion::after {
   content:"";position:absolute;inset:0;border-radius:inherit;pointer-events:none;z-index:-1;
   background:radial-gradient(ellipse at 100% 100%,color-mix(in srgb,var(--cell) 32%,transparent),transparent 57%);
 }
 .prism-crystal .prism-cell .tile .in { padding:12px 15px; }
 .prism-crystal .prism-cell .tile .icon {
   filter:drop-shadow(0 1px 6px color-mix(in srgb,var(--cell) 55%,transparent));
 }
 .prism-crystal .prism-cell .tile:active,.prism-crystal .prism-cell .tile.press,
 .prism-crystal .prism-cell .tile:focus-visible,.prism-crystal .prism-cell .tile.chosen {
   border-color:var(--ring);box-shadow:0 0 0 3px var(--ring);
 }
 #crystal-rail { display:none; }
 .prism-crystal #crystal-rail {
   display:flex;flex-direction:column;align-items:center;gap:8px;
   position:fixed;left:12px;top:14px;bottom:14px;width:var(--crystal-rail-width);
   border-radius:25px;padding:12px 6px;z-index:35;isolation:isolate;
 }
 .prism-crystal #crystal-rail .crystal-monogram {
   display:grid;place-items:center;width:45px;height:45px;border-radius:15px;
   font-weight:750;font-size:23px;background:linear-gradient(140deg,#ffffff38,#ffffff05);
   border:1px solid #ffffff66;margin-bottom:8px;
 }
 .prism-crystal #crystal-rail button {
   display:flex;flex-direction:column;justify-content:center;align-items:center;gap:4px;
   width:100%;min-height:56px;padding:6px 2px;border-radius:15px;
   border:1px solid transparent;background:transparent;color:var(--ink);
   font:inherit;font-size:10px;font-weight:600;line-height:1.1;
 }
 .prism-crystal #crystal-rail button svg {
   width:24px;height:24px;fill:none;stroke:currentColor;stroke-width:1.65;
   stroke-linecap:round;stroke-linejoin:round;
 }
 .prism-crystal #crystal-rail button:first-of-type {
   border-color:#ffffff30;background:color-mix(in srgb,var(--ink) 11%,transparent);
 }
 .prism-crystal #crystal-rail button:active,.prism-crystal #crystal-rail button:focus-visible {
   border-color:var(--ring);background:var(--glass-glint);
 }
 .prism-crystal #crystal-rail button:last-child { margin-top:auto; }
 .prism-crystal #prism-tools { border-radius:22px;z-index:60; }
 .prism #prism-tools [data-palette="obsidian"] { background:#202837;color:#f8fbff; }
 .prism #prism-tools [data-palette="opal"] { background:#e5eaf5;color:#202b42; }
 .prism #prism-tools [data-palette="spectrum"] { background:linear-gradient(135deg,#493875,#285a6d);color:#fff; }
 .prism #prism-tools [data-palette="amber"] { background:#5b3e2d;color:#fff4e3; }
 @supports not (backdrop-filter:blur(10px)) {
   .prism-crystal .prism-cell > .tile,.prism-crystal .prism-companion,
   .prism-crystal header .now,.prism-crystal #prism-tools,.prism-crystal #crystal-rail {
     background:color-mix(in srgb,var(--card) 90%,transparent);
   }
 }
 @media (orientation:portrait),(max-width:740px) {
   .prism-crystal header,.prism-crystal main { margin-left:0; }
   .prism-crystal main { padding:8px 16px 98px; }
   .prism-crystal header { padding:12px 16px 4px; }
   .prism-crystal #crystal-rail {
     flex-direction:row;justify-content:space-evenly;top:auto;bottom:10px;left:10px;right:10px;
     width:auto;height:70px;padding:5px 8px;gap:4px;border-radius:20px;
   }
   .prism-crystal #crystal-rail .crystal-monogram { display:none; }
   .prism-crystal #crystal-rail button { flex:1;min-width:0;min-height:54px; }
   .prism-crystal #crystal-rail button:last-child { margin-top:0; }
 }
 @media (max-height:430px) and (orientation:landscape) {
   .prism-crystal #crystal-rail { gap:2px;overflow:auto; }
   .prism-crystal #crystal-rail .crystal-monogram { display:none; }
   .prism-crystal #crystal-rail button { min-height:42px; }
 }
"""

# Correct the original layout: the face is sized in flow, not a fixed-position
# descendant of a filtered glass card. Studio moves the entire card instead.
CSS += """
 .prism header .now,.prism-crystal header .now,.prism:not(.plain) .now {
   background:none; border:0; border-radius:0; box-shadow:none;
   backdrop-filter:none; -webkit-backdrop-filter:none;
   min-height:0; padding:4px 0; isolation:auto;
 }
 .prism header .now::before,.prism-crystal header .now::before { content:none; }
 .prism:not(.plain) .time,.prism:not(.plain) .date,.prism:not(.plain) .wx {
   text-shadow:0 1px 5px #000b,0 0 12px #0008;
 }
 .prism-daylight:not(.plain) .time,.prism-daylight:not(.plain) .date,.prism-daylight:not(.plain) .wx,
 .prism-opal:not(.plain) .time,.prism-opal:not(.plain) .date,.prism-opal:not(.plain) .wx {
   text-shadow:0 0 5px #fffd,0 0 12px #fffa;
 }
 .prism .prism-cell .tile .in,.prism-crystal .prism-cell .tile .in {
   box-sizing:border-box; align-items:center; justify-content:center;
   text-align:center; gap:7px; padding:9px 7px;
 }
 .prism .prism-cell .tile .icon {
   margin:0 auto; flex:none; --side:clamp(34px,6.6vmin,58px);
 }
 .prism .prism-cell .tile .text {
   display:flex; flex-direction:column; align-items:center; justify-content:center;
   width:100%; min-width:0; text-align:center;
 }
 .prism .prism-cell .tile .name,.prism .prism-cell .tile .desc {
   text-align:center; max-width:100%;
 }
 .prism .prism-cell .tile .name { font-size:clamp(12px,2.1vmin,20px); }
 .prism .prism-cell .tile .desc { line-height:1.15; }
 .prism .prism-companion {
   box-sizing:border-box; flex-wrap:nowrap; align-items:center; justify-content:center;
   gap:10px; padding:6px; overflow:hidden;
 }
 .prism .prism-companion .brand-mark {
   display:block; position:relative; flex:0 0 auto; aspect-ratio:174 / 142;
   width:clamp(75px,15vmin,128px); max-width:100%; max-height:100%;
 }
 .prism .prism-companion .brand-mark #av {
   position:relative; inset:auto; width:100%; height:100%; margin:0;
   z-index:1; display:block; visibility:visible; opacity:1;
 }
 .prism .prism-companion .brand-mark #av svg {
   width:100%; height:100%; display:block; overflow:visible;
 }
 .prism .prism-companion .companion-copy { flex:0 1 auto; text-align:center; }
 .prism .prism-cell[data-size="1x2"] .prism-companion,
 .prism .prism-cell[data-size="2x2"] .prism-companion { flex-direction:column; }
 .prism .prism-cell[data-size="1x1"] .prism-companion .brand-mark { width:clamp(64px,12vmin,100px); }
 .prism .prism-cell[hidden] { display:none !important; }
 .prism .prism-cell[data-frame="false"] > .tile,
 .prism .prism-cell[data-frame="false"] .prism-companion {
   border-color:transparent; box-shadow:none;
 }
 .prism .prism-cell[data-frame="false"] > .tile::before,
 .prism .prism-cell[data-frame="false"] .prism-companion::before { content:none; }
 .prism .prism-cell[data-frame="false"] > .tile:focus-visible,
 .prism .prism-cell[data-frame="false"] > .tile.chosen { outline:2px solid var(--ring); }
 .prism:not(.prism-crystal) #crystal-rail {
   display:flex; position:fixed; bottom:10px; left:50%; transform:translateX(-50%);
   z-index:35; gap:8px; align-items:center; padding:6px 12px; max-width:96vw;
   background:var(--card); border:1px solid var(--edge); border-radius:18px;
 }
 .prism:not(.prism-crystal) #crystal-rail .crystal-monogram { display:none; }
 .prism:not(.prism-crystal) #crystal-rail button {
   display:flex; flex-direction:column; gap:3px; align-items:center; justify-content:center;
   border:0; border-radius:10px; background:none; color:var(--ink);
   min-height:48px; padding:5px 8px; font:inherit; font-size:11px;
 }
 .prism:not(.prism-crystal) #crystal-rail button svg {
   width:22px;height:22px;fill:none;stroke:currentColor;stroke-width:1.65;
   stroke-linecap:round;stroke-linejoin:round;
 }
 .prism:not(.prism-crystal) main { padding-bottom:90px; }
 .prism #crystal-rail button[data-crystal-nav] { background:transparent; border-color:transparent; }
 .prism #crystal-rail button[aria-current="page"] {
   background:color-mix(in srgb,var(--ink) 15%,transparent);
   border-color:color-mix(in srgb,var(--ink) 24%,transparent);
 }
 .prism #crystal-rail #appearance-open {
   display:flex; flex-direction:column; align-items:center; justify-content:center;
   gap:4px; min-width:0; min-height:48px; padding:5px 2px;
   background:transparent; color:var(--ink); border:1px solid transparent;
   border-radius:15px; font-size:10px; font-weight:600; line-height:1.1;
 }
 .prism #crystal-rail #appearance-open:focus-visible { outline:2px solid var(--ring); outline-offset:0; }
 .prism #crystal-rail button:disabled { opacity:.45; }
 .prism #crystal-rail button[data-crystal-nav="ha"] span { max-width:100%; overflow-wrap:normal; white-space:normal; }
 @media (max-width:480px) {
   .prism #crystal-rail button { padding:3px 2px; min-width:0; font-size:9px; }
   .prism:not(.prism-crystal) #crystal-rail { width:calc(100% - 20px); justify-content:space-evenly; gap:2px; padding:5px; }
 }
 @media (max-height:600px) and (orientation:landscape) {
   .prism-crystal #crystal-rail { gap:3px; }
   .prism-crystal #crystal-rail button { min-height:46px; }
 }
 .prism #prism-tools button[data-toggle="home"][aria-pressed="true"]::before { content:'★ '; }
 .prism #prism-tools button[data-toggle="frame"][aria-pressed="true"]::before { content:'✓ '; }
"""

# Holographic assistant: a static scene around the one real animated SVG.
# The scene exists only in the dedicated view, never replaces the home wallpaper
# or modifies the user's saved tile dimensions and colors.
CSS += """
 body.prism.prism-assistant-view {
   --ground:#080f2b; --card:#141d42; --ink:#f0f7ff; --faint:#b5c5ee; --edge:#5867a0;
   color-scheme:dark;
   background:
     radial-gradient(ellipse at 63% 45%,#202e7c77,transparent 46%),
     radial-gradient(ellipse at 95% 100%,#7b20ae88,transparent 46%),
     radial-gradient(ellipse at 12% 90%,#0078d555,transparent 50%),
     linear-gradient(150deg,#070e23,#111446 65%,#17113b);
 }
 .prism.prism-assistant-view .wall { visibility:hidden; }
 .prism.prism-assistant-view header { display:none; }
 .prism.prism-assistant-view main { display:flex; flex:1; min-height:100vh; padding:24px 24px 40px; }
 .prism.prism-assistant-view #prism-grid {
   display:flex; align-items:center; justify-content:center;
   flex:1; min-width:0; width:100%;
 }
 .prism.prism-assistant-view #prism-grid > [data-key="assistant"] {
   --orb:clamp(210px,48vmin,420px);
   width:min(100%,calc(var(--orb) * 1.65)); height:auto;
 }
 .prism.prism-assistant-view #prism-grid .prism-companion {
   --halo:#49b6ff; --rim:#975cff; --halo-dim:#0a8fff44;
   min-height:calc(var(--orb) * 1.38); height:auto; flex-direction:column;
   gap:clamp(8px,2vmin,18px); padding:12px 0;
   background:none; border:0; border-radius:0; box-shadow:none;
   backdrop-filter:none; -webkit-backdrop-filter:none;
   overflow:visible; isolation:isolate; justify-content:center;
 }
 .prism.prism-assistant-view #prism-grid .prism-companion::before,
 .prism.prism-assistant-view #prism-grid .prism-companion::after { content:none; }
 .prism.prism-assistant-view #prism-grid .prism-companion[data-voice-state="listen"] { --halo:#39e6ff; --rim:#647bff; --halo-dim:#23ddff66; }
 .prism.prism-assistant-view #prism-grid .prism-companion[data-voice-state="think"] { --halo:#b296ff; --rim:#ef77fa; --halo-dim:#a550ff66; }
 .prism.prism-assistant-view #prism-grid .prism-companion[data-voice-state="speak"] { --halo:#60f6d3; --rim:#3eafff; --halo-dim:#25dca655; }
 .prism.prism-assistant-view #prism-grid .prism-companion .brand-mark {
   display:grid; place-items:center; position:relative; isolation:isolate;
   width:min(var(--orb),85vw); height:min(var(--orb),85vw);
   aspect-ratio:1; max-width:100%; max-height:none;
   border-radius:50%;
   border:1.5px solid var(--halo);
   background:
     radial-gradient(ellipse at 24% 15%,#b1e8ff28,transparent 40%),
     radial-gradient(ellipse at 75% 85%,var(--halo-dim),transparent 65%),
     radial-gradient(circle,#21325d66,#07132d55 70%,#1a1e5144);
   box-shadow:inset 0 0 24px var(--halo-dim),inset -12px 0 24px #9877ff30,
     0 0 28px var(--halo-dim),0 0 65px #6457ff25;
 }
 .prism.prism-assistant-view #prism-grid .brand-mark::before {
   content:""; position:absolute; inset:-2px; border-radius:50%; pointer-events:none;
   border-top:2px solid #d5faff99; border-right:2px solid var(--rim);
   border-bottom:2px solid var(--halo); border-left:2px solid transparent;
   transform:rotate(-25deg);
 }
 .prism.prism-assistant-view #prism-grid .brand-mark::after {
   content:"";position:absolute; left:-9%;right:-9%;bottom:-10%;
   height:15%;border-radius:50%;pointer-events:none;z-index:-1;
   border:2px solid var(--halo);
   box-shadow:inset 0 0 16px var(--halo-dim),0 0 22px var(--halo-dim);
   background:radial-gradient(ellipse,transparent 54%,var(--halo-dim) 56%,transparent 62%);
 }
 .prism.prism-assistant-view #prism-grid .brand-mark #av {
   position:relative;inset:auto;width:72%;height:auto;aspect-ratio:174 / 142;
   max-width:none;transform:none;margin:0;
 }
 .prism.prism-assistant-view #prism-grid .brand-mark #av svg {
   width:100%;height:100%;overflow:visible;
   filter:drop-shadow(0 0 8px var(--halo-dim));
 }
 .prism.prism-assistant-view #prism-grid #av svg > path:first-of-type {
   stroke:var(--halo);
 }
 .prism.prism-assistant-view #prism-grid #av svg > rect:nth-of-type(1) {
   fill:url(#pxhead);stroke:var(--halo);stroke-width:2;
 }
 .prism.prism-assistant-view #prism-grid #av svg > rect:nth-of-type(3),
 .prism.prism-assistant-view #prism-grid #av svg > rect:nth-of-type(4) {
   fill:url(#pxcup);stroke:var(--rim);stroke-width:1;
 }
 .prism.prism-assistant-view #prism-grid .companion-copy {
   display:block;flex:none;text-align:center;padding-top:calc(var(--orb) * .10);
 }
 .prism.prism-assistant-view #prism-grid .companion-copy strong {
   font-size:clamp(18px,3vmin,28px);font-weight:600;letter-spacing:.03em;
 }
 .prism.prism-assistant-view #prism-grid .companion-copy small {
   display:block;margin-top:6px;color:var(--halo);font-size:clamp(13px,2vmin,18px);
 }
 .prism.prism-assistant-view #crystal-rail { background:#151c3cdd; color:var(--ink); }
 @media (orientation:portrait),(max-width:740px) {
   .prism.prism-assistant-view main { padding:18px 12px 100px; }
 }
 .prism.prism-assistant-view:not(.prism-crystal) main { padding-bottom:100px; }
"""

def ha_shortcut(links):
    """Reuse a configured HA page, never expose its token to the browser."""
    candidates = [(key, link) for key, link in entries(links)
                  if str(link.get("url","")).strip().lower().startswith(("http://","https://"))]
    for key, link in candidates:
        if str(link.get("icon") or "").strip().lower() == "home-assistant":
            return key
    for key, link in candidates:
        if str(link.get("name") or "").strip().casefold() == "home assistant":
            return key
    for key, link in candidates:
        if str(link.get("token") or "").strip():
            return key
    return None

def crystal_rail(assistant, ha_key=None):
    icons = {
        "home": '<path d="M3 10 12 3l9 7v11h-6v-7H9v7H3z"/>',
        "apps": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
        "ha": '<path d="M12 2 2 12v8a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-8z"/><path d="M12 20v-9m0 4-5-4m5 7 5-4"/><circle cx="7" cy="10" r="1"/><circle cx="17" cy="13" r="1"/><circle cx="12" cy="10" r="1"/>',
        "assistant": '<rect x="4" y="6" width="16" height="14" rx="5"/><path d="M12 3v3M1 11v4M23 11v4M8 11v2M16 11v2"/>',
        "studio": '<path d="m12 2 2.7 7.3L22 12l-7.3 2.7L12 22l-2.7-7.3L2 12l7.3-2.7z"/>',
        "settings": '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="7"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2"/>',
    }
    tabs = [("home","Home"),("apps","Apps")]
    if ha_key:
        tabs.append(("ha","Home Assistant"))
    if assistant:
        tabs.append(("assistant","Assistant"))
    tabs.extend((("studio","Studio"),("settings","Settings")))
    def button(key, label):
        extra = (' id="appearance-open" aria-haspopup="dialog" aria-controls="appearance-dialog"'
                 if key == "settings" else
                 ' id="prism-edit" aria-controls="prism-tools" aria-expanded="false"'
                 if key == "studio" else "")
        return (f'<button type="button" data-crystal-nav="{key}"{extra}>'
                f'<svg viewBox="0 0 24 24" aria-hidden="true">{icons[key]}</svg>'
                f'<span>{label}</span></button>')
    return ('<nav id="crystal-rail" aria-label="Prism"><span class="crystal-monogram" aria-hidden="true">P</span>'
            + "".join(button(key,label) for key,label in tabs)+'</nav>')

def render(links,state,dark,tile,robot,voice,settings,theme):
    by_id = dict(entries(links))
    cards = []
    for item in state["tiles"]:
        key, size, color = item["id"],item["size"],item["color"]
        if key == ASSISTANT:
            if not robot:
                continue
            content = ('<div class="prism-companion">'+robot
                       +'<div class="companion-copy"><strong>Portall Assistant</strong>'
                       +'<small id="prism-voice" role="status" data-voice-enabled="'+("1" if voice else "0")+'"></small></div></div>')
            name = "Portall Assistant"
        else:
            link = by_id[key]
            content = tile(link,dark,True)
            name = str(link.get("name") or link["url"])
        picker = ('<button type="button" class="prism-pick" aria-label="'
                  +html.escape(name,quote=True)+'" hidden><span>↔</span></button>') if settings else ""
        favorite = str(item["home"]).lower()
        frame = str(item["frame"]).lower()
        hidden = "" if item["home"] else " hidden"
        cards.append(f'<div class="prism-cell" data-key="{key}" data-size="{size}" data-color="{color}"'
                     f' data-home="{favorite}" data-frame="{frame}"{hidden}>'
                     +content+picker+'</div>')
    ha_key = ha_shortcut(links)
    data = {"current":state,"default":defaults(links),"theme":theme,"ha":ha_key}
    encoded = json.dumps(data,ensure_ascii=True).replace("<","\\u003c")
    toolbar = EDITOR if settings else ""
    return (toolbar+'<div id="prism-grid">'+''.join(cards)+'</div>'
            +(crystal_rail(bool(robot), ha_key) if settings else '')
            +'<script type="application/json" id="prism-data">'+encoded+'</script>')

EDITOR = """
<div id="prism-tools" hidden>
 <div class="prism-toolbar-row">
 <strong data-prism-text="ambience">Ambience</strong>
 <button type="button" data-palette="auto">Auto</button>
 <button type="button" data-palette="midnight">Midnight</button>
 <button type="button" data-palette="dusk">Dusk</button>
 <button type="button" data-palette="daylight">Daylight</button>
 </div>
 <div class="prism-toolbar-row">
 <strong>Crystal</strong>
 <button type="button" data-palette="obsidian">Obsidian</button>
 <button type="button" data-palette="opal">Opal</button>
 <button type="button" data-palette="spectrum">Spectrum</button>
 <button type="button" data-palette="amber">Amber</button>
 </div>
 <div class="prism-toolbar-row">
 <strong data-prism-text="format">Format</strong>
 <button type="button" data-size="1x1">1 × 1</button>
 <button type="button" data-size="2x1">2 × 1</button>
 <button type="button" data-size="1x2">1 × 2</button>
 <button type="button" data-size="2x2">2 × 2</button>
 <button type="button" data-move="-1" aria-label="Earlier">←</button>
 <button type="button" data-move="1" aria-label="Later">→</button>
 </div>
 <div class="prism-toolbar-row">
 <button type="button" data-toggle="home" data-prism-text="favorite" aria-pressed="false">On home</button>
 <button type="button" data-toggle="frame" data-prism-text="frame" aria-pressed="false">Border</button>
 <button type="button" id="prism-clear-home" data-prism-text="clearHome">Empty home</button>
 </div>
 <div class="prism-toolbar-row">
 <strong data-prism-text="color">Color</strong>
 """ + "".join(f'<button type="button" class="swatch" data-color="{i}" aria-label="Color {i+1}"></button>' for i in range(6)) + """
 </div>
 <div class="prism-toolbar-row">
 <button type="button" id="prism-save" data-prism-text="save">Save</button>
 <button type="button" id="prism-cancel" data-prism-text="cancel">Cancel</button>
 <button type="button" id="prism-reset" data-prism-text="reset">Reset</button>
 </div>
 <p id="prism-hint" role="status"></p>
</div>
"""

JS = """<script>
(()=>{
 const by=id=>document.getElementById(id);
 const grid=by('prism-grid'), data=by('prism-data');
 if(!grid||!data)return;
 const fr=/^fr/i.test(navigator.language||'');
 const words=fr?{ambience:'Ambiance',format:'Format',color:'Couleur',save:'Enregistrer',cancel:'Annuler',reset:'Réinitialiser',pick:'Choisis une tuile.',swap:'Choisis une autre tuile pour échanger leurs places, ou ajuste son format.',error:'Impossible d’enregistrer. Tes modifications sont conservées.',ready:'En attente',listen:'Je t’écoute…',think:'Je réfléchis…',speak:'Je te réponds…',companion:'Ton compagnon Portall'}:{ambience:'Ambience',format:'Format',color:'Color',save:'Save',cancel:'Cancel',reset:'Reset',pick:'Choose a tile.',swap:'Choose another tile to swap, or adjust its size.',error:'Could not save. Your changes are kept.',ready:'Ready',listen:'Listening…',think:'Thinking…',speak:'Speaking…',companion:'Your Portall companion'};
 document.querySelectorAll('[data-prism-text]').forEach(n=>n.textContent=words[n.dataset.prismText]);
 const av=by('av'), v=by('prism-voice');
 if(av&&v){
   const mood=()=>{
     const raw=av.dataset.voice||'neutral';
     const state=({surprised:'listen',thinking:'think',happy:'speak'})[raw]||raw;
     v.textContent=v.dataset.voiceEnabled==='1'?(words[state]||words.ready):words.companion;
     av.closest('.prism-companion').dataset.voiceState=state;
   };
   mood();new MutationObserver(mood).observe(av,{attributes:true,attributeFilter:['data-voice']});
 }
 const edit=by('prism-edit'), tools=by('prism-tools');
 const labels=fr?{home:'Accueil',apps:'Applications',ha:'Home Assistant',assistant:'Assistant',studio:'Studio',settings:'Réglages'}:
 {home:'Home',apps:'Applications',ha:'Home Assistant',assistant:'Assistant',studio:'Studio',settings:'Settings'};
 Object.assign(words,fr?{favorite:'Sur l’accueil',frame:'Contour',clearHome:'Vider l’accueil'}:{favorite:'On home',frame:'Border',clearHome:'Empty home'});
 document.querySelectorAll('[data-prism-text]').forEach(n=>n.textContent=words[n.dataset.prismText]);
 const base=JSON.parse(data.textContent), cells=new Map(Array.from(grid.children).map(n=>[n.dataset.key,n]));
 let current=structuredClone(base.current), draft=structuredClone(current), selected=null, active=false, saving=false;
 let view='home';
 // Only a real voice session may take over the launcher. Manual navigation
 // wins, and an assistant opened manually stays open after a conversation.
 let voiceBusy=false, autoAssistant=false, returnTimer=0;
 function cancelVoiceReturn(){
   clearTimeout(returnTimer);returnTimer=0;autoAssistant=false;
 }
 function voiceNavigation(){
   const busy=['surprised','thinking','happy'].includes(av.dataset.voice);
   if(busy===voiceBusy)return;
   voiceBusy=busy;
   if(busy){
     clearTimeout(returnTimer);returnTimer=0;
     if(!autoAssistant&&!active&&!saving&&view!=='assistant'&&
        !by('appearance-dialog')?.open&&!by('appearance-open')?.disabled){
       autoAssistant=true;view='assistant';showView();window.scrollTo(0,0);
     }
   }else if(autoAssistant){
     // Brief grace period for the final expression and consecutive requests.
     returnTimer=setTimeout(()=>{
       returnTimer=0;
       if(autoAssistant&&!voiceBusy&&view==='assistant'&&!active){
         autoAssistant=false;view='home';showView();window.scrollTo(0,0);
       }
     },1200);
   }
 }
 function showView(){
   document.body.classList.toggle('prism-assistant-view',!active&&view==='assistant'&&!!av);
   for(const t of (active?draft:current).tiles){
     const cell=cells.get(t.id);if(!cell)continue;
     const show=active||(view==='home'?t.home:view==='assistant'?t.id==='assistant':t.id!=='assistant');
     cell.hidden=!show;
   }
   document.querySelectorAll('[data-crystal-nav]').forEach(b=>{
     const k=b.dataset.crystalNav;
     if(k===(active?'studio':view))b.setAttribute('aria-current','page');
     else b.removeAttribute('aria-current');
     b.disabled=active&&!['studio'].includes(k);
   });
 }
 document.querySelectorAll('[data-crystal-nav]').forEach(button=>{
   const key=button.dataset.crystalNav;
   button.querySelector('span').textContent=labels[key];
   button.onclick=()=>{
     if(active&&key!=='studio')return;
     cancelVoiceReturn();
     if(['home','apps','assistant'].includes(key)){
       view=key;showView();window.scrollTo(0,0);
     }
     if(key==='ha'){
       const link=cells.get(base.ha)?.querySelector('a.tile');
       if(link){
         if(window.__udispFollow)window.__udispFollow(link.href);
         else location.href=link.href;
       }
     }
     if(key==='studio'&&tools&&!active){
       draft=structuredClone(current);
       mode(true);
       tools.scrollIntoView({block:'start'});
     }
     // Settings is the appearance editor's real opener, bound by appearance.JS.
   };
 });
 showView();
 if(av&&v&&v.dataset.voiceEnabled==='1'&&edit){
   new MutationObserver(voiceNavigation).observe(av,{attributes:true,attributeFilter:['data-voice']});
   voiceNavigation();
 }
 if(!edit||!tools)return;
 const hint=by('prism-hint');
 const palette=()=>draft.palette==='auto'?(base.theme==='light'?'daylight':'midnight'):draft.palette;
 function draw(){
   const p=palette();document.body.classList.remove('prism-midnight','prism-dusk','prism-daylight','prism-obsidian','prism-opal','prism-spectrum','prism-amber');document.body.classList.add('prism-'+p);
   document.body.classList.toggle('prism-crystal',['obsidian','opal','spectrum','amber'].includes(p));
   for(const t of draft.tiles){const cell=cells.get(t.id);if(!cell)continue;cell.dataset.size=t.size;cell.dataset.color=t.color;cell.dataset.home=String(t.home);cell.dataset.frame=String(t.frame);
     cell.classList.toggle('selected',t.id===selected);grid.append(cell);
     const pick=cell.querySelector('.prism-pick');if(pick){pick.hidden=!active;pick.setAttribute('aria-pressed',String(t.id===selected));}
     const link=cell.querySelector('a.tile');if(link){if(active){if(!link.hasAttribute('data-old-tab'))link.setAttribute('data-old-tab',link.getAttribute('tabindex')||'');link.tabIndex=-1;}else if(link.hasAttribute('data-old-tab')){const old=link.getAttribute('data-old-tab');if(old)link.setAttribute('tabindex',old);else link.removeAttribute('tabindex');link.removeAttribute('data-old-tab');}}
   }
   const t=draft.tiles.find(x=>x.id===selected);
   tools.querySelectorAll('[data-palette]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.palette===draft.palette)));
   tools.querySelectorAll('[data-size],[data-color],[data-move],[data-toggle]').forEach(b=>{
     b.disabled=!t||saving;
     if(b.dataset.size)b.setAttribute('aria-pressed',String(t&&t.size===b.dataset.size));
     if(b.dataset.color!==undefined)b.setAttribute('aria-pressed',String(!!t&&t.color===Number(b.dataset.color)));
     if(b.dataset.toggle)b.setAttribute('aria-pressed',String(!!t&&t[b.dataset.toggle]));
   });
   hint.textContent=t?words.swap:words.pick;
   showView();
 }
 function mode(on){active=on;selected=null;tools.hidden=!on;edit.setAttribute('aria-expanded',String(on));grid.classList.toggle('editing',on);draw();}
 grid.addEventListener('click',e=>{
   if(!active)return;
   const cell=e.target.closest('.prism-cell');if(!cell)return;
   e.preventDefault();e.stopImmediatePropagation();
   if(saving)return;
   const id=cell.dataset.key;
   if(!selected)selected=id;
   else if(selected===id)selected=null;
   else{const a=draft.tiles.findIndex(x=>x.id===selected),b=draft.tiles.findIndex(x=>x.id===id);
     [draft.tiles[a],draft.tiles[b]]=[draft.tiles[b],draft.tiles[a]];}
   draw();
 },true);
 // Keep the existing remote's tile key handling out of the editor.
 document.addEventListener('keydown',e=>{if(active&&['ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Enter',' '].includes(e.key))e.stopPropagation();},true);
 tools.addEventListener('click',e=>{
   const b=e.target.closest('button');if(!b||saving)return;
   const t=draft.tiles.find(x=>x.id===selected);
   if(b.dataset.palette)draft.palette=b.dataset.palette;
   else if(t&&b.dataset.size)t.size=b.dataset.size;
   else if(t&&b.dataset.color!==undefined)t.color=Number(b.dataset.color);
   else if(t&&b.dataset.toggle)t[b.dataset.toggle]=!t[b.dataset.toggle];
   else if(t&&b.dataset.move){
     const visible=draft.tiles.filter(x=>cells.has(x.id));
     const i=visible.findIndex(x=>x.id===selected), j=i+Number(b.dataset.move);
     if(j>=0&&j<visible.length){const a=draft.tiles.indexOf(t),k=draft.tiles.indexOf(visible[j]);[draft.tiles[a],draft.tiles[k]]=[draft.tiles[k],draft.tiles[a]];}
   }else if(b.id==='prism-clear-home'){draft.tiles.forEach(tile=>tile.home=false);selected=null;}
   else if(b.id==='prism-reset'){draft=structuredClone(base.default);selected=null;}
   else if(b.id==='prism-cancel'){draft=structuredClone(current);mode(false);return;}
   else if(b.id==='prism-save'){save();return;}
   draw();
 });
 async function save(){
   saving=true;tools.querySelectorAll('button').forEach(b=>b.disabled=true);
   try{const response=await fetch('/prism.json',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(draft)});
     if(!response.ok)throw Error();current=await response.json();location.reload();
   }catch{saving=false;tools.querySelectorAll('button').forEach(b=>b.disabled=false);draw();hint.textContent=words.error;}
 }
})();
</script>"""
