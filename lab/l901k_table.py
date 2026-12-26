"""Table: which acts on a custom property lose a step when the slider goes 0, 1, END."""
import tests.harness as H
import bpy, hindsight, os, tempfile, sys
from tests import t1_gate_lib as L
from hindsight.bl import datarec, prefs, runtime
print("RESULT", bpy.app.version_string, hindsight.__file__, flush=True)
END, KINDS = 10 ** 6, {"int": (1, 2), "float": (1.5, 2.5), "text": ("a", "b"), "colour": ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0]),
                       "group": ({"x": 1}, {"x": 2})}
HOLD = {"object": lambda: bpy.data.objects["Cube"], "mesh": lambda: bpy.data.objects["Cube"].data,
        "material": lambda: bpy.data.materials["M"], "bone": lambda: bpy.data.objects["Armature"].pose.bones[0],
        "scene": lambda: bpy.context.scene}
def tick():
    for _ in range(2):
        bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick(flush=True)
def every(): return {(h.uid, str(e.meta.get("seq")), str(e.meta.get("label"))) for h in runtime.reg().histories.values() for e in h.entries}
def val(p):
    try: v = HOLD[p]().get("note")
    except Exception: return "gone"
    return v.to_dict() if hasattr(v, "to_dict") else [round(x, 3) for x in v] if hasattr(v, "to_list") else v
def put(p, v):
    o = HOLD[p]()
    if v is None: del o["note"]
    else: o["note"] = v
def tag(p): (HOLD[p]().id_data).update_tag()
def case(p, k, act, seen, how):
    a, b = KINDS[k]; f = os.path.join(tempfile.mkdtemp(), "p.blend")
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.context.scene.hindsight.use_global = True
    bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); tick()
    bpy.ops.mesh.primitive_cube_add(); bpy.context.object.data.materials.append(bpy.data.materials.new("M")); tick()
    bpy.ops.object.armature_add(); tick()
    if act != "add":
        put(p, a)
        if seen: tag(p)
        tick()
    bpy.context.scene.frame_end = 77; tick()
    want = {"add": a, "change": b, "remove": None}[act]
    def do(*_a): put(p, want)
    if how == "outside":
        do = bpy.app.handlers.persistent(do)
        bpy.ops.wm.save_as_mainfile(filepath=f); bpy.app.handlers.load_post.insert(0, do)
        bpy.ops.wm.open_mainfile(filepath=f); bpy.app.handlers.load_post.remove(do)
    else:
        do()
        if how == "tagged": tag(p)
        if how == "saved": bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f)
    tick(); was, bad = every(), ""
    if val(p) != want: bad += "0"
    for to in (0, 1, END):
        runtime.global_goto(bpy.context, to); tick(); now = every()
        bad += "C" * bool(was - now) + "M" * bool(now - was); was = now
    if val(p) != want: bad += "V"
    return bad
if __name__ == "__main__":
    for how in ("outside", "tagged", "silent", "saved"):
        for act in ("change", "add", "remove"):
            for seen in ((True, False) if act != "add" else (True,)):
                rows = []
                for p in HOLD:
                    for k in KINDS:
                        try: r = case(p, k, act, seen, how)
                        except Exception as e: r = "E:" + repr(e)[:80]
                        if r: rows.append(f"{p}/{k}={r}")
                print("RESULT", how, act, "first value " + ("tagged" if seen else "silent"), "bad", len(rows), "of 25", " ".join(rows)[:700], flush=True)
    H.finish()
