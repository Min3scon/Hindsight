"""mr1_o.py x (lab): a: a kept material with a keyed custom property, file of the base, opened by each tree; b: a keyed loose group made in a session without the add-on"""
import json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ME = os.path.abspath(__file__)
def out(x): print("GOT " + json.dumps(x), flush=True); os._exit(0)
def n(x): return 0 if x is None else sum(len(f.keyframe_points) for f in F(x))
def F(x):
    a = x.animation_data and x.animation_data.action
    return [] if not a else a.fcurves if hasattr(a, "fcurves") else [c for l in a.layers for s in l.strips for b in s.channelbags for c in b.fcurves]
if sys.argv[1] == "child":
    how, case, f = sys.argv[2:]
    if how == "plain":
        import bpy
        bpy.ops.wm.open_mainfile(filepath=f); g = bpy.data.node_groups.new("Lo", "GeometryNodeTree"); g.use_fake_user = True; s = g.nodes.new("ShaderNodeValue").outputs[0]
        for fr, v in ((1, .1), (20, .9)): s.default_value = v; s.keyframe_insert("default_value", frame=fr)
        bpy.ops.wm.save_as_mainfile(filepath=f); out(n(g))
    import mr1_p; X = mr1_p.load(); D, C, rt = X.D, X.C, X.runtime
    X.H.fresh(); X.prefs.FORCE["record_scope"] = "EVERYTHING"
    names = lambda: sorted((e.seq, e.meta["label"]) for h in rt.reg().histories.values() for e in h.entries)
    if how == "make":
        C.scene.collection.objects.link(D.objects.new("O", D.meshes.new("M"))); X.L.track_all(); X.datarec.finish_operation("start"); C.scene.hindsight.use_global = True; X.act(X.move)
        if case == "a": X.act(lambda: X.mat(fake=True) and None); X.act(X.keyed_prop)
        X.act(X.move); X.bpy.ops.wm.save_as_mainfile(filepath=f); out(names())
    X.bpy.ops.wm.open_mainfile(filepath=f); X.look(); X.look(); X.C.scene.hindsight.use_global = True; a = names()
    end = len(rt._groups(rt._visible_uids())); get = lambda: n(D.materials.get("Ma") if case == "a" else D.node_groups.get("Lo")); k = [get()]
    for p in (0, end, 0, end): X.goto("global", p); k.append(get())
    out([a, "keys at open, 0, end, 0, end", k, "steps kept", names() == a])
import mr1_p
def sub(t, *a):
    e = dict(os.environ, PYTHONPATH=os.environ[t[1]] + os.pathsep + os.environ[t[2]], BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    q = subprocess.run([sys.executable, "-u", ME, "child", *a], cwd=os.environ[t[1]], env=e, capture_output=True, text=True, errors="replace")
    g = [l for l in q.stdout.splitlines() if l.startswith("GOT ")]; return g[-1][4:] if g else "DIED " + (q.stdout + q.stderr)[-250:].replace("\n", " / ")
for case in "ab":
    for t in mr1_p.T3:
        f = tempfile.mkdtemp() + "/x.blend"; m = sub(mr1_p.T3[1] if case == "a" else t, "make", case, f)
        if case == "b": sub(t, "plain", case, f)
        print("ROW", case, t[0], "made", m, "|", sub(t, "open", case, f), flush=True)
