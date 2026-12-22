"""ROOT make|open|old PATH: run by one Blender with one build's own code. Throwaway."""
import os, sys
a = sys.argv[sys.argv.index("--") + 1:]
root, what, path = a[:3]
sys.path.insert(0, root)
sys.argv = sys.argv[:1]
import bpy
from tests import t1_gate_lib as L, t1_ops as T
from hindsight.core.types import SETTINGS
from hindsight.bl import datarec, prefs, runtime
SETTINGS.crash_recovery = "LAST_SAVED"


def op(o):
    o.run()
    L.tick_like(o.label)


def tick():
    bpy.context.view_layer.update()
    L.tick_like("Change")


def labels():
    return [e.meta.get("label") if hasattr(e, "meta") else e.label for h in runtime.reg().histories.values() for e in h.entries]


def main():
    L.fresh_scene(); L.track_all()
    d = bpy.data
    if what == "make":
        img = d.images.new("K", 8, 8); img.pack()
        made = [d.textures.new("K", "IMAGE"), img, d.palettes.new("K"), d.linestyles.new("K"), d.masks.new(name="K"),
                d.particles.new("K"), d.actions.new("K"), d.meshes.new("K"), d.cameras.new("K"), d.lights.new("K", "POINT"),
                d.curves.new("K", "CURVE"), d.collections.new("K"), d.brushes.new("K", mode="SCULPT")]
        made[0].image = img
        for x in made:
            x.use_fake_user = True
        op(T.translate("A", (1, 0, 0)))
        op(T.translate("A", (0, 0, 1)))
        bpy.ops.wm.save_as_mainfile(filepath=path)
        return f"steps {len(labels())} size {os.path.getsize(path)}"
    bpy.ops.wm.open_mainfile(filepath=path)
    if hasattr(prefs, "FORCE"):
        prefs.FORCE["record_scope"] = "EVERYTHING"
    else:
        datarec.FORCE_SCOPE[0] = "EVERYTHING"
    tick()
    n0, out = len(labels()), labels().count(runtime.OUTSIDE_LABEL)
    res = f"steps {n0} outside {out}"
    if what == "open":
        n = len({e.seq for h in runtime.reg().histories.values() for e in h.entries})
        x = [round(v, 3) for v in d.objects["A"].location]
        for p in (n - 1, 0, n):
            runtime.global_goto(bpy.context, p)
            tick()
        ok = len(labels()) == n0 and [round(v, 3) for v in d.objects["A"].location] == x
        res += f" jumps {'ok' if ok else 'WRONG ' + str(labels())}"
        op(T.translate("A", (0, 1, 0)))
        res += f" edit +{len(labels()) - n0}"
    bpy.ops.wm.save_mainfile()
    return res


try:
    res = main()
except BaseException as e:
    import traceback
    res = f"ERROR {type(e).__name__}: {str(e)[:200]} " + traceback.format_exc()[-300:].replace("\n", " / ")
print("\nCASE " + res, flush=True)
os._exit(0)
