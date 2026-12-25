"""k2_time.py's states, and the first save (nothing kept yet): as made, and after opening the file. For the lab too."""
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
p = os.path.join(here, "k2_time.py")
a, b = open(p).read().split('turns("at the end, nothing unused")')
exec(a)
def first(what):
    out = []
    for _ in range(3):
        ps._IDS.clear(); s = time.perf_counter(); ps._hold_unused(D.texts[ps.TEXT_NAME]); out.append(time.perf_counter() - s)
        D.texts[ps.TEXT_NAME].pop(ps.KEPT_PROP, None)
    print("RESULT", bpy.app.version_string[:4], KIND, N, what, "| first save, extra", " ".join(f"{x:.3f}" for x in out),
          "packed", sum(e.is_packed() for h in runtime.reg().all() for e in h.entries), flush=True)
turns("at the end, nothing unused")
b = b.replace("os._exit(0)", "")
exec(b)
first("as made")
f = os.path.join(F, "open.blend"); bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); C = bpy.context; D = bpy.data
tick(); tick()
first("after opening")
turns("after opening, at 0")
os._exit(0)
