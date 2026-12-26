"""as1_look.py ACTS...: each act one step; then clicks back and forward; prints WHICH steps, and every data list at each place."""
import os, sys
W = os.environ["PYTHONPATH"].split(os.pathsep)[0]; sys.path.insert(0, W)
import bpy, hindsight
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
from hindsight.core import globaltl
from hindsight.core.types import SETTINGS
D, C, O = bpy.data, bpy.context, bpy.ops
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def size(): return globaltl.global_length(runtime.reg(), runtime._visible_uids())
def which(): return {(h.uid, e.seq): (getattr(h, "name", "?"), e.meta.get("label") or getattr(e, "label", ""), str(e.kind)) for h in runtime.reg().histories.values() for e in h.entries}
def props(m):
    try: return {k: (v if isinstance(v, (int, float, bool, str)) else str(v)) for k, v in m.items()}
    except TypeError: pass
    out = {}
    def walk(x, pre):
        for p in x.bl_rna.properties:
            if p.identifier in ("rna_type", "name") : continue
            v = getattr(x, p.identifier, None)
            if p.type == "POINTER" and v is not None and pre.count(".") < 3 and not isinstance(v, bpy.types.ID): walk(v, pre + p.identifier + ".")
            elif p.type != "COLLECTION": out[pre + p.identifier] = v if isinstance(v, (int, float, bool, str)) else str(v)
    if getattr(m, "properties", None) is not None: walk(m.properties, "")
    return out
def data():
    r = {}
    for c in ("node_groups", "libraries", "meshes", "objects"):
        r[c] = [(i.name, i.users, bool(getattr(i, "library", None)), getattr(i, "is_library_indirect", None), i.get("hs_uid") or i.get("hindsight_uid")) for i in getattr(D, c)]
    r["mods"] = [(m.name, m.type, getattr(m, "node_group", None) and m.node_group.name, props(m)) for o in D.objects for m in o.modifiers]
    return r
def show(tag): print("RESULT", tag, {k: v for k, v in data().items() if v}, flush=True)
def cube(): O.mesh.primitive_cube_add()
def ob(): o = D.objects[0]; C.view_layer.objects.active = o; o.select_set(True); return o
def auto(): ob(); O.object.shade_auto_smooth() if hasattr(O.object, "shade_auto_smooth") and "shade_auto_smooth" in dir(O.object) else O.object.shade_smooth()
def move(): ob().location.x += 1
def flat(): ob(); O.object.shade_flat()
def group():
    g = D.node_groups.new("G", "GeometryNodeTree"); ob().modifiers.new("N", "NODES").node_group = g
def bevel(): ob().modifiers.new("B", "BEVEL")
ACTS = dict(cube=cube, auto=auto, move=move, flat=flat, group=group, bevel=bevel)
print("RESULT", hindsight.__file__, bpy.app.version_string, sys.argv[1:], flush=True)
H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; prefs.FORCE["record_scope"] = "EVERYTHING"; tick(); runtime.set_global(C, True); datarec.set_file_tracked(True); tick()
places = []
for a in sys.argv[1:]:
    w = which(); ACTS[a](); C.view_layer.update(); datarec.finish_operation(a); tick(); tick(); now = which()
    print("RESULT act", a, "made", [v for k, v in now.items() if k not in w], "cut", [v for k, v in w.items() if k not in now], flush=True); places.append(size()); show("  at %s" % size())
was = which()
for p in places[-2::-1] + places[1:]:
    runtime.goto(C, p); tick(); tick(); now = which()
    mk = [k for k in now if k not in was]; ct = [v for k, v in was.items() if k not in now]
    print("RESULT goto", p, "made", [now[k] for k in mk], "cut", ct, flush=True); show("  at %s" % p)
    for h in runtime.reg().histories.values():
        for e in h.entries:
            if (h.uid, e.seq) in mk:
                for n in ("records", "deltas", "meta", "data", "changes"):
                    if getattr(e, n, None): print("RESULT   step", n, repr(getattr(e, n))[:900], flush=True)
    if mk or ct: break
sys.stdout.flush(); os._exit(0)
