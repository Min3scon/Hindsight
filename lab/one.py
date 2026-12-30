# one.py PUTBACK TEST[,TEST] [FILE] : the named tests of FILE (test_bl_t1_added), seeds 1 and 8, in our tree with one changed line
# of 89cc4849 put back (a..e; none; base = the base tree, untouched), each in a process of its own, with the last jumps printed.
import os, subprocess, sys
PUT = {
 "a": ("not force and (is_paused(uid) or _mesh_owned_elsewhere(obj))", "not force and is_paused(uid)"),
 "b": ("        ensure_state(obj)\n        return\n", "        ensure_state(obj, refresh=obj.mode != \"EDIT\", force=True)\n        return\n"),
 "c": ("            ensure_state(prev)  ", "            ensure_state(prev, refresh=True, force=True)  "),
 "d": ("            swaps.append((ob, st, data_keys))\n", "                shapes.setdefault(v, set()).add(\"__TOPO__\")\n            swaps.append((ob, st, data_keys))\n"),
 "e": ("            if \"__TOPO__\" in keys:\n                meshio.write_snapshot(me, body", "            if True:\n                meshio.write_snapshot(me, body"),
}
if os.environ.get("ONE_IN") != "1":
    p, tests, f = (sys.argv[1:] + ["test_bl_t1_added"])[:3]
    t = os.environ["HS_BASE" if p == "base" else "HS_W"]; eng = os.environ["HS_BASE_ENG" if p == "base" else "HS_ENG"]
    if p not in ("none", "base"): import mt6_tree; mt6_tree.tree(p)
    rt = os.path.join(t, "hindsight", "bl", "runtime.py"); s = open(rt, encoding="utf-8").read()
    for x in "":
        assert s.count(PUT[x][0]) == 1, (x, s.count(PUT[x][0])); s = s.replace(*PUT[x])
    open(rt, "w", encoding="utf-8", newline="\n").write(s)
    print("DIFF", p, subprocess.run(["git", "-C", t, "diff", "--stat"], capture_output=True, text=True).stdout.strip()[-60:])
    for seed in os.environ.get("ONE_SEEDS", "1 8 3 4 5 6 7 2 9 10 11 12").split():
        e = dict(os.environ, ONE_IN="1", PYTHONPATH=t + os.pathsep + eng, BROWSER="true", PYTHONHASHSEED=seed)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), t, tests, f], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=700)
        for l in (r.stdout + "\n" + r.stderr).splitlines():
            if l.startswith(("PASS", "FAIL ", "SKIP", "TR ", "FILE", "OF-MESH")) or "Error" in l: print("RESULT", p, "seed", seed, "|", l[:600])
        print("END", p, seed, r.returncode, flush=True)
    sys.exit(0)
tree, tests, f = sys.argv[1:]; tests = tests.split(",")
sys.path[:0] = [tree, os.path.join(tree, "tests")]
import collections
from tests import runner
import hindsight; print("FILE", hindsight.__file__)
from hindsight.bl import runtime as RT, datarec as DR, idmap
import bpy
last = collections.deque(maxlen=26)
def sid(u): return str(u)[-4:]
def objs():
    out = []
    for o in bpy.data.objects:
        if o.type == "MESH":
            u = o.data.get(idmap.UID_PROP); b = getattr(RT, "BODIES", {}).get(u)
            out.append(f"{o.name}>{o.data.name}#{sid(u)} v{len(o.data.vertices)}/{(b.counts or {}).get('verts', b.counts) if b is not None and isinstance(b.counts, dict) else getattr(b, 'counts', None)}")
    return " ".join(out)
def wrap(m, n, show):
    real = getattr(m, n, None)
    if real is None: return
    def w(*a, **k):
        try: t = show(*a, **k)
        except Exception as x: t = repr(x)
        last.append("TR   > " + n + " " + t[:300]); r = real(*a, **k)
        if n in ("_goto_history", "_load_post", "_jump"): last.append("TR   = " + n + " " + objs()[:420])
        return r
    setattr(m, n, w)
wrap(RT, "_goto_history", lambda h, pos, *a, **k: f"{sid(h.uid)} {[getattr(idmap.find(m), 'name', None) for m in h.members]} {h.cursor}->{pos} of {[(e.kind, sid(e.of) if getattr(e, 'of', None) else None) for e in h.entries][:8]}")
wrap(RT, "_write_body", lambda mesh, keys, *a: f"#{sid(mesh)} me {getattr(idmap.find(mesh), 'name', None)} {sorted(map(str, keys))[:4]} body {getattr(RT.BODIES.get(mesh), 'counts', None)}")
wrap(DR, "remake_mesh", lambda h, mu, back: f"#{sid(mu)} back {back}")
wrap(DR, "make_mesh", lambda name, mu, snap, *a, **k: f"{name} #{sid(mu)} {snap.counts}")
wrap(RT, "read_mesh_snapshot", lambda o, *a, **k: f"{o.name}>{o.data.name}#{sid(o.data.get(idmap.UID_PROP))} v{len(o.data.vertices)}")
import traceback
def stack(): return " < ".join(f"{z.name}:{z.lineno}" for z in reversed(traceback.extract_stack()[:-2]) if "hindsight" in z.filename)[:420]
try:
    from hindsight.core.history import Body, BODIES
    ss = Body.set_snapshot
    def set_snapshot(self, snap):
        k = next((u for u, b in BODIES.items() if b is self), None)
        if k is not None and self.counts and dict(self.counts) != dict(snap.counts): last.append(f"TR OTHERSIZE #{sid(k)} {self.counts} -> {snap.counts} | {stack()}"); bad.append(last[-1])
        return ss(self, snap)
    Body.set_snapshot = set_snapshot
    # any function of the product after which a mesh's Body has another number of points than its datablock (Object Mode): who did it
    from hindsight.core import history as HI
    seen = set()
    def wrong():
        for u, b in list(BODIES.items()):
            me = idmap.find(u)
            if b.counts and me is not None and hasattr(me, "vertices") and b.counts.get("POINT") != len(me.vertices): yield u, b, me
    def guard(m, n):
        real = getattr(m, n)
        def w(*a, **k):
            r = real(*a, **k)
            for u, b, me in wrong():
                bad.append(f"TR WRONGBODY after {n}: #{sid(u)} {me.name} v{len(me.vertices)} body {b.counts.get('POINT')} | {stack()}")
            return r
        setattr(m, n, w)
    init = HI.MeshState.__init__
    def ms(self, counts, arrays, values=None, mesh=None):
        init(self, counts, arrays, values, mesh)
        if mesh is not None and any(True for _ in wrong()): bad.append(f"TR WRONGBODY MeshState(mesh=#{sid(mesh)}) {counts} | {stack()}")
    HI.MeshState.__init__ = ms
    for m, n in ((RT, "ensure_state"), (RT, "_play_alone"), (RT, "_back_from_end"), (RT, "_back_steps"), (HI.History, "goto"), (DR, "_refresh_mesh_users"), (DR, "stamp_old")): guard(m, n)
except ImportError: pass
bad = []
run = runner.run
def only(fn):
    if fn.__name__ not in tests: return
    last.clear(); bad.clear(); n = len(runner.failures); run(fn)
    if len(runner.failures) > n:
        for l in bad[:3]: print(l)
        if not bad:
            for l in last: print(l)
        print("TR NOW", objs())
runner.run = only
import runpy
sys.argv = [os.path.join(tree, "tests", f + ".py")]
runpy.run_path(sys.argv[0], run_name="__main__")
