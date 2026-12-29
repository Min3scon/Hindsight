"""jf4_probe.py product|base e|e+reach|lost [frame|object slide|save|op|none]"""
import os, sys
os.environ["BROWSER"] = "true"
side = "HS_W" if sys.argv[1] == "product" else "HS_BASE"
sys.path[:0] = [os.environ[side], os.environ[side.replace("HS_W", "HS_ENG") if side == "HS_W" else "HS_BASE_ENG"]]
import bpy, hindsight
from hindsight.bl import datarec, prefs, runtime, idmap
print("RESULT", hindsight.__file__, bpy.app.version_string, "seed", os.environ.get("PYTHONHASHSEED"), sys.argv[1:], flush=True)
if sys.argv[2] != "lost":
    if sys.argv[2] == "e+reach":
        def reach(moved):
            scenes, ids = datarec._local_scene_ids(), {m for h in moved for m in h.members}
            return ids | scenes if scenes.isdisjoint(ids) and not any(map(runtime._scene_history, moved)) else None
        datarec.reach = reach
    import jf4_scenes_full as S
    datarec._now = lambda: S.CLOCK[0]
    def check(what, ok):
        print("RESULT", "ok " if ok else "RED", str(what)[:170], flush=True)
        if not ok: print("RESULT   labels", list(S.steps().values())[-6:], flush=True)
    S.check = check
    S.test_a_scene_with_a_driver_after_a_jump_that_ran_drivers()
else:
    import tempfile
    import tests.harness as H
    from tests import t1_gate_lib as L, t1_ops as T
    from tests.test_bl_evening_rest import CLOCK, look
    datarec._now = lambda: CLOCK[0]
    kind, then = sys.argv[3:5]
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; H.make_mesh(8, name="O")
    a = bpy.data.scenes.new("A"); a.collection.objects.link(bpy.data.objects.new("P", bpy.data.meshes.new("P")))
    L.track_all(); datarec.set_file_tracked(True); datarec.set_tracked(bpy.data.objects["P"], True)
    datarec.finish_operation("set up"); look()
    bpy.context.scene.hindsight.use_global = True
    def steps(): return {(h.uid, e.seq): h.step(i).label for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}
    def value(): return bpy.data.scenes["A"].frame_end if kind == "frame" else bpy.data.objects["P"].location.x
    def edit(v):
        if kind == "frame": bpy.data.scenes["A"].frame_end = v
        else: bpy.data.objects["P"].location.x = v
    def do(what, f, looks=1):
        was = steps(); f()
        for _ in range(looks): look()
        now = steps(); i = runtime.scrub_info(bpy.context)
        print("RESULT", what, "value", value(), "pos", i.get("pos"), "of", i["len"], "new", [now[k] for k in now if k not in was], "gone", [was[k] for k in was if k not in now], flush=True)
    def move(): T.translate("O", (1, 0, 0)).run(); datarec.finish_operation("Move")
    print("RESULT recorded:", datarec.is_tracked(a) if hasattr(datarec, "is_tracked") else "?", flush=True)
    do("move", move); do("move", move)
    do("edit 77, 12 s", lambda: edit(77), 8)
    if then == "op": do("operator", lambda: datarec.finish_operation("Something Else"))
    if then == "save": do("save", lambda: bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "a.blend")))
    n = runtime.scrub_info(bpy.context)["len"]
    for g in (0, n): do("jump %d" % g, lambda: runtime.global_goto(bpy.context, g, True))
    do("move", move)
    do("edit 88", lambda: edit(88)); do("operator", lambda: datarec.finish_operation("Else"))
os._exit(0)
