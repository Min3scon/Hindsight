"""B3: broken pencil records on their way into Blender, the slider moved by the product itself. No argument: every case in its own process"""
import copy, os, subprocess, sys
CASES = ["none", "neg", "huge", "text", "nosizes", "float", "layersnone", "layersint", "noname", "nameint", "twice", "frametext", "framebig", "frametwice", "framesint", "nan", "mat", "short", "attrtype", "attrslist", "valuesjunk", "noposition", "zero"]
if len(sys.argv) < 2 or sys.argv[1] == "all":
    for c in CASES:
        try:
            p = subprocess.run([sys.executable, os.path.abspath(__file__), c], capture_output=True, text=True, errors="replace", timeout=200)
            l = [x for x in p.stdout.splitlines() if x.startswith("CASE")]
            print("RESULT", l[-1] if l else f"CASE {c} CRASH code {p.returncode} " + " / ".join((p.stdout + p.stderr).splitlines()[-3:])[-200:], flush=True)
        except subprocess.TimeoutExpired: print(f"RESULT CASE {c} HANGS", flush=True)
    print("RESULT bad ENDED", flush=True); sys.stdout.flush(); os._exit(0)
import bpy, tests.harness as H, hindsight
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import datarec, log, runtime
from hindsight.bl.adapters import geometry
C, D, OLD, WHAT = bpy.context, bpy.data, bpy.app.version < (4, 3), sys.argv[1]
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def gp(): return D.objects["GP"].data
def draw(i):
    l = gp().layers[0]; f = next(iter(l.frames), None) or l.frames.new(1)
    if OLD:
        s = f.strokes.new(); s.points.add(3 + i)
        for k, p in enumerate(s.points): p.co = (i, k, .5)
    else:
        f.drawing.add_strokes([3 + i])
        for k, p in enumerate(f.drawing.strokes[-1].points): p.position = (i, k, .5)
def look():
    if "GP" not in D.objects: return None
    return tuple(((l.info if OLD else l.name), f.frame_number, tuple(tuple(tuple(round(x, 2) for x in (p.co if OLD else p.position)) for p in s.points) for s in (f.strokes if OLD else f.drawing.strokes))) for l in gp().layers for f in l.frames)
def which():
    hs = runtime.reg().histories
    return tuple((str(e.meta.get("label")), str(e.meta.get("t")), str(getattr(e, "id", ""))) for g in runtime._groups(runtime._visible_uids()) for _q, u, i in [x[:3] for x in g] for e in [hs[u].entries[i]])
def add():
    (bpy.ops.object.gpencil_add if OLD else bpy.ops.object.grease_pencil_add)(type="EMPTY"); C.object.name = "GP"
    if not len(gp().layers): gp().layers.new("Aa")
H.fresh(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick()
length = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())
SEEN = {}
for i, a in enumerate((add, lambda: draw(1), lambda: draw(2), lambda: draw(3))):
    a(); gp().update_tag(); tick(); L.tick_like(f"S{i}"); tick(); SEEN[length()] = look()
TOP, STEPS, SAID, HIT = length(), which(), [], []
for n in ("error_once", "error", "warn", "warn_once"):
    if hasattr(log, n):
        def say(*a, _f=getattr(log, n), **k): SAID.append(str(a[-1] if len(a) == 1 else a[1])[:60]); return _f(*a, **k)
        setattr(log, n, say)
def breakit(r):
    ls = r.get("layers") or []; w = ls[0] if ls else None
    fr = w["frames"][0][1] if w and w["frames"] else None
    if fr is None or not (fr.get("sizes") or fr.get("strokes")): return
    HIT.append(1); st = fr["strokes"][0] if OLD else None; at = fr.get("attrs") or {}
    c = WHAT
    if c in ("neg", "huge", "text", "float", "zero"):
        x = {"huge": 2147483647, "text": "x", "float": 2.5, "zero": 0}.get(c, -3)
        if OLD: st["n"] = x
        elif c == "neg": fr["sizes"] = [-3, sum(fr["sizes"]) + 3]
        elif c == "zero": fr["sizes"] = [0, *fr["sizes"]]
        else: fr["sizes"][0] = x
    elif c == "nosizes": (st if OLD else fr).pop("n" if OLD else "sizes")
    elif c == "layersnone": r["layers"] = None
    elif c == "layersint": r["layers"] = 7
    elif c == "noname": w.pop("name")
    elif c == "nameint": w["name"] = 5
    elif c == "twice": ls.append(copy.deepcopy(w))
    elif c == "frametext": w["frames"][0][0] = "x"
    elif c == "framebig": w["frames"][0][0] = 2 ** 40
    elif c == "frametwice": w["frames"].append(copy.deepcopy(w["frames"][0]))
    elif c == "framesint": w["frames"] = 5
    elif c == "valuesjunk": w["values"] = {"opacity": "x", "tint_color": 3, "nothing": [1], "parent": "GP"}
    elif OLD:
        if c == "nan": st["co"] = [float("nan")] * len(st["co"])
        elif c == "mat": st["values"]["material_index"] = 10 ** 9
        elif c == "short": st["pressure"] = list(st["pressure"])[:1]
        elif c == "attrtype": st["pressure"] = "abc"
        elif c == "attrslist": st["values"] = [1]
        elif c == "noposition": st.pop("co")
    else:
        p = list(at["position"]); n = sum(fr["sizes"])
        if c == "nan": p[2] = [float("nan")] * len(p[2]); at["position"] = p
        elif c == "mat": at["material_index"] = ["INT", "CURVE", [10 ** 9] * len(fr["sizes"])]
        elif c == "short": at["radius"] = ["FLOAT", "POINT", [.1]]
        elif c == "attrtype": at["position"] = ["NOTYPE", p[1], p[2]]
        elif c == "attrslist": fr["attrs"] = [1, 2]
        elif c == "noposition": at.pop("position")
write = geometry._write_gp
def bad(g, rec): rec = copy.deepcopy(rec); breakit(rec); return write(g, rec)
geometry._write_gp = bad
out = set()
def go(p, heal=False):
    try: runtime.goto(C, p); tick(); tick()
    except Exception as e: out.add(("HEAL " if heal else "") + f"RAISED {type(e).__name__} {str(e)[:60]}")
    if which() != STEPS: out.add(("HEAL " if heal else "") + "STEPS CHANGED")
    if p in SEEN and look() != SEEN[p]: out.add("HEAL WRONG" if heal else "other place's picture" if look() in SEEN.values() else f"MIXED {str(look())[:90]}")
for p in (0, TOP, TOP - 1, TOP - 2, TOP, 0, TOP - 1): go(p)
geometry._write_gp = write
for p in (0, TOP, TOP - 1, TOP): go(p, True)
print(f"CASE {WHAT} hit {len(HIT)} said {sorted(set(SAID))[:2]} out {sorted(out)}", flush=True); sys.stdout.flush(); os._exit(0)
