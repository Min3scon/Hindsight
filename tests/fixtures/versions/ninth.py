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
def on_frame(sc, *_): bpy.data.lights["Lamp"].energy = sc.frame_current * 10.0
def labels(): return [e.label if hasattr(e, "label") else str(e)[:40] for h in runtime.reg().histories.values() for e in h.entries]
for jump in (None, 3, 2):
    for how in ("frame", "write", "frame+update"):
        H.fresh(); ob = H.make_mesh(60, name="Head"); lo = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
        C.scene.collection.objects.link(lo); C.view_layer.objects.active = ob; datarec.set_file_tracked(True); runtime.set_global(C, True); datarec.prime()
        for _ in range(3): ob.location.x += 1.5; datarec.finish_operation("Move")
        if jump: runtime.goto(C, jump, True)
        had = steps()
        if how == "write": lo.data.energy = 90.0
        else:
            bpy.app.handlers.frame_change_post.append(on_frame); C.scene.frame_set(9); bpy.app.handlers.frame_change_post.remove(on_frame)
        if "update" in how: C.view_layer.update()
        dirty = [getattr(idmap.find(u), "name", u) for u in datarec._DIRTY]
        datarec.finish_operation("Change Frame"); a = steps(); select()
        say("frame NEW jump", jump, how, "dirty", dirty, "seqs", had, a, steps(), labels())
print("OUTCOMES ninth", len(out), "lines;", " || ".join(x[:160] for x in out if "NEW" in x or "steps" in x))
