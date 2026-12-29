# ks_play.py all | one TREE NAME [diag]: E's history (E strokes, takes B's mesh, B deleted, E strokes) and the slider down and up, on every product commit
import os, subprocess, sys, traceback
if sys.argv[1] == "all":
    W = os.environ["HS_W"]
    shas = sys.argv[2:]
    def git(*a): subprocess.run(["git", "-C", W, *a], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    def one(tree, eng, name, *more):
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([tree, eng]), "KS_TREE": tree}
        subprocess.run([sys.executable, __file__, "one", tree, name, *more], env=env, timeout=400)
    one(os.environ["HS_BASE"], os.environ["HS_BASE_ENG"], "BASEglob", "glob")
    for s in shas:
        t = os.path.join(os.path.dirname(W), "t_" + s[:8]); git("fetch", "-q", "--depth", "1", "origin", s); git("worktree", "add", "-q", "--detach", t, s); one(t, os.environ["HS_ENG"], s[:8] + "glob", "glob")
    one(W, os.environ["HS_ENG"], "HEADglob", "glob")
    print("K7 END all", flush=True); sys.exit(0)
tree, name, diag = sys.argv[2], sys.argv[3], "diag" in sys.argv
sys.path.insert(0, tree)
import bpy, logging
import hindsight, tests.harness as H
from hindsight.bl import datarec, runtime, prefs
C = bpy.context
print("K7", name, "product", hindsight.__file__[-45:], bpy.app.version_string, "hash", os.environ.get("PYTHONHASHSEED"), flush=True)
def timer():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def rows(x):
    return [(e.meta.get("seq"), e.meta.get("kind"), e.meta.get("label"), (e.meta.get("extra") or {}).get("mesh")) for e in runtime.history_of(x).entries]
def stroke(o, k):
    C.view_layer.objects.active = o; H.enter(o, "SCULPT"); H.fake_stroke(o, k, n=20); H.commit(o); H.enter(o, "OBJECT"); timer()
def say(what, x):
    return
    h = runtime.history_of(x); u = runtime.obj_uid(x) if hasattr(runtime, "obj_uid") else h.uid; st = runtime._STATES.get(u); p = x.data.as_pointer()
    print("K7", name, "STATE", what, "at", h.cursor if h else None, "of", len(h.entries) if h else None, "state", (st.counts.get("POINT") or st.counts) if st else None, "screen", len(x.data.vertices), "of-this-mesh", datarec._MESH_OF.get(u) == p,
          "owner", datarec._MESH_OWNER.get(p) == u, "switch waits", u in datarec._SWITCHES, "dirty", u in datarec._DIRTY, "back/ahead", datarec._of_another_mesh(h) if h else None, flush=True)
def main():
    H.fresh(); C.scene.hindsight.use_global = "glob" in sys.argv; prefs.FORCE["record_scope"] = "EVERYTHING"; datarec.set_file_tracked(True)
    a, b, x = (H.make_mesh(n, name=k, location=(i * 3, 0, 0)) for i, (k, n) in enumerate((("A", 300), ("B", 80), ("E", 30))))
    datarec.commit("Add"); timer(); stroke(x, 5)
    x.data = b.data; C.view_layer.update(); datarec.commit("Link"); say("linked", x); timer(); say("linked+timer", x)
    bpy.data.objects.remove(b); C.view_layer.update(); datarec.commit("Delete B"); say("deleted", x); timer(); say("deleted+timer", x)
    stroke(x, 7)
    C.view_layer.objects.active = x; timer(); say("stroked", x)
    n = runtime.scrub_info(C)["len"]; h = runtime.history_of(x)
    print("K7", name, "rows", rows(x), flush=True)
    before = [e.id if hasattr(e, "id") else id(e) for e in h.entries]
    out = []
    for q in [*range(n, -1, -1), *range(n + 1), *range(n, -1, -1), *range(n + 1)]:
        pass
        try:
            runtime.goto(C, q); say(f"to {q}", x); timer(); (q == n and print("K7", name, "ROWS at", q, rows(x), "shape", round(float(H.snapshot(x)["position|POINT|FLOAT_VECTOR"].sum()), 4), flush=True)); out.append(f"{q}>{runtime.scrub_info(C)['pos']}/{len(x.data.vertices)}")
        except Exception as err:
            out.append(f"{q}>ERR {err!r:.90} {[f'{f.name}:{f.lineno}' for f in traceback.extract_tb(err.__traceback__)][-6:]}")
    print("K7", name, "RESULT", "SHORT" if h.cursor != n else "reaches", "same rows", before == [e.id if hasattr(e, "id") else id(e) for e in h.entries], " ".join(out), flush=True)
    if h.cursor != n: print("K7", name, "rows now", rows(x), flush=True)
def trace(h):
    """What the jump that stops short does: every call of these, with its answer."""
    if getattr(trace, "on", 0): return
    trace.on = 1
    print("K7 diag before", h.cursor, len(h.entries), "left_changed", datarec.left_changed(), "waits", h.waits, h.waits_at(), "reach", h.reach(), "stuck", h.stuck, flush=True)
    def wrap(mod, f):
        old = getattr(mod, f)
        def new(*a, **k):
            r = old(*a, **k); print("K7 diag", f, [repr(z)[:50] for z in a[1:3]], "->", repr(r)[:200], "cursor", h.cursor, flush=True); return r
        for z in ("_movie", "waiting"):
            if hasattr(old, z): setattr(new, z, getattr(old, z))
        setattr(mod, f, new)
    for mod, f in ((runtime, "commit_waiting"), (runtime, "_goto_history"), (runtime, "_jump"), (runtime, "_multires_stops"), (runtime, "_commit_paused"), (type(h), "step"), (type(h), "goto"), (type(h), "reach")):
        if hasattr(mod, f): wrap(mod, f)
try: main()
except BaseException: print("K7", name, "ERR", traceback.format_exc()[-600:], flush=True)
sys.stdout.flush(); os._exit(0)
