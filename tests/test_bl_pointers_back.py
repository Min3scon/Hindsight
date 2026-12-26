"""#891: whatever points at another object (a hair's surface, a curve's bevel, a camera's focus, ...) and the object it
points to are deleted and come back, in both orders of ids and of deleting, after a kill: no step nobody made, every pointer right."""
import os
import pickle
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy
import tests.harness as H
from hindsight.bl import datarec, idmap, persistence, prefs, runtime
from hindsight.bl.adapters.settings import DATA_STRUCTS
from hindsight.core import globaltl
from tests import test_bl_crash_objects as T

D = bpy.data
MAKE = {"Curves": lambda: D.hair_curves.new("h"), "Curve": lambda: D.curves.new("c", "CURVE"), "TextCurve": lambda: D.curves.new("t", "FONT"),
        "SurfaceCurve": lambda: D.curves.new("s", "SURFACE"), "Camera": lambda: D.cameras.new("k")}
NESTED = {"CameraDOFSettings": ("Camera", "dof"), "CameraStereoData": ("Camera", "stereo")}


def mesh(name):
    me = D.meshes.new(name); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])     # not empty: another matter
    return me


def pointers(t, at=""):
    return [(t, at + p.identifier) for p in getattr(bpy.types, NESTED_TYPE.get((t, at), t)).bl_rna.properties
            if p.type == "POINTER" and p.fixed_type.identifier == "Object" and not p.is_readonly]


NESTED_TYPE = {(t, at + "."): s for s, (t, at) in NESTED.items()}
# asked of Blender, not typed in: every pointer to an object in the data types whose settings are recorded
KINDS = [k for t in DATA_STRUCTS if hasattr(bpy.types, t) for k in pointers(t) + [q for n in DATA_STRUCTS[t] if (t, n + ".") in NESTED_TYPE for q in pointers(t, n + ".")]]
ON_OBJECT = ["modifier", "constraint", "particles"]


def holder(ob, path):
    if path == "modifier":
        return ob.modifiers["M"], "mirror_object"
    if path == "constraint":
        return ob.constraints["C"], "target"
    if path == "particles":
        return ob.particle_systems[0].settings, "instance_object"
    base, _dot, attr = path.rpartition(".")
    return (ob.data.path_resolve(base) if base else ob.data), attr


ALL = [(t, p, f"{t}.{p}") for t, p in KINDS] + [("Mesh", p, p) for p in ON_OBJECT]


def tick():
    bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick(); bpy.context.view_layer.update()


def length():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def look():
    return {n: getattr(getattr(*holder(D.objects[n], p)), "name", None) for _t, p, n in ALL if n in D.objects}


def step(label, fn):
    fn(); bpy.context.view_layer.update(); datarec.finish_operation(label); tick()


def make(what):
    for t, p, n in ALL:
        if what == "targets":
            data = D.curves.new("to", "CURVE") if t in ("Curve", "TextCurve", "SurfaceCurve") else mesh("to")
            ob = D.objects.new("to " + n, data)
        else:
            ob = D.objects.new(n, MAKE[t]() if t != "Mesh" else mesh("m"))
        bpy.context.scene.collection.objects.link(ob)
        if what != "targets":
            if p == "modifier":
                ob.modifiers.new("M", "MIRROR")
            elif p == "constraint":
                ob.constraints.new("COPY_LOCATION").name = "C"
            elif p == "particles":
                ob.modifiers.new("P", "PARTICLE_SYSTEM"); ob.particle_systems[0].settings.render_type = "OBJECT"


def point():
    for _t, p, n in ALL:
        setattr(*holder(D.objects[n], p), D.objects["to " + n])


def delete(names):
    for n in names:
        D.objects.remove(D.objects[n])


def fixed_ids(up, first):
    n = [first]

    def new():
        n[0] += 1
        return f"{n[0] if up else 0xffffffff - n[0]:016x}"
    idmap.new_uid = new


def child(role, path):
    up, order = role.split("-")
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; T.SETTINGS.crash_recovery = "INTERRUPTED"
    fixed_ids(up == "up", 0)
    T.opened(path); datarec.set_file_tracked(True); runtime.set_global(bpy.context, True); tick()
    names = [n for _t, _p, n in ALL]
    seen = {length(): look()}
    todo = [("targets", lambda: make("targets")), ("holders", lambda: make("holders")), ("point", point)]
    gone = [("no targets", lambda: delete(["to " + n for n in names])), ("no holders", lambda: delete(names))]
    for label, fn in todo + (gone if order == "targets" else gone[::-1]):
        step(label, fn); seen[length()] = look()
    pickle.dump(seen, open(path + ".truth", "wb"))
    persistence.current_journal().flush(); T.say(path + ".ready"); time.sleep(300)


def came_back(role):
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; T.SETTINGS.crash_recovery = "INTERRUPTED"
    path = os.path.join(T.TMP, role + ".blend"); bpy.ops.wm.save_as_mainfile(filepath=path)
    p = T.python(os.path.abspath(__file__), "child", role, path)
    T.wait_for(path + ".ready", p); T.kill(p)
    seen = pickle.load(open(path + ".truth", "rb")); top = max(seen)
    assert top >= 5 and any(all(v.values()) and len(v) == len(ALL) for v in seen.values()), seen
    fixed_ids(role.startswith("up"), 1 << 20)
    T.opened(path); runtime.set_global(bpy.context, True); tick()
    bad = [("steps", top, length())] if length() != top else []
    for turn in range(3):
        for n in [*range(top, -1, -1), *range(top + 1)]:
            runtime.goto(bpy.context, n); tick(); tick()
            if length() != top:
                bad.append((turn, n, "steps", top, length())); break
            if n in seen and (now := look()) != seen[n]:
                bad.append((turn, n, {k: (v, now.get(k, "GONE")) for k, v in seen[n].items() if now.get(k, "GONE") != v}))
    assert not bad, bad[:3]


def test_every_kind_is_known():
    assert {t for t, _p in KINDS} <= MAKE.keys() and len(KINDS) >= 7, KINDS


def test_targets_first_ids_up(): came_back("up-targets")
def test_targets_first_ids_down(): came_back("down-targets")
def test_holders_first_ids_up(): came_back("up-holders")
def test_holders_first_ids_down(): came_back("down-holders")


if len(sys.argv) > 1 and "child" in sys.argv:
    child(*sys.argv[sys.argv.index("child") + 1:][:2])
    os._exit(0)
for fn in (test_every_kind_is_known, test_targets_first_ids_up, test_targets_first_ids_down, test_holders_first_ids_up, test_holders_first_ids_down):
    H.run(fn)
H.finish()
