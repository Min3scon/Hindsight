"""Which records does the step have that nobody made?"""
import os, sys; sys.path.insert(0, os.getcwd())
import tempfile
__file__ = os.path.abspath("tests/test_bl_version_jump.py")
src = open("tests/test_bl_version_jump.py", encoding="utf-8").read()
exec(compile(src[:src.index("def test_a_file_of_an_older")], "head", "exec"))
out = []
def say(*a): out.append(" ".join(str(x) for x in a)); print("NINTH", out[-1])
def entries(): return {e.id if hasattr(e, "id") else id(e): (h, i) for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}
for case in ("4.2_kept", "%d.%d_kept" % bpy.app.version[:2]):
    path = f"tests/fixtures/versions/{case}.blend"
    if not os.path.exists(path): continue
    open_file(os.path.abspath(path)); n = len(steps())
    runtime.goto(C, 1, True)
    with tempfile.TemporaryDirectory() as d:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "again.blend")); open_file(os.path.join(d, "again.blend"))
        say(case, "steps", n, "->", len(steps()))
        for g in range(0, len(steps()) + 1):
            runtime.goto(C, g, True)
            st = {u: dict(datarec._state(u).values) for u in datarec.tracked_uids() if idmap.find(u) is not None}
            C.view_layer.update()
            for u, vals in st.items():
                ob = idmap.find(u); df = datarec._diff(vals, datarec.capture(ob)); own = len(list(datarec._moves_only(df)))
                if df: say(case, "at", g, ob.name, type(ob).__name__, "own", own, [(k, str(a)[:90], str(b)[:90]) for k, (a, b) in list(df.items())[:4]], len(df))
            before = set(steps()); select()
            if set(steps()) != before: say(case, "at", g, "NEW STEP", len(before), "->", len(steps())); break
H.fresh(); lamp = bpy.data.objects.new("L", bpy.data.lights.new("L", "POINT")); C.scene.collection.objects.link(lamp)
C.view_layer.objects.active = lamp; datarec.set_file_tracked(True); runtime.set_global(C, True); datarec.prime()
def on_frame(sc, *_): lamp.data.energy = sc.frame_current * 10.0
bpy.app.handlers.frame_change_post.append(on_frame); n = len(steps()); C.scene.frame_set(9); datarec.finish_operation("Change Frame")
bpy.app.handlers.frame_change_post.remove(on_frame); a = len(steps()) - n; datarec.finish_operation("Select")
say("frame without a jump: steps NEW", a, "and after the next operation", len(steps()) - n)
print("OUTCOMES ninth", len(out), "lines;", " || ".join(x[:160] for x in out if "NEW" in x or "steps" in x))
