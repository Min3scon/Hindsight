"""The extra read for each object a jump makes again: with and without it in turn, 1,000 objects. argv: plain / modifier."""
import statistics, sys, time
import tests.harness as H
import bpy, hindsight
import tests.test_bl_other_slashes as T
from hindsight.bl import datarec, runtime
from hindsight.bl.adapters import objects
class Off(set):
    def add(self, x): pass
T.fresh(); me = bpy.data.meshes.new("m"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
for i in range(1000):
    o = bpy.data.objects.new(f"o{i}", me.copy()); bpy.context.collection.objects.link(o)
    if "path" in sys.argv: m = o.modifiers.new("s", "MESH_CACHE"); m.filepath = "/caches/" + o.name + ".mdd" if "set" in sys.argv else ""
    if "modifier" in sys.argv: o.modifiers.new("s", "ARRAY"); o.modifiers.new("b", "BEVEL")
T.tick(); T.tick(); t = {True: [], False: []}; on = objects.AGAIN
for r in range(14):
    objects.AGAIN = on if r % 2 else Off(); T.slider(0); assert not any(o.name.startswith("o") for o in bpy.data.objects)
    a = time.perf_counter(); runtime.global_goto(bpy.context, T.END); d = time.perf_counter() - a; T.tick()
    if r > 1: t[bool(r % 2)].append(d)
w, wo = statistics.median(t[True]), statistics.median(t[False]); obs = [o for o in bpy.data.objects if o.name.startswith("o")]
def each(f): a = time.perf_counter(); [f(o) for o in obs]; return round((time.perf_counter() - a) * 1000, 1)
st = [runtime._STATES[runtime.obj_uid(o)].values for o in obs]
a = time.perf_counter(); rr = [repr(s) for s in st]; rep = round((time.perf_counter() - a) * 1000, 1)
print("RESULT", bpy.app.version_string, sys.argv[1:], len(obs), "objects, with", round(w * 1000), "ms without", round(wo * 1000), "ms =", round((w / wo - 1) * 100, 1), "% ; capture", each(datarec.capture), "modifier_values", each(datarec.adapters.modifier_values), "repr", rep, "modifiers", each(lambda o: len(o.modifiers)), "with a slash", sum("/" in x or "\\" in x for x in rr), flush=True)
H.finish()
